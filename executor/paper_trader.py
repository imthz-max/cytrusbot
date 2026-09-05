"""
executor/paper_trader.py — CytrusBot
Phase 5: Paper Trading Engine

Simulates order execution against live prices without placing real orders.
This phase validates that the strategy is actually profitable before Phase 4
broker integration risks real capital.

Pipeline position:
  Signal (approved=True) → paper_trader → Trade (is_paper=True)
                                        → monitors SL/TP → Trade (CLOSED, P&L set)

Two responsibilities per run:
  1. open_new_trades()   — find approved signals with no trade yet, simulate entry
  2. check_exits()       — check all open paper trades against current prices

Position sizing formula (risk-based):
  capital       = CAPITAL_INR (equity) or CAPITAL_USDT (crypto)
  risk_amount   = capital × (MAX_RISK_PER_TRADE_PCT / 100)
  risk_distance = |entry_price - stop_loss|
  quantity      = risk_amount / risk_distance

This risks exactly MAX_RISK_PER_TRADE_PCT% of capital per trade regardless
of asset price, which keeps position sizes appropriate across different
price scales (e.g. ₹1300 RELIANCE vs ₹258 ETERNAL).

Phase 4 note: When broker integration is added, the open_new_trades() and
check_exits() functions get replaced with real broker API calls. The Trade
model and P&L logic stay identical — only the price source changes.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from loguru import logger

import config
from db.database import get_db
from db.models import MarketType, Signal, SignalAction, Trade, TradeStatus
from scrapers.price_fetcher import fetch_current_price


# ── Position sizing ───────────────────────────────────────────────────────────

def _calculate_quantity(
    market_type: MarketType,
    entry_price: float,
    stop_loss: float,
) -> Optional[float]:
    """Risk-based position sizing.
    Returns None if risk distance is zero or prices are invalid.
    """
    capital = (
        config.CAPITAL_INR
        if market_type == MarketType.EQUITY
        else config.CAPITAL_USDT
    )
    risk_amount = capital * (config.MAX_RISK_PER_TRADE_PCT / 100)
    risk_distance = abs(entry_price - stop_loss)

    if risk_distance <= 0 or entry_price <= 0:
        logger.warning(
            f"[PAPER] Cannot size position — "
            f"entry={entry_price}, SL={stop_loss}, distance={risk_distance}"
        )
        return None

    quantity = risk_amount / risk_distance
    return round(quantity, 6)


# ── P&L calculation ───────────────────────────────────────────────────────────

def _calculate_pnl(trade: Trade, exit_price: float) -> tuple[float, float]:
    """Return (pnl_absolute, pnl_pct_of_capital).
    BUY  profit = price went up
    SELL profit = price went down (short simulation)
    """
    capital = (
        config.CAPITAL_INR
        if trade.market_type == MarketType.EQUITY
        else config.CAPITAL_USDT
    )
    if trade.action == SignalAction.BUY:
        pnl = (exit_price - trade.entry_price) * trade.quantity
    else:
        pnl = (trade.entry_price - exit_price) * trade.quantity

    pnl_pct = (pnl / capital * 100) if capital > 0 else 0.0
    return round(pnl, 4), round(pnl_pct, 4)


# ── Exit condition check ──────────────────────────────────────────────────────

def _check_exit(trade: Trade, current_price: float) -> Optional[str]:
    """Return exit reason string if SL or TP is hit, else None.
    Also exits if price data is clearly invalid (zero or negative).
    """
    if current_price <= 0:
        return None

    sl = trade.stop_loss
    tp = trade.take_profit

    if trade.action == SignalAction.BUY:
        if sl is not None and current_price <= sl:
            return "stop_loss"
        if tp is not None and current_price >= tp:
            return "take_profit"
    elif trade.action == SignalAction.SELL:
        if sl is not None and current_price >= sl:
            return "stop_loss"
        if tp is not None and current_price <= tp:
            return "take_profit"

    return None


# ── Core operations ───────────────────────────────────────────────────────────

def _open_new_trades(db) -> int:
    """Find approved signals with no existing trade and open paper trades.
    Returns count of trades opened.
    """
    # Approved signals that don't have a Trade row yet
    existing_signal_ids = {
        t.signal_id for t in db.query(Trade.signal_id).all()
        if t.signal_id is not None
    }
    pending_signals = (
        db.query(Signal)
        .filter(
            Signal.approved == True,        # noqa: E712
            Signal.action != SignalAction.HOLD,
        )
        .all()
    )

    opened = 0
    for signal in pending_signals:
        if signal.id in existing_signal_ids:
            continue   # trade already exists for this signal

        # Get current market price for entry
        current_price = fetch_current_price(signal.asset, signal.market_type)
        if current_price is None:
            logger.warning(f"[PAPER] Cannot open trade for {signal.asset} — price unavailable")
            continue

        # Use signal's SL/TP as-is (set by signal generator using ATR)
        quantity = _calculate_quantity(
            signal.market_type,
            current_price,
            signal.stop_loss,
        )
        if quantity is None:
            continue

        trade = Trade(
            signal_id=signal.id,
            asset=signal.asset,
            market_type=signal.market_type,
            action=signal.action,
            entry_price=round(current_price, 4),
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit,
            quantity=quantity,
            status=TradeStatus.OPEN,
            is_paper=True,
            opened_at=datetime.utcnow(),
        )
        db.add(trade)
        opened += 1

        logger.info(
            f"[PAPER] Opened {signal.action.value} {signal.asset} | "
            f"entry={current_price:.4f} | "
            f"qty={quantity:.6f} | "
            f"SL={signal.stop_loss} | TP={signal.take_profit}"
        )

    return opened


def _check_exits(db) -> int:
    """Check all open paper trades against current prices.
    Closes any that have hit SL or TP.
    Returns count of trades closed.
    """
    open_trades = (
        db.query(Trade)
        .filter(
            Trade.status == TradeStatus.OPEN,
            Trade.is_paper == True,         # noqa: E712
        )
        .all()
    )

    if not open_trades:
        logger.debug("[PAPER] No open paper trades to check")
        return 0

    closed = 0
    for trade in open_trades:
        current_price = fetch_current_price(trade.asset, trade.market_type)
        if current_price is None:
            logger.warning(f"[PAPER] Price unavailable for {trade.asset} — skipping exit check")
            continue

        exit_reason = _check_exit(trade, current_price)
        if exit_reason is None:
            logger.debug(
                f"[PAPER] {trade.asset} still open | "
                f"price={current_price:.4f} | "
                f"SL={trade.stop_loss} | TP={trade.take_profit}"
            )
            continue

        pnl, pnl_pct = _calculate_pnl(trade, current_price)
        trade.exit_price  = round(current_price, 4)
        trade.pnl         = pnl
        trade.pnl_pct     = pnl_pct
        trade.status      = TradeStatus.CLOSED
        trade.close_reason = exit_reason
        trade.closed_at   = datetime.utcnow()
        closed += 1

        result = "PROFIT" if pnl >= 0 else "LOSS"
        logger.info(
            f"[PAPER] Closed {trade.asset} via {exit_reason.upper()} | "
            f"entry={trade.entry_price:.4f} exit={current_price:.4f} | "
            f"P&L={pnl:+.4f} ({pnl_pct:+.2f}%) [{result}]"
        )

    return closed


# ── Public runner ─────────────────────────────────────────────────────────────

def run_paper_trader() -> tuple[int, int]:
    """Main entry point — called by scheduler every 15 minutes.
    Returns (trades_opened, trades_closed).
    """
    opened = closed = 0
    with get_db() as db:
        opened = _open_new_trades(db)
        closed = _check_exits(db)

    logger.info(f"[PAPER] Run complete — {opened} opened, {closed} closed")
    return opened, closed


def get_recent_trade_events(minutes: int = 20) -> tuple[list[dict], list[dict]]:
    """Return (opened, closed) trade dicts from the last N minutes.
    Used by main.py to build Telegram notifications after each engine run.
    Returns plain dicts so the session can be closed before notifying.
    """
    cutoff = datetime.utcnow() - timedelta(minutes=minutes)
    with get_db() as db:
        opened = [
            {
                "asset":       t.asset,
                "market_type": t.market_type,
                "action":      t.action.value if t.action else "",
                "entry_price": t.entry_price,
                "stop_loss":   t.stop_loss,
                "take_profit": t.take_profit,
                "quantity":    t.quantity,
            }
            for t in db.query(Trade)
            .filter(Trade.is_paper == True, Trade.opened_at >= cutoff)  # noqa: E712
            .all()
        ]
        closed = [
            {
                "asset":        t.asset,
                "market_type":  t.market_type,
                "action":       t.action.value if t.action else "",
                "entry_price":  t.entry_price,
                "exit_price":   t.exit_price,
                "pnl":          t.pnl,
                "pnl_pct":      t.pnl_pct,
                "close_reason": t.close_reason,
            }
            for t in db.query(Trade)
            .filter(Trade.is_paper == True, Trade.closed_at >= cutoff)  # noqa: E712
            .all()
        ]
    return opened, closed


def get_paper_summary() -> dict:
    """Return summary stats for all paper trades — used by Phase 7 Telegram bot."""
    with get_db() as db:
        all_paper = (
            db.query(Trade)
            .filter(Trade.is_paper == True)     # noqa: E712
            .all()
        )
        open_trades  = [t for t in all_paper if t.status == TradeStatus.OPEN]
        closed_trades = [t for t in all_paper if t.status == TradeStatus.CLOSED]

        total_pnl    = sum(t.pnl or 0 for t in closed_trades)
        wins         = sum(1 for t in closed_trades if (t.pnl or 0) > 0)
        losses       = sum(1 for t in closed_trades if (t.pnl or 0) <= 0)
        win_rate     = (wins / len(closed_trades) * 100) if closed_trades else 0.0

        return {
            "open_count":    len(open_trades),
            "closed_count":  len(closed_trades),
            "total_pnl":     round(total_pnl, 4),
            "wins":          wins,
            "losses":        losses,
            "win_rate_pct":  round(win_rate, 1),
        }
