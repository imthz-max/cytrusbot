"""
tests/test_phase5.py — CytrusBot
Smoke test for Phase 5: Paper Trading Engine.

Tests position sizing, P&L calculation, SL/TP exit logic, and the
full open→close lifecycle — all using synthetic data, no live price fetch.

Run: python -m tests.test_phase5
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from utils.logger import setup_logger
setup_logger()

from db.database import init_db, get_db
from db.models import MarketType, Signal, SignalAction, Trade, TradeStatus
from executor.paper_trader import (
    run_paper_trader,
    get_paper_summary,
    _calculate_quantity,
    _calculate_pnl,
    _check_exit,
)
import config


# ── Helpers ───────────────────────────────────────────────────────────────────

def _clean() -> None:
    with get_db() as db:
        db.query(Trade).filter(Trade.asset.like("TEST_%")).delete(synchronize_session=False)
        db.query(Signal).filter(Signal.asset.like("TEST_%")).delete(synchronize_session=False)


def _make_approved_signal(
    asset: str = "TEST_BTC",
    market_type: MarketType = MarketType.CRYPTO,
    action: SignalAction = SignalAction.BUY,
    entry_price: float = 100.0,
    stop_loss: float = 90.0,
    take_profit: float = 130.0,
    confidence: float = 0.75,
) -> int:
    """Insert an approved signal. Returns its id."""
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


def _get_trade(asset: str) -> dict:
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


# ── Tests ─────────────────────────────────────────────────────────────────────

def test_position_sizing() -> None:
    print("\n[1] Position sizing formula...")
    import config

    # Equity: 10% of ₹50,000 = ₹5,000 risk
    # Risk distance = |1300 - 1274| = 26
    # Qty = 5000 / 26 ≈ 192.3
    qty = _calculate_quantity(MarketType.EQUITY, 1300.0, 1274.0)
    expected = (config.CAPITAL_INR * config.MAX_RISK_PER_TRADE_PCT / 100) / 26.0
    assert qty is not None, "Expected quantity, got None"
    assert abs(qty - expected) < 0.01, f"Expected ~{expected:.2f}, got {qty}"
    print(f"   RELIANCE example: entry=1300, SL=1274 → qty={qty:.2f} shares")

    # Crypto: 10% of $100 = $10 risk
    # Risk distance = |62845 - 61525| = 1320
    # Qty = 10 / 1320 ≈ 0.00757
    qty_c = _calculate_quantity(MarketType.CRYPTO, 62845.0, 61525.0)
    expected_c = (config.CAPITAL_USDT * config.MAX_RISK_PER_TRADE_PCT / 100) / 1320.0
    assert qty_c is not None
    assert abs(qty_c - expected_c) < 0.000001, f"Expected ~{expected_c:.6f}, got {qty_c}"
    print(f"   BTC example: entry=62845, SL=61525 → qty={qty_c:.6f} BTC")

    # Edge case: zero risk distance should return None
    assert _calculate_quantity(MarketType.CRYPTO, 100.0, 100.0) is None
    print("   PASS — position sizing correct, zero-distance returns None")


def test_pnl_calculation() -> None:
    print("\n[2] P&L calculation...")
    with get_db() as db:
        # Create a synthetic trade object (not persisted)
        trade = Trade(
            asset="TEST_CALC",
            market_type=MarketType.CRYPTO,
            action=SignalAction.BUY,
            entry_price=100.0,
            quantity=1.0,
            status=TradeStatus.OPEN,
            is_paper=True,
        )

        # BUY: exit above entry = profit
        pnl, pnl_pct = _calculate_pnl(trade, 130.0)
        assert pnl == 30.0, f"Expected 30.0, got {pnl}"
        assert pnl_pct > 0, "Expected positive pnl_pct"
        print(f"   BUY profit: entry=100 exit=130 → P&L={pnl:+.2f} ({pnl_pct:+.2f}%)")

        # BUY: exit below entry = loss
        pnl_loss, _ = _calculate_pnl(trade, 90.0)
        assert pnl_loss == -10.0, f"Expected -10.0, got {pnl_loss}"
        print(f"   BUY loss:   entry=100 exit=90  → P&L={pnl_loss:+.2f}")

        # SELL: exit below entry = profit (short)
        trade.action = SignalAction.SELL
        pnl_sell, _ = _calculate_pnl(trade, 70.0)
        assert pnl_sell == 30.0, f"Expected 30.0, got {pnl_sell}"
        print(f"   SELL profit: entry=100 exit=70 → P&L={pnl_sell:+.2f}")

    print("   PASS — P&L calculation correct for BUY and SELL")


def test_exit_conditions() -> None:
    print("\n[3] SL/TP exit detection...")
    with get_db() as db:
        trade = Trade(
            asset="TEST_EXIT",
            market_type=MarketType.CRYPTO,
            action=SignalAction.BUY,
            entry_price=100.0,
            stop_loss=90.0,
            take_profit=130.0,
            quantity=1.0,
            status=TradeStatus.OPEN,
            is_paper=True,
        )

        assert _check_exit(trade, 110.0) is None,      "Mid-range should not exit"
        assert _check_exit(trade, 89.0) == "stop_loss", "Below SL should trigger stop_loss"
        assert _check_exit(trade, 90.0) == "stop_loss", "At SL should trigger stop_loss"
        assert _check_exit(trade, 130.0) == "take_profit", "At TP should trigger take_profit"
        assert _check_exit(trade, 135.0) == "take_profit", "Above TP should trigger take_profit"

        # SELL trade: SL is above entry, TP is below
        trade.action = SignalAction.SELL
        trade.stop_loss = 110.0
        trade.take_profit = 70.0
        assert _check_exit(trade, 90.0) is None,        "Mid-range SELL should not exit"
        assert _check_exit(trade, 111.0) == "stop_loss", "Above SL on SELL = stop_loss"
        assert _check_exit(trade, 70.0) == "take_profit", "At TP on SELL = take_profit"

    print("   PASS — all SL/TP exit conditions correct for BUY and SELL")


def test_full_lifecycle() -> None:
    print("\n[4] Full open → close lifecycle (mocked price fetch)...")
    _clean()

    # Create approved signal
    _make_approved_signal(
        asset="TEST_LIFECYCLE",
        entry_price=100.0,
        stop_loss=90.0,
        take_profit=130.0,
    )

    # Monkeypatch price fetcher in the paper_trader module's namespace
    # (where it was imported) — not in price_fetcher's namespace
    from executor import paper_trader as pt
    original = pt.fetch_current_price
    pt.fetch_current_price = lambda asset, market_type: 100.0  # simulated fill price

    try:
        opened, closed = run_paper_trader()
        assert opened == 1, f"Expected 1 opened, got {opened}"
        assert closed == 0, f"Expected 0 closed (price=100, SL=90), got {closed}"

        t = _get_trade("TEST_LIFECYCLE")
        assert t["status"] == TradeStatus.OPEN, f"Expected OPEN, got {t['status']}"
        assert t["is_paper"] is True
        assert t["entry_price"] == 100.0
        print(f"   Trade opened: qty={t['quantity']:.6f}, entry={t['entry_price']}")

        # Simulate TP hit
        pt.fetch_current_price = lambda asset, market_type: 135.0
        opened2, closed2 = run_paper_trader()
        assert opened2 == 0, f"Expected 0 new opens, got {opened2}"
        assert closed2 == 1, f"Expected 1 closed (price=135 > TP=130), got {closed2}"

        t = _get_trade("TEST_LIFECYCLE")
        assert t["status"] == TradeStatus.CLOSED
        assert t["close_reason"] == "take_profit"
        assert t["pnl"] > 0, f"Expected profit on TP hit, got {t['pnl']}"
        print(f"   Trade closed via take_profit: P&L={t['pnl']:+.4f} ({t['pnl_pct']:+.2f}%)")

    finally:
        pt.fetch_current_price = original  # always restore

    print("   PASS — full lifecycle: open on approval, close on TP hit")


def test_summary() -> None:
    print("\n[5] Paper trading summary...")
    summary = get_paper_summary()
    assert isinstance(summary, dict)
    assert "open_count" in summary
    assert "total_pnl" in summary
    assert "win_rate_pct" in summary
    print(f"   Summary: {summary}")
    print("   PASS — summary returns correct structure")


# ── Runner ────────────────────────────────────────────────────────────────────

def main() -> None:
    print("\n=== CytrusBot Phase 5 Smoke Test ===\n")
    init_db()

    test_position_sizing()
    test_pnl_calculation()
    test_exit_conditions()
    test_full_lifecycle()
    test_summary()
    _clean()

    print("\n=== ALL 5 TESTS PASSED ===")
    print("\nPhase 5 paper trader correctly:")
    print("  - Sizes positions using risk-based formula (MAX_RISK_PER_TRADE_PCT)")
    print("  - Calculates P&L correctly for BUY and SELL trades")
    print("  - Detects SL/TP exits for both BUY and SELL directions")
    print("  - Opens paper trades from approved signals")
    print("  - Closes trades and records P&L when SL/TP is hit\n")


if __name__ == "__main__":
    main()
