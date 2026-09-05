"""
bot/notifier.py — CytrusBot
Phase 7: Telegram notification sender.

Uses httpx (sync) to call the Telegram Bot API directly — no asyncio
needed, safe to call from the scheduler thread or any context.

Public API:
  notify(text)               — raw message, Markdown supported
  notify_trade_open(data)    — trade opened alert
  notify_trade_close(data)   — trade closed alert with P&L
  notify_signal(data)        — new signal generated alert
  notify_error(context, err) — pipeline error alert
  send_daily_digest()        — end-of-day P&L summary
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Optional

import httpx
from loguru import logger

import config
from db.database import get_db
from db.models import MarketType, Trade, TradeStatus

_TOKEN = config.TELEGRAM_BOT_TOKEN.strip()
_TELEGRAM_URL = f"https://api.telegram.org/bot{_TOKEN}/sendMessage"
_CHAT_ID = config.TELEGRAM_ADMIN_USER_ID

# Warn at import time if token looks like a placeholder
if not _TOKEN or "dummy" in _TOKEN.lower() or "your_" in _TOKEN.lower():
    from loguru import logger as _log
    _log.warning(
        "[BOT] TELEGRAM_BOT_TOKEN looks like a placeholder — "
        "notifications won't work until you add a real token to .env"
    )


# ── Core sender ───────────────────────────────────────────────────────────────

def notify(text: str, parse_mode: str = "Markdown") -> None:
    """Send a message to the admin. Silently logs on failure — never raises."""
    try:
        resp = httpx.post(
            _TELEGRAM_URL,
            json={
                "chat_id": _CHAT_ID,
                "text": text,
                "parse_mode": parse_mode,
            },
            timeout=8.0,
        )
        if not resp.is_success:
            logger.error(
                f"[BOT] Telegram API error {resp.status_code}: {resp.text[:200]}"
            )
    except Exception as e:
        logger.error(f"[BOT] Notification failed: {e}")


# ── Formatters ────────────────────────────────────────────────────────────────

def _currency(value: float, market_type: MarketType) -> str:
    if market_type == MarketType.EQUITY:
        return f"₹{value:,.2f}"
    return f"${value:,.4f}"


def notify_trade_open(trade: dict) -> None:
    """Alert when a paper trade is opened."""
    market = trade.get("market_type")
    entry  = trade.get("entry_price", 0)
    sl     = trade.get("stop_loss")
    tp     = trade.get("take_profit")
    action = trade.get("action", "")
    asset  = trade.get("asset", "")

    icon = "🟢" if str(action).upper() == "BUY" else "🔴"
    lines = [
        f"{icon} *Paper {action} opened*",
        f"Asset: `{asset}`",
        f"Entry: {_currency(entry, market)}",
    ]
    if sl:
        lines.append(f"SL: {_currency(sl, market)}")
    if tp:
        lines.append(f"TP: {_currency(tp, market)}")
    lines.append(f"Qty: {trade.get('quantity', 0):.6f}")

    notify("\n".join(lines))


def notify_trade_close(trade: dict) -> None:
    """Alert when a paper trade is closed with P&L."""
    market     = trade.get("market_type")
    entry      = trade.get("entry_price", 0)
    exit_price = trade.get("exit_price", 0)
    pnl        = trade.get("pnl", 0)
    pnl_pct    = trade.get("pnl_pct", 0)
    reason     = (trade.get("close_reason") or "").replace("_", " ").upper()
    asset      = trade.get("asset", "")
    action     = trade.get("action", "")

    if pnl >= 0:
        result_icon = "✅"
        pnl_str = f"+{_currency(pnl, market)} (+{pnl_pct:.2f}%)"
    else:
        result_icon = "❌"
        pnl_str = f"{_currency(pnl, market)} ({pnl_pct:.2f}%)"

    notify(
        f"{result_icon} *Paper {action} closed* — {reason}\n"
        f"Asset: `{asset}`\n"
        f"Entry: {_currency(entry, market)} → Exit: {_currency(exit_price, market)}\n"
        f"P&L: *{pnl_str}*"
    )


def notify_signal(signal: dict) -> None:
    """Alert when a new signal is approved by the risk manager."""
    asset      = signal.get("asset", "")
    action     = signal.get("action", "")
    price      = signal.get("entry_price", 0)
    confidence = signal.get("confidence", 0)
    market     = signal.get("market_type")

    icon = "📈" if str(action).upper() == "BUY" else "📉"
    notify(
        f"{icon} *New signal approved*\n"
        f"Asset: `{asset}` — {action}\n"
        f"Price: {_currency(price, market)}\n"
        f"Confidence: {confidence:.0%}"
    )


def notify_error(context: str, error: Exception) -> None:
    """Alert when a pipeline job fails."""
    notify(
        f"⚠️ *Pipeline error*\n"
        f"Job: `{context}`\n"
        f"Error: {str(error)[:200]}"
    )


# ── Daily digest ──────────────────────────────────────────────────────────────

def send_daily_digest() -> None:
    """End-of-day P&L summary — scheduled at 15:35 IST (market close)."""
    today_start = datetime.combine(date.today(), datetime.min.time())

    with get_db() as db:
        closed_today = (
            db.query(Trade)
            .filter(
                Trade.is_paper == True,         # noqa: E712
                Trade.status == TradeStatus.CLOSED,
                Trade.closed_at >= today_start,
            )
            .all()
        )
        open_now = (
            db.query(Trade)
            .filter(
                Trade.is_paper == True,         # noqa: E712
                Trade.status == TradeStatus.OPEN,
            )
            .count()
        )

        total_pnl = sum(t.pnl or 0 for t in closed_today)
        wins      = sum(1 for t in closed_today if (t.pnl or 0) > 0)
        losses    = sum(1 for t in closed_today if (t.pnl or 0) <= 0)
        win_rate  = (wins / len(closed_today) * 100) if closed_today else 0

        pnl_icon = "📈" if total_pnl >= 0 else "📉"
        sign     = "+" if total_pnl >= 0 else ""

        lines = [
            f"🍊 *CytrusBot Daily Digest*",
            f"Date: {date.today().strftime('%d %b %Y')}",
            "",
            f"Trades closed today: {len(closed_today)}",
            f"Wins: {wins} | Losses: {losses} | Win rate: {win_rate:.0f}%",
            f"Today's P&L: {pnl_icon} *{sign}{total_pnl:.4f}*",
            f"Open positions: {open_now}",
        ]

        if closed_today:
            lines.append("\n*Today's trades:*")
            for t in closed_today:
                r = "✅" if (t.pnl or 0) >= 0 else "❌"
                pnl_val = t.pnl or 0
                lines.append(
                    f"{r} {t.action.value} {t.asset} "
                    f"| {'+' if pnl_val >= 0 else ''}{pnl_val:.4f} "
                    f"({t.close_reason or 'manual'})"
                )

        notify("\n".join(lines))
        logger.info(f"[BOT] Daily digest sent — {len(closed_today)} trades, P&L={total_pnl:.4f}")
