"""
tests/test_phase6.py — CytrusBot
Smoke test for Phase 6: Execution Engine.

Tests stale signal expiry, idempotency guarantee, and startup reconciliation.
All tests use synthetic data — no live price fetch needed.

Run: python -m tests.test_phase6
"""

import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from utils.logger import setup_logger
setup_logger()

from db.database import init_db, get_db
from db.models import MarketType, Signal, SignalAction, Trade, TradeStatus
from executor.execution_engine import (
    run_execution_engine,
    reconcile_on_startup,
    SIGNAL_MAX_AGE_HOURS,
)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _clean() -> None:
    with get_db() as db:
        db.query(Trade).filter(Trade.asset.like("TEST_%")).delete(synchronize_session=False)
        db.query(Signal).filter(Signal.asset.like("TEST_%")).delete(synchronize_session=False)
        # Also clear any unevaluated real signals
        db.query(Signal).filter(
            Signal.approved == True,        # noqa: E712
            Signal.reject_reason.is_(None),
        ).delete(synchronize_session=False)


def _make_signal(
    asset: str,
    approved: bool = True,
    hours_old: float = 0,
    stop_loss: float = 90.0,
    take_profit: float = 130.0,
) -> int:
    with get_db() as db:
        created = datetime.utcnow() - timedelta(hours=hours_old)
        s = Signal(
            asset=asset,
            market_type=MarketType.CRYPTO,
            action=SignalAction.BUY,
            entry_price=100.0,
            stop_loss=stop_loss,
            take_profit=take_profit,
            confidence=0.75,
            approved=approved,
            reject_reason=None,
            created_at=created,
        )
        db.add(s)
        db.flush()
        return s.id


def _get_signal(asset: str) -> dict:
    with get_db() as db:
        s = db.query(Signal).filter(Signal.asset == asset).first()
        if not s:
            return {}
        return {
            "approved": s.approved,
            "reject_reason": s.reject_reason,
        }


def _make_open_trade(asset: str, signal_id: int = None, hours_open: float = 0) -> int:
    with get_db() as db:
        opened_at = datetime.utcnow() - timedelta(hours=hours_open)
        t = Trade(
            signal_id=signal_id,
            asset=asset,
            market_type=MarketType.CRYPTO,
            action=SignalAction.BUY,
            entry_price=100.0,
            stop_loss=90.0,
            take_profit=130.0,
            quantity=1.0,
            status=TradeStatus.OPEN,
            is_paper=True,
            opened_at=opened_at,
        )
        db.add(t)
        db.flush()
        return t.id


def _trade_count(asset: str) -> int:
    with get_db() as db:
        return db.query(Trade).filter(Trade.asset == asset).count()


# ── Tests ─────────────────────────────────────────────────────────────────────

def test_stale_signal_expiry() -> None:
    print("\n[1] Stale signal expiry...")
    _clean()

    # Fresh signal — should NOT be expired
    _make_signal("TEST_FRESH", hours_old=1.0)
    # Stale signal — older than SIGNAL_MAX_AGE_HOURS, no trade
    _make_signal("TEST_STALE", hours_old=SIGNAL_MAX_AGE_HOURS + 1)

    # Monkeypatch paper trader to do nothing (we're only testing expiry here)
    from executor import paper_trader as pt
    original = pt.fetch_current_price
    pt.fetch_current_price = lambda a, m: None  # block price fetch → no trades opened

    try:
        result = run_execution_engine()
    finally:
        pt.fetch_current_price = original

    assert result["stale_expired"] == 1, \
        f"Expected 1 stale expired, got {result['stale_expired']}"

    fresh = _get_signal("TEST_FRESH")
    stale = _get_signal("TEST_STALE")

    assert fresh["approved"] is True, "Fresh signal should still be approved"
    assert stale["approved"] is False, "Stale signal should be de-approved"
    assert stale["reject_reason"] and "expired" in stale["reject_reason"].lower(), \
        f"Expected expiry reason, got: {stale['reject_reason']}"

    print(f"   PASS — stale signal expired after {SIGNAL_MAX_AGE_HOURS}h, fresh signal untouched")


def test_stale_signal_with_trade_not_expired() -> None:
    print("\n[2] Stale signal with existing trade NOT expired...")
    _clean()

    sig_id = _make_signal("TEST_STALE_EXEC", hours_old=SIGNAL_MAX_AGE_HOURS + 2)
    _make_open_trade("TEST_STALE_EXEC", signal_id=sig_id)  # trade already exists

    from executor import paper_trader as pt
    original = pt.fetch_current_price
    pt.fetch_current_price = lambda a, m: None

    try:
        result = run_execution_engine()
    finally:
        pt.fetch_current_price = original

    assert result["stale_expired"] == 0, \
        f"Signal with existing trade should NOT be expired, got {result['stale_expired']}"
    sig = _get_signal("TEST_STALE_EXEC")
    assert sig["approved"] is True, \
        "Signal with trade should remain approved even if old"
    print("   PASS — stale signal with existing trade correctly preserved")


def test_idempotency() -> None:
    print("\n[3] Idempotency — run twice, one trade created...")
    _clean()

    _make_signal("TEST_IDEM")

    from executor import paper_trader as pt
    original = pt.fetch_current_price
    pt.fetch_current_price = lambda a, m: 100.0

    try:
        result1 = run_execution_engine()
        result2 = run_execution_engine()  # second run — should open 0 new trades
    finally:
        pt.fetch_current_price = original

    assert result1["trades_opened"] == 1, \
        f"Expected 1 trade on first run, got {result1['trades_opened']}"
    assert result2["trades_opened"] == 0, \
        f"Expected 0 trades on second run (idempotency), got {result2['trades_opened']}"
    assert _trade_count("TEST_IDEM") == 1, \
        f"Expected exactly 1 trade in DB, got {_trade_count('TEST_IDEM')}"

    print("   PASS — exactly 1 trade created despite running engine twice")


def test_reconcile_on_startup() -> None:
    print("\n[4] Startup reconciliation — no crash on open trades...")
    _clean()

    # Normal open trade
    _make_open_trade("TEST_RECON_OK", hours_open=1)
    # Long-running trade (>24h) — should log warning but not crash
    _make_open_trade("TEST_RECON_OLD", hours_open=25)

    # Should not raise any exception
    try:
        reconcile_on_startup()
    except Exception as e:
        assert False, f"reconcile_on_startup() raised an exception: {e}"

    print("   PASS — reconciliation completed without errors")
    print("         (check logs above for expected WARNING on 25h-old trade)")


def test_execution_summary() -> None:
    print("\n[5] Execution summary structure...")
    _clean()

    from executor import paper_trader as pt
    original = pt.fetch_current_price
    pt.fetch_current_price = lambda a, m: None

    try:
        result = run_execution_engine()
    finally:
        pt.fetch_current_price = original

    required_keys = ["stale_expired", "trades_opened", "trades_closed", "paper_summary"]
    for key in required_keys:
        assert key in result, f"Missing key '{key}' in execution summary"

    ps = result["paper_summary"]
    assert "open_count" in ps and "total_pnl" in ps and "win_rate_pct" in ps, \
        f"paper_summary missing expected keys: {ps}"

    print(f"   Summary: {result}")
    print("   PASS — execution summary has correct structure")


# ── Runner ────────────────────────────────────────────────────────────────────

def main() -> None:
    print("\n=== CytrusBot Phase 6 Smoke Test ===\n")
    init_db()

    test_stale_signal_expiry()
    test_stale_signal_with_trade_not_expired()
    test_idempotency()
    test_reconcile_on_startup()
    test_execution_summary()
    _clean()

    print("\n=== ALL 5 TESTS PASSED ===")
    print("\nPhase 6 execution engine correctly:")
    print(f"  - Expires approved signals with no trade after {SIGNAL_MAX_AGE_HOURS}h")
    print("  - Preserves signals that already have an executed trade")
    print("  - Guarantees exactly one trade per signal (idempotency)")
    print("  - Runs startup reconciliation without crashing")
    print("  - Returns structured summary for Phase 7 Telegram reporting\n")


if __name__ == "__main__":
    main()
