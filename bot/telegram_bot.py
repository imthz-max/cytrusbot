"""
bot/telegram_bot.py — CytrusBot
Phase 7: Telegram command handler.

Runs in a background thread (daemon) so the main scheduler loop
continues unblocked. Uses python-telegram-bot v22 async API.

Commands:
  /start   — welcome + command list
  /status  — open paper trades + kill-switch state
  /pause   — activate kill-switch (admin only)
  /resume  — deactivate kill-switch (admin only)
  /signals — latest approved signals
  /summary — paper trading P&L summary
  /help    — command list

All commands are admin-only. Non-admin users get a silent ignore.
"""

from __future__ import annotations

import asyncio
import threading
from datetime import datetime, timedelta
from functools import wraps

from loguru import logger
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

import config
from db.database import get_db
from db.models import MarketType, Signal, SignalAction, Trade, TradeStatus
from signals.risk_manager import is_trading_paused, pause_trading, resume_trading


# ── Admin guard ───────────────────────────────────────────────────────────────

def admin_only(handler):
    """Decorator: silently ignore non-admin users."""
    @wraps(handler)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_user.id != config.TELEGRAM_ADMIN_USER_ID:
            logger.warning(
                f"[BOT] Unauthorized command from user {update.effective_user.id}"
            )
            return
        return await handler(update, context)
    return wrapper


# ── Helpers ───────────────────────────────────────────────────────────────────

def _currency(value: float, market_type: MarketType) -> str:
    if market_type == MarketType.EQUITY:
        return f"₹{value:,.2f}"
    return f"${value:,.4f}"


# ── Command handlers ──────────────────────────────────────────────────────────

@admin_only
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "🍊 *CytrusBot is alive*\n\n"
        "Commands:\n"
        "/status — open trades + system state\n"
        "/signals — latest approved signals\n"
        "/summary — paper trading P&L stats\n"
        "/pause — activate kill-switch\n"
        "/resume — deactivate kill-switch\n"
        "/help — this message",
        parse_mode="Markdown",
    )


@admin_only
async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await cmd_start(update, context)


@admin_only
async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    paused = is_trading_paused()
    switch = "🔴 PAUSED" if paused else "🟢 ACTIVE"

    with get_db() as db:
        open_trades = (
            db.query(Trade)
            .filter(Trade.status == TradeStatus.OPEN, Trade.is_paper == True)  # noqa: E712
            .order_by(Trade.opened_at.desc())
            .limit(10)
            .all()
        )

        lines = [
            "📊 *CytrusBot Status*",
            f"Mode: PAPER TRADING",
            f"Kill-switch: {switch}",
            "",
        ]

        if not open_trades:
            lines.append("No open paper trades.")
        else:
            lines.append(f"*Open trades ({len(open_trades)}):*")
            for t in open_trades:
                icon  = "🟢" if t.action == SignalAction.BUY else "🔴"
                entry = _currency(t.entry_price, t.market_type)
                age   = ""
                if t.opened_at:
                    h = (datetime.utcnow() - t.opened_at).total_seconds() / 3600
                    age = f" | {h:.1f}h open"
                lines.append(
                    f"{icon} {t.action.value} `{t.asset}` "
                    f"@ {entry}{age}"
                )

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


@admin_only
async def cmd_pause(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if is_trading_paused():
        await update.message.reply_text("⏸️ Trading is already paused.")
        return
    pause_trading("manual")
    await update.message.reply_text(
        "⏸️ *Kill-switch activated*\n"
        "All new signals will be rejected.\n"
        "Use /resume to lift.",
        parse_mode="Markdown",
    )
    logger.info("[BOT] Kill-switch activated via Telegram /pause")


@admin_only
async def cmd_resume(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_trading_paused():
        await update.message.reply_text("▶️ Trading is already active.")
        return
    resume_trading()
    await update.message.reply_text(
        "▶️ *Kill-switch cleared*\n"
        "Trading will resume on the next cycle.",
        parse_mode="Markdown",
    )
    logger.info("[BOT] Kill-switch cleared via Telegram /resume")


@admin_only
async def cmd_signals(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    cutoff = datetime.utcnow() - timedelta(hours=24)
    with get_db() as db:
        signals = (
            db.query(Signal)
            .filter(Signal.created_at >= cutoff)
            .order_by(Signal.created_at.desc())
            .limit(10)
            .all()
        )

        if not signals:
            await update.message.reply_text("No signals in the last 24h.")
            return

        lines = ["📡 *Recent signals (24h):*", ""]
        for s in signals:
            if s.approved:
                state = "✅ approved"
            elif s.reject_reason:
                short = (s.reject_reason or "")[:30]
                state = f"❌ {short}"
            else:
                state = "⏳ pending"

            icon = "📈" if s.action == SignalAction.BUY else "📉"
            lines.append(
                f"{icon} {s.action.value} `{s.asset}` "
                f"| conf={s.confidence:.0%} | {state}"
            )

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


@admin_only
async def cmd_summary(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with get_db() as db:
        all_paper = (
            db.query(Trade)
            .filter(Trade.is_paper == True)  # noqa: E712
            .all()
        )
        open_count   = sum(1 for t in all_paper if t.status == TradeStatus.OPEN)
        closed       = [t for t in all_paper if t.status == TradeStatus.CLOSED]
        total_pnl    = sum(t.pnl or 0 for t in closed)
        wins         = sum(1 for t in closed if (t.pnl or 0) > 0)
        losses       = sum(1 for t in closed if (t.pnl or 0) <= 0)
        win_rate     = (wins / len(closed) * 100) if closed else 0

        pnl_icon = "📈" if total_pnl >= 0 else "📉"
        sign     = "+" if total_pnl >= 0 else ""

        await update.message.reply_text(
            f"📊 *Paper Trading Summary*\n\n"
            f"Open positions: {open_count}\n"
            f"Total closed: {len(closed)}\n"
            f"Wins: {wins} | Losses: {losses}\n"
            f"Win rate: {win_rate:.0f}%\n"
            f"Total P&L: {pnl_icon} *{sign}{total_pnl:.4f}*",
            parse_mode="Markdown",
        )


# ── Bot setup + background thread ─────────────────────────────────────────────

async def _run_bot_async() -> None:
    app = Application.builder().token(config.TELEGRAM_BOT_TOKEN).build()
    app.add_handler(CommandHandler("start",   cmd_start))
    app.add_handler(CommandHandler("help",    cmd_help))
    app.add_handler(CommandHandler("status",  cmd_status))
    app.add_handler(CommandHandler("pause",   cmd_pause))
    app.add_handler(CommandHandler("resume",  cmd_resume))
    app.add_handler(CommandHandler("signals", cmd_signals))
    app.add_handler(CommandHandler("summary", cmd_summary))

    # Use manual lifecycle instead of app.run_polling() — run_polling() tries
    # to register OS signal handlers which Python only allows in the main thread.
    # This pattern avoids that restriction while keeping full polling behaviour.
    async with app:
        await app.start()
        await app.updater.start_polling(drop_pending_updates=True)
        logger.info("[BOT] Telegram bot polling started")
        try:
            while True:
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            pass
        finally:
            await app.updater.stop()


def _run_bot_thread() -> None:
    """Target for the background thread — runs the async bot in its own loop."""
    asyncio.run(_run_bot_async())


def start_bot_thread() -> threading.Thread:
    """Start the Telegram bot in a daemon background thread.
    Returns the thread so main.py can log its state.
    Daemon=True means the thread dies automatically when main exits.
    """
    thread = threading.Thread(target=_run_bot_thread, name="TelegramBot", daemon=True)
    thread.start()
    logger.info("[BOT] Telegram bot thread started")
    return thread
