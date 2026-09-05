"""
tests/test_live_trader_dryrun.py — Dry‑run integration test for live_trader.
"""

import os
import sys
from pathlib import Path

# Ensure dry‑run mode is active before importing any project modules
os.environ["DRY_RUN_LIVE"] = "true"

# Ensure project root is on sys.path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db.database import init_db, get_db
from db.models import MarketType, Signal, SignalAction, Trade, TradeStatus
from executor.live_trader import run_live_trader
from utils.logger import setup_logger

# Use the same logger setup as other tests
setup_logger()


def _clean_test_data() -> None:
    """Remove any test artifacts from previous runs."""
    with get_db() as db:
        db.query(Trade).filter(Trade.asset.like("TEST_%")).delete(synchronize_session=False)
        db.query(Signal).filter(Signal.asset.like("TEST_%")).delete(synchronize_session=False)


def _make_approved_signal(
    asset: str = "TEST_DRYRUN",
    market_type: MarketType = MarketType.CRYPTO,
    action: SignalAction = SignalAction.BUY,
    entry_price: float = 100.0,
    stop_loss: float = 90.0,
    take_profit: float = 130.0,
    confidence: float = 0.8,
) -> int:
    """Insert an approved signal and return its DB id."""
    with get_db() as db:
        s = Signal(
            asset=asset,
            market_type=market_type,
            action=action,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            confidence=confidence,
            approved=True,
            reject_reason=None,
        )
        db.add(s)
        db.flush()
        return s.id


def _get_trade_record(asset: str) -> dict:
    """Fetch a trade row as a plain dict for assertions."""
    with get_db() as db:
        t = db.query(Trade).filter(Trade.asset == asset).first()
        if not t:
            return {}
        return {
            "status": t.status,
            "entry_price": t.entry_price,
            "quantity": t.quantity,
            "pnl": t.pnl,
            "pnl_pct": t.pnl_pct,
            "close_reason": t.close_reason,
            "is_paper": t.is_paper,
        }


def test_live_trader_dry_run_flow() -> None:
    """End‑to‑end dry‑run verification:
    1. Create an approved signal.
    2. Run the live trader once – should open a trade using MockBroker.
    3. Run the live trader again with a price that hits TP – should close the trade.
    """
    # Ensure dry‑run mode is active for this test
    os.environ["DRY_RUN_LIVE"] = "true"

    # Initialise DB schema (idempotent)
    init_db()
    _clean_test_data()

    # Step 1 – seed signal
    _make_approved_signal()

    # Monkey‑patch the price fetcher to return the entry price for the first run
    from executor import live_trader as lt
    original_fetch = lt.fetch_current_price
    lt.fetch_current_price = lambda asset, market_type: 100.0

    try:
        opened, closed = run_live_trader()
        assert opened == 1, f"Expected 1 opened trade, got {opened}"
        assert closed == 0, f"Expected 0 closed trades on first run, got {closed}"
        trade = _get_trade_record("TEST_DRYRUN")
        assert trade["status"] == TradeStatus.OPEN, "Trade should be OPEN after first run"
        assert trade["is_paper"] is False, "Live trader should mark trade as real (not paper) in dry-run mode"
        # Step 2 – simulate TP hit
        lt.fetch_current_price = lambda asset, market_type: 135.0  # above TP
        opened2, closed2 = run_live_trader()
        assert opened2 == 0, f"Expected 0 new opens on second run, got {opened2}"
        assert closed2 == 1, f"Expected 1 closed trade on TP hit, got {closed2}"
        trade = _get_trade_record("TEST_DRYRUN")
        assert trade["status"] == TradeStatus.CLOSED, "Trade should be CLOSED after TP hit"
        assert trade["close_reason"] == "take_profit", "Close reason should be TP"
        assert trade["pnl"] > 0, "TP hit should generate a profit"
    finally:
        # Restore original fetcher to avoid side effects on other tests
        lt.fetch_current_price = original_fetch
        _clean_test_data()
