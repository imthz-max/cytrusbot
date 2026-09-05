"""
signals/risk_manager.py — CytrusBot
Phase 3: Risk Management Layer

Sits between signal generator (Phase 2) and trade executor (Phase 4).
Reads every unapproved signal and applies 6 checks in strict order:

  1. Kill-switch        — BotState "is_paused" == "true" (set manually via Telegram in Phase 7)
  2. Market hours       — NSE equity only; crypto is 24/7
  3. Daily loss limit   — sum today's closed trade P&L; halt if > DAILY_LOSS_LIMIT_PCT
  4. Max open positions — total open trades must be < MAX_OPEN_POSITIONS
  5. Market exposure    — max 2 concurrent positions per market type
  6. Signal quality     — confidence >= MIN_CONFIDENCE, stop-loss must be defined

Approved signals → approved=True  (Phase 4 executor picks these up)
Rejected signals → reject_reason set, approved stays False

Public API:
  run_risk_manager()  → (approved_count, rejected_count)
  pause_trading(reason)  → sets kill-switch (used by Phase 7 Telegram bot)
  resume_trading()       → clears kill-switch
  reset_daily_halt()     → called at midnight to clear daily-loss halt
  is_trading_paused()    → bool
"""

from __future__ import annotations

from datetime import datetime, date, timedelta
from typing import Optional

from loguru import logger
from sqlalchemy import func

import config
from db.database import get_db
from db.models import BotState, MarketType, Signal, SignalAction, Trade, TradeStatus
from utils.time_utils import is_nse_open

# Minimum confidence to approve a signal. Matches SENTIMENT_THRESHOLD in config
# conceptually but is a separate gate — confidence combines TA + sentiment.
MIN_CONFIDENCE: float = 0.40

# Per-market-type position cap. Prevents concentration in one market.
# E.g. with MAX_OPEN_POSITIONS=3: could have 2 crypto + 1 equity, not 3 crypto.
MAX_POSITIONS_PER_MARKET: int = 2


# ── BotState helpers ──────────────────────────────────────────────────────────

def _get_state(key: str, db) -> str:
    """Read a BotState key. Returns empty string if key doesn't exist."""
    row = db.query(BotState).filter(BotState.key == key).first()
    return (row.value or "").strip().lower() if row else ""


def _set_state(key: str, value: str, db) -> None:
    """Write a BotState key, creating the row if it doesn't exist."""
    row = db.query(BotState).filter(BotState.key == key).first()
    if row:
        row.value = value
        row.updated_at = datetime.utcnow()
    else:
        db.add(BotState(key=key, value=value))


# ── Individual risk checks ─────────────────────────────────────────────────────

def _check_kill_switch(db) -> tuple[bool, str]:
    """Fail if trading is manually paused."""
    if _get_state("is_paused", db) == "true":
        return False, "Kill-switch active — trading paused (use /resume to lift)"
    return True, ""


def _check_market_hours(signal: Signal) -> tuple[bool, str]:
    """Fail equity signals outside NSE hours. Crypto passes always."""
    if signal.market_type == MarketType.EQUITY and not is_nse_open():
        return False, "NSE market closed — signal held for next session"
    return True, ""


def _check_daily_loss_limit(signal: Signal, db) -> tuple[bool, str]:
    """Fail if today's realised losses exceed the configured daily limit.
    Calculates live from Trade table rather than using a stored counter,
    so it's always accurate even if the bot restarted mid-day.
    Checks equity and crypto capital pools separately.
    """
    today_start = datetime.combine(date.today(), datetime.min.time())

    for market, capital in [
        (MarketType.EQUITY, config.CAPITAL_INR),
        (MarketType.CRYPTO, config.CAPITAL_USDT),
    ]:
        daily_pnl = (
            db.query(func.sum(Trade.pnl))
            .filter(
                Trade.market_type == market,
                Trade.status == TradeStatus.CLOSED,
                Trade.closed_at >= today_start,
                Trade.pnl.isnot(None),
            )
            .scalar()
        ) or 0.0

        if daily_pnl < 0 and capital > 0:
            loss_pct = abs(daily_pnl / capital * 100)
            if loss_pct >= config.DAILY_LOSS_LIMIT_PCT:
                reason = (
                    f"Daily {market.value} loss limit hit "
                    f"({loss_pct:.1f}% >= {config.DAILY_LOSS_LIMIT_PCT}%) — "
                    f"trading halted for today"
                )
                _set_state("is_paused", "true", db)
                _set_state("pause_reason", "daily_loss", db)
                logger.warning(f"[RISK] {reason}")
                return False, reason

    return True, ""


def _check_max_positions(db) -> tuple[bool, str]:
    """Fail if total open positions are at the configured maximum."""
    open_count = (
        db.query(Trade)
        .filter(Trade.status == TradeStatus.OPEN)
        .count()
    )
    if open_count >= config.MAX_OPEN_POSITIONS:
        return False, (
            f"Max open positions reached "
            f"({open_count}/{config.MAX_OPEN_POSITIONS})"
        )
    return True, ""


def _check_market_exposure(signal: Signal, db) -> tuple[bool, str]:
    """Fail if this market type already has MAX_POSITIONS_PER_MARKET open trades.
    Prevents crypto volatility from wiping out equity capital and vice versa.
    """
    market_open = (
        db.query(Trade)
        .filter(
            Trade.status == TradeStatus.OPEN,
            Trade.market_type == signal.market_type,
        )
        .count()
    )
    if market_open >= MAX_POSITIONS_PER_MARKET:
        return False, (
            f"{signal.market_type.value} exposure cap reached "
            f"({market_open}/{MAX_POSITIONS_PER_MARKET} positions)"
        )
    return True, ""


def _check_signal_quality(signal: Signal) -> tuple[bool, str]:
    """Fail if confidence is too low or stop-loss is missing/invalid."""
    # Confidence gate
    conf = signal.confidence or 0.0
    if conf < MIN_CONFIDENCE:
        return False, f"Confidence too low ({conf:.2f} < {MIN_CONFIDENCE})"

    # Stop-loss must exist — we size positions using the SL distance
    if signal.stop_loss is None:
        return False, "No stop-loss defined — cannot size position safely"

    # SL must actually create a risk distance (not equal to entry)
    if signal.entry_price is not None:
        risk_distance = abs(signal.entry_price - signal.stop_loss)
        if risk_distance <= 0:
            return False, "Stop-loss equals entry price — zero risk distance"

    return True, ""


# ── Core evaluation ───────────────────────────────────────────────────────────

def _evaluate(signal: Signal, db) -> tuple[bool, str]:
    """Run all 6 checks in order. Returns (passed, reject_reason)."""
    checks = [
        ("kill_switch",     lambda: _check_kill_switch(db)),
        ("market_hours",    lambda: _check_market_hours(signal)),
        ("daily_loss",      lambda: _check_daily_loss_limit(signal, db)),
        ("max_positions",   lambda: _check_max_positions(db)),
        ("market_exposure", lambda: _check_market_exposure(signal, db)),
        ("signal_quality",  lambda: _check_signal_quality(signal)),
    ]
    for name, check in checks:
        passed, reason = check()
        if not passed:
            logger.debug(f"[RISK:{signal.asset}] Failed check '{name}': {reason}")
            return False, reason
    return True, ""


# ── Public: main runner ───────────────────────────────────────────────────────

def run_risk_manager() -> tuple[int, int]:
    """Evaluate all unapproved, unevaluated signals.

    A signal is "unevaluated" if approved=False AND reject_reason is None.
    Signals that already have a reject_reason from a previous run are skipped
    (they'd need to be cleared first to be re-evaluated, which Phase 7's
    Telegram bot can do for market-hours rejections specifically).

    Returns:
        (approved_count, rejected_count)
    """
    approved = rejected = 0

    with get_db() as db:
        pending = (
            db.query(Signal)
            .filter(
                Signal.approved == False,    # noqa: E712
                Signal.reject_reason.is_(None),
            )
            .all()
        )

        if not pending:
            logger.debug("[RISK] No pending signals to evaluate")
            return 0, 0

        logger.info(f"[RISK] Evaluating {len(pending)} pending signal(s)")

        for signal in pending:
            passed, reason = _evaluate(signal, db)
            if passed:
                signal.approved = True
                approved += 1
                logger.info(
                    f"[RISK:{signal.asset}] ✓ APPROVED — "
                    f"{signal.action.value} @ {signal.entry_price}"
                )
            else:
                signal.reject_reason = reason
                rejected += 1
                logger.info(
                    f"[RISK:{signal.asset}] ✗ REJECTED — {reason}"
                )

    logger.info(f"[RISK] Done — {approved} approved, {rejected} rejected")
    return approved, rejected


# ── Public: kill-switch controls (used by Phase 7 Telegram bot) ──────────────

def pause_trading(reason: str = "manual") -> None:
    """Activate the kill-switch. All future signals will be rejected."""
    with get_db() as db:
        _set_state("is_paused", "true", db)
        _set_state("pause_reason", reason, db)
    logger.warning(f"[RISK] Trading PAUSED — reason: {reason}")


def resume_trading() -> None:
    """Clear the kill-switch. Trading resumes on next signal run."""
    with get_db() as db:
        _set_state("is_paused", "false", db)
        _set_state("pause_reason", "", db)
    logger.info("[RISK] Trading RESUMED")


def is_trading_paused() -> bool:
    """Return True if the kill-switch is currently active."""
    with get_db() as db:
        return _get_state("is_paused", db) == "true"


def reset_daily_halt() -> None:
    """Called at midnight (scheduled in main.py).
    Clears a daily-loss-triggered halt so trading can resume the next day.
    Does NOT clear a manual pause — only the admin can do that via /resume.
    """
    with get_db() as db:
        if (
            _get_state("is_paused", db) == "true"
            and _get_state("pause_reason", db) == "daily_loss"
        ):
            _set_state("is_paused", "false", db)
            _set_state("pause_reason", "", db)
            logger.info("[RISK] Daily halt cleared — new trading day started")
