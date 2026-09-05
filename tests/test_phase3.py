"""
tests/test_phase3.py — CytrusBot
Smoke test for Phase 3: Risk Management Layer.

Tests all 6 risk checks using synthetic signals inserted directly into
the DB — no live price fetch needed. Verifies each rejection reason
and approval path is hit correctly.

Run: python -m tests.test_phase3

IMPORTANT SESSION PATTERN:
Each sub-test opens its own get_db() context for setup/teardown and
closes it BEFORE calling public functions (pause_trading, resume_trading
etc.) which open their own sessions. SQLite only allows one writer at a
time — overlapping sessions cause "database is locked" errors.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from utils.logger import setup_logger
setup_logger()

from db.database import init_db, get_db
from db.models import BotState, MarketType, Signal, SignalAction, Trade, TradeStatus
from signals.risk_manager import (
    run_risk_manager,
    pause_trading,
    resume_trading,
    reset_daily_halt,
    is_trading_paused,
)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _clean() -> None:
    """Remove test data — uses its own session so it never conflicts."""
    with get_db() as db:
        db.query(Signal).filter(Signal.asset.like("TEST_%")).delete(synchronize_session=False)
        db.query(Trade).filter(Trade.asset.like("TEST_%")).delete(synchronize_session=False)
        db.query(BotState).filter(
            BotState.key.in_(["is_paused", "pause_reason"])
        ).delete(synchronize_session=False)


def _make_signal(
    asset: str = "TEST_BTC",
    market_type: MarketType = MarketType.CRYPTO,
    action: SignalAction = SignalAction.BUY,
    confidence: float = 0.75,
    entry_price: float = 100.0,
    stop_loss: float = 95.0,
    take_profit: float = 115.0,
) -> None:
    """Insert a synthetic signal — uses its own session."""
    with get_db() as db:
        db.add(Signal(
            asset=asset,
            market_type=market_type,
            action=action,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            confidence=confidence,
            approved=False,
            reject_reason=None,
        ))


def _get_signal(asset: str) -> dict:
    with get_db() as db:
        sig = db.query(Signal).filter(Signal.asset == asset).first()
        if not sig:
            return {}
        return {
            "approved": sig.approved,
            "reject_reason": sig.reject_reason,
            "confidence": sig.confidence,
        }


def _make_open_trade(asset: str, market_type: MarketType) -> None:
    with get_db() as db:
        db.add(Trade(
            asset=asset,
            market_type=market_type,
            action=SignalAction.BUY,
            entry_price=100.0,
            quantity=1.0,
            status=TradeStatus.OPEN,
            is_paper=True,
        ))


# ── Tests — each test is fully self-contained ─────────────────────────────────

def test_kill_switch() -> None:
    print("\n[1] Kill-switch test...")
    _clean()

    pause_trading("manual")          # opens + closes its own session
    assert is_trading_paused()

    _make_signal()                   # insert test signal in its own session
    approved, rejected = run_risk_manager()

    assert approved == 0, f"Expected 0 approved, got {approved}"
    assert rejected == 1, f"Expected 1 rejected, got {rejected}"

    sig = _get_signal("TEST_BTC")
    assert sig and "Kill-switch" in (sig.get("reject_reason") or ""), \
        f"Expected kill-switch reason, got: {sig.reject_reason}"

    resume_trading()                 # opens + closes its own session
    assert not is_trading_paused()
    print("   PASS — kill-switch correctly blocks all signals, clears on resume")


def test_low_confidence() -> None:
    print("\n[2] Low confidence rejection...")
    _clean()
    _make_signal(asset="TEST_LOW", confidence=0.25)

    approved, rejected = run_risk_manager()

    assert rejected == 1, f"Expected 1 rejected, got {rejected}"
    sig = _get_signal("TEST_LOW")
    assert sig and "Confidence too low" in (sig.get("reject_reason") or ""), \
        f"Expected confidence reason, got: {sig.reject_reason}"
    print("   PASS — low confidence signal correctly rejected")


def test_missing_sl() -> None:
    print("\n[3] Missing stop-loss rejection...")
    _clean()
    _make_signal(asset="TEST_NOSL", stop_loss=None)

    approved, rejected = run_risk_manager()

    assert rejected == 1, f"Expected 1 rejected, got {rejected}"
    sig = _get_signal("TEST_NOSL")
    assert sig and "stop-loss" in (sig.get("reject_reason") or "").lower(), \
        f"Expected SL reason, got: {sig.reject_reason}"
    print("   PASS — missing stop-loss correctly rejected")


def test_max_positions() -> None:
    print("\n[4] Max open positions test...")
    _clean()

    import config
    for i in range(config.MAX_OPEN_POSITIONS):
        _make_open_trade(f"TEST_FILL{i}", MarketType.CRYPTO)

    _make_signal(asset="TEST_OVER")
    approved, rejected = run_risk_manager()

    assert rejected == 1, f"Expected rejection at max positions, got approved={approved}"
    sig = _get_signal("TEST_OVER")
    assert sig and "Max open positions" in (sig.get("reject_reason") or ""), \
        f"Expected max positions reason, got: {sig.reject_reason}"
    print(f"   PASS — correctly rejected when {config.MAX_OPEN_POSITIONS} positions open")


def test_market_exposure_cap() -> None:
    print("\n[5] Per-market exposure cap test...")
    _clean()

    # Fill crypto cap (MAX_POSITIONS_PER_MARKET = 2)
    _make_open_trade("TEST_CRYPTO0", MarketType.CRYPTO)
    _make_open_trade("TEST_CRYPTO1", MarketType.CRYPTO)

    _make_signal(asset="TEST_CAPCHECK", market_type=MarketType.CRYPTO)
    approved, rejected = run_risk_manager()

    assert rejected == 1, f"Expected rejection at market cap, got approved={approved}"
    sig = _get_signal("TEST_CAPCHECK")
    assert sig and "exposure cap" in (sig.get("reject_reason") or "").lower(), \
        f"Expected exposure cap reason, got: {sig.reject_reason}"
    print("   PASS — crypto exposure cap correctly enforced")


def test_daily_halt_reset() -> None:
    print("\n[6] Daily halt auto-reset test...")
    _clean()

    pause_trading("daily_loss")
    # Manually set pause_reason to daily_loss so reset_daily_halt clears it
    with get_db() as db:
        row = db.query(BotState).filter(BotState.key == "pause_reason").first()
        if row:
            row.value = "daily_loss"

    assert is_trading_paused()
    reset_daily_halt()
    assert not is_trading_paused(), "Daily halt should be cleared after reset"
    print("   PASS — daily-loss halt correctly auto-clears at midnight reset")


def test_good_signal_approved() -> None:
    print("\n[7] Valid signal approval (happy path)...")
    _clean()
    _make_signal(
        asset="TEST_GOOD",
        confidence=0.75,
        entry_price=100.0,
        stop_loss=95.0,
        take_profit=115.0,
    )

    approved, rejected = run_risk_manager()

    assert approved == 1, f"Expected 1 approved, got {approved}"
    sig = _get_signal("TEST_GOOD")
    assert sig and sig.get("approved") is True, "Signal should be approved"
    assert sig.get("reject_reason") is None, f"No reject_reason on approved signal, got: {sig.get("reject_reason")}"
    print("   PASS — valid signal correctly approved")


# ── Runner ────────────────────────────────────────────────────────────────────

def main() -> None:
    print("\n=== CytrusBot Phase 3 Smoke Test ===\n")

    init_db()

    test_kill_switch()
    test_low_confidence()
    test_missing_sl()
    test_max_positions()
    test_market_exposure_cap()
    test_daily_halt_reset()
    test_good_signal_approved()

    _clean()

    print("\n=== ALL 7 CHECKS PASSED ===")
    print("\nPhase 3 risk layer correctly:")
    print("  - Blocks all signals when kill-switch is active")
    print("  - Rejects low-confidence signals (<0.40)")
    print("  - Rejects signals without stop-loss")
    print("  - Enforces max open positions limit")
    print("  - Enforces per-market exposure cap (max 2 per market)")
    print("  - Auto-clears daily-loss halts at midnight")
    print("  - Approves valid signals that pass all 6 checks\n")


if __name__ == "__main__":
    main()
