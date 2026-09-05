"""
executor/execution_engine.py — CytrusBot
Phase 6: Execution Engine

Orchestrates the full trade lifecycle in the correct order:

  1. reconcile_on_startup()  — called once at boot, verifies position state
  2. run_execution_engine()  — called every 15 min by scheduler:
       a. Stale signal expiry  — approved signals > SIGNAL_MAX_AGE_HOURS old
                                 with no trade get expired so stale prices
                                 don't trigger entries on next cycle
       b. Idempotent execution — delegates to paper_trader.run_paper_trader()
                                 which already uses signal_id as the idempotency
                                 key; this layer logs and verifies the guarantee
       c. Exit monitoring      — also via paper_trader (SL/TP checks)

Phase 4 note: when broker adapters are added, only step (b) changes —
paper_trader.run_paper_trader() gets replaced/supplemented by a broker
execution call. Steps (a) and (c) remain identical.

Returns a summary dict so Phase 7's Telegram bot can report execution status.
"""
from __future__ import annotations
import config

from executor.live_trader import run_live_trader

from datetime import datetime, timedelta

from loguru import logger

from db.database import get_db
from db.models import MarketType, Signal, Trade, TradeStatus
from executor.paper_trader import run_paper_trader, get_paper_summary

# Approved signals with no trade after this many hours are too stale to execute.
# Price structure will have changed — better to wait for a fresh signal.
SIGNAL_MAX_AGE_HOURS: int = 4

# Open trades older than this trigger a warning (might be stuck).
TRADE_MAX_OPEN_HOURS: int = 24


# ── Stale signal cleanup ──────────────────────────────────────────────────────

def _expire_stale_signals(db) -> int:
    """Expire approved signals that are too old to safely execute.

    A signal is stale if:
    - It is approved (approved=True, reject_reason=None)
    - It has no corresponding Trade row (was never executed)
    - It was created more than SIGNAL_MAX_AGE_HOURS ago

    Stale signals are marked rejected with a clear reason so the risk
    manager doesn't re-evaluate them on the next run. Returns count expired.
    """
    cutoff = datetime.utcnow() - timedelta(hours=SIGNAL_MAX_AGE_HOURS)

    approved_signals = (
        db.query(Signal)
        .filter(
            Signal.approved == True,            # noqa: E712
            Signal.reject_reason.is_(None),
            Signal.created_at < cutoff,
        )
        .all()
    )

    expired = 0
    for signal in approved_signals:
        has_trade = (
            db.query(Trade.id)
            .filter(Trade.signal_id == signal.id)
            .first()
        )
        if has_trade:
            continue  # already executed — don't expire

        signal.approved = False
        signal.reject_reason = (
            f"Signal expired — no execution within {SIGNAL_MAX_AGE_HOURS}h "
            f"(created at {signal.created_at.strftime('%H:%M UTC')})"
        )
        expired += 1
        logger.warning(
            f"[EXEC] Expired stale signal: {signal.asset} "
            f"{signal.action.value} created at {signal.created_at}"
        )

    if expired:
        logger.info(f"[EXEC] {expired} stale signal(s) expired")

    return expired


# ── Idempotency verification ──────────────────────────────────────────────────

def _verify_idempotency(db) -> None:
    """Check for any signal_id with multiple Trade rows — this should never
    happen but is logged as an ERROR if found so it can be investigated.
    Purely diagnostic; does not modify any data.
    """
    from sqlalchemy import func

    duplicates = (
        db.query(Trade.signal_id, func.count(Trade.id).label("count"))
        .filter(Trade.signal_id.isnot(None))
        .group_by(Trade.signal_id)
        .having(func.count(Trade.id) > 1)
        .all()
    )

    for signal_id, count in duplicates:
        logger.error(
            f"[EXEC] IDEMPOTENCY VIOLATION: signal_id={signal_id} "
            f"has {count} Trade rows — investigate immediately"
        )


# ── Startup reconciliation ────────────────────────────────────────────────────

def reconcile_on_startup() -> None:
    """Called once when the bot starts. Verifies open position state before
    any new trades are opened. Logs warnings for suspicious states but does
    NOT auto-close or modify trades — that requires human review.

    Checks:
    - Open trades whose originating signal was later rejected (race condition)
    - Open trades that have been open > TRADE_MAX_OPEN_HOURS (possibly stuck)
    - Idempotency violations (duplicate trades for same signal)
    """
    logger.info("[EXEC] Running startup reconciliation...")

    with get_db() as db:
        open_trades = (
            db.query(Trade)
            .filter(
                Trade.status == TradeStatus.OPEN,
                Trade.is_paper == True,         # noqa: E712
            )
            .all()
        )

        if not open_trades:
            logger.info("[EXEC] Reconciliation: no open paper trades")
        else:
            logger.info(f"[EXEC] Reconciliation: checking {len(open_trades)} open trade(s)")

        for trade in open_trades:
            # Check 1: originating signal validity
            if trade.signal_id is not None:
                signal = db.query(Signal).filter(Signal.id == trade.signal_id).first()
                if signal and not signal.approved:
                    logger.warning(
                        f"[EXEC] Trade id={trade.id} ({trade.asset}) was opened "
                        f"from a signal that is now rejected: '{signal.reject_reason}' "
                        f"— review manually"
                    )

            # Check 2: trade age
            if trade.opened_at:
                age_hours = (datetime.utcnow() - trade.opened_at).total_seconds() / 3600
                if age_hours > TRADE_MAX_OPEN_HOURS:
                    logger.warning(
                        f"[EXEC] Trade id={trade.id} ({trade.asset} "
                        f"{trade.action.value}) has been open for "
                        f"{age_hours:.1f}h — SL={trade.stop_loss} TP={trade.take_profit}"
                    )

        # Check 3: idempotency
        _verify_idempotency(db)

    logger.info("[EXEC] Startup reconciliation complete")


# ── Main runner ───────────────────────────────────────────────────────────────

def run_execution_engine() -> dict:
    """Main orchestrator — called by the scheduler every 15 minutes.

    Execution order matters:
      1. Expire stale signals FIRST so the paper trader doesn't try
         to open trades on prices that are hours old.
      2. Run paper trader (open new trades + check exits).
      3. Verify idempotency as a passive safety check.

    Returns:
        dict with stale_expired, trades_opened, trades_closed, paper_summary
    """
    logger.info("[EXEC] Execution engine started")

    # Step 1: expire stale signals
    with get_db() as db:
        stale_expired = _expire_stale_signals(db)

    # Step 2: paper trader (open new trades + check exits)
    if config.PAPER_MODE:
        trades_opened, trades_closed = run_paper_trader()
    else:
        trades_opened, trades_closed = run_live_trader()

    # Step 3: passive idempotency check
    with get_db() as db:
        _verify_idempotency(db)

    summary = {
        "stale_expired":  stale_expired,
        "trades_opened":  trades_opened,
        "trades_closed":  trades_closed,
        "paper_summary":  get_paper_summary(),
    }

    logger.info(
        f"[EXEC] Engine complete — "
        f"expired={stale_expired} opened={trades_opened} closed={trades_closed}"
    )
    return summary
