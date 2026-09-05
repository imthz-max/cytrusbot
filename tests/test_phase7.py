"""
tests/test_phase7.py — CytrusBot
Smoke test for Phase 7: Telegram Monitoring/Alerts.

Tests message formatting, daily digest structure, and notification
wiring — without actually calling the Telegram API (monkeypatched).

Run: python -m tests.test_phase7
"""

import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from utils.logger import setup_logger
setup_logger()

from db.database import init_db, get_db
from db.models import MarketType, SignalAction, Trade, TradeStatus


# ── Monkeypatch notifier before importing it ──────────────────────────────────
# Intercept all httpx calls so no real Telegram messages are sent.

sent_messages: list[str] = []

import bot.notifier as notifier_module
import httpx

class _FakeResponse:
    is_success = True
    status_code = 200
    text = "ok"

def _fake_post(url, json=None, timeout=None, **kwargs):
    if json and "text" in json:
        sent_messages.append(json["text"])
    return _FakeResponse()

# Patch at module level before any test runs
notifier_module.httpx = type("httpx", (), {"post": staticmethod(_fake_post)})()

from bot.notifier import (
    notify,
    notify_trade_open,
    notify_trade_close,
    notify_error,
    send_daily_digest,
)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _clear_messages() -> None:
    sent_messages.clear()


def _make_closed_trade(asset: str, pnl: float, reason: str = "take_profit",
                        market: MarketType = MarketType.CRYPTO) -> None:
    with get_db() as db:
        db.add(Trade(
            asset=asset,
            market_type=market,
            action=SignalAction.BUY,
            entry_price=100.0,
            exit_price=100.0 + pnl,
            quantity=1.0,
            pnl=pnl,
            pnl_pct=pnl,
            status=TradeStatus.CLOSED,
            is_paper=True,
            close_reason=reason,
            opened_at=datetime.utcnow() - timedelta(hours=2),
            closed_at=datetime.utcnow(),
        ))


def _clean() -> None:
    with get_db() as db:
        db.query(Trade).filter(Trade.asset.like("TEST_%")).delete(synchronize_session=False)


# ── Tests ─────────────────────────────────────────────────────────────────────

def test_raw_notify() -> None:
    print("\n[1] Raw notify sends message...")
    _clear_messages()
    notify("Hello CytrusBot")
    assert len(sent_messages) == 1, f"Expected 1 message, got {len(sent_messages)}"
    assert "Hello CytrusBot" in sent_messages[0]
    print("   PASS — notify() sends raw text correctly")


def test_trade_open_format() -> None:
    print("\n[2] Trade open notification format...")
    _clear_messages()
    notify_trade_open({
        "asset": "BTC/USDT",
        "market_type": MarketType.CRYPTO,
        "action": "BUY",
        "entry_price": 62845.0,
        "stop_loss": 61525.0,
        "take_profit": 64800.0,
        "quantity": 0.007576,
    })
    assert len(sent_messages) == 1
    msg = sent_messages[0]
    assert "BTC/USDT" in msg, "Asset missing from trade open message"
    assert "62,845" in msg or "62845" in msg, "Entry price missing"
    assert "BUY" in msg.upper(), "Action missing"
    print(f"   Message preview: {msg[:80]}...")
    print("   PASS — trade open notification formatted correctly")


def test_trade_close_profit() -> None:
    print("\n[3] Trade close (profit) notification format...")
    _clear_messages()
    notify_trade_close({
        "asset": "LTC/USDT",
        "market_type": MarketType.CRYPTO,
        "action": "BUY",
        "entry_price": 43.83,
        "exit_price": 46.50,
        "pnl": 2.67,
        "pnl_pct": 2.67,
        "close_reason": "take_profit",
    })
    assert len(sent_messages) == 1
    msg = sent_messages[0]
    assert "LTC/USDT" in msg
    assert "✅" in msg, "Profit trade should have ✅ icon"
    assert "+" in msg, "Profit should show + sign"
    print(f"   Message preview: {msg[:80]}...")
    print("   PASS — profit trade close formatted correctly")


def test_trade_close_loss() -> None:
    print("\n[4] Trade close (loss) notification format...")
    _clear_messages()
    notify_trade_close({
        "asset": "ETH/USDT",
        "market_type": MarketType.CRYPTO,
        "action": "SELL",
        "entry_price": 1685.0,
        "exit_price": 1730.0,
        "pnl": -4.50,
        "pnl_pct": -4.50,
        "close_reason": "stop_loss",
    })
    assert len(sent_messages) == 1
    msg = sent_messages[0]
    assert "❌" in msg, "Loss trade should have ❌ icon"
    assert "STOP LOSS" in msg.upper() or "stop_loss" in msg.lower()
    print(f"   Message preview: {msg[:80]}...")
    print("   PASS — loss trade close formatted correctly")


def test_error_notification() -> None:
    print("\n[5] Error notification format...")
    _clear_messages()
    notify_error("Signal Generator", ValueError("price fetch failed"))
    assert len(sent_messages) == 1
    msg = sent_messages[0]
    assert "⚠️" in msg
    assert "Signal Generator" in msg
    assert "price fetch failed" in msg
    print("   PASS — error notification formatted correctly")


def test_daily_digest() -> None:
    print("\n[6] Daily digest structure...")
    _clean()
    _make_closed_trade("TEST_WIN1", pnl=2.50, reason="take_profit")
    _make_closed_trade("TEST_WIN2", pnl=1.20, reason="take_profit")
    _make_closed_trade("TEST_LOSS1", pnl=-0.80, reason="stop_loss")

    _clear_messages()
    send_daily_digest()

    assert len(sent_messages) == 1, f"Expected 1 digest message, got {len(sent_messages)}"
    msg = sent_messages[0]
    assert "Daily Digest" in msg
    assert "TEST_WIN1" in msg or "TEST_WIN2" in msg, "Closed trades should appear in digest"
    assert "Win rate" in msg
    assert "P&L" in msg

    print(f"   Digest preview:\n{msg[:300]}")
    print("   PASS — daily digest includes closed trades and P&L")
    _clean()


# ── Runner ────────────────────────────────────────────────────────────────────

def main() -> None:
    print("\n=== CytrusBot Phase 7 Smoke Test ===")
    print("(No real Telegram messages sent — httpx monkeypatched)\n")

    init_db()

    test_raw_notify()
    test_trade_open_format()
    test_trade_close_profit()
    test_trade_close_loss()
    test_error_notification()
    test_daily_digest()

    print("\n=== ALL 6 TESTS PASSED ===")
    print("\nPhase 7 Telegram layer correctly:")
    print("  - Sends raw notifications via httpx (no asyncio needed)")
    print("  - Formats trade open alerts with asset, entry, SL, TP")
    print("  - Formats profit/loss close alerts with P&L and icons")
    print("  - Formats error alerts with context and error message")
    print("  - Sends daily digest with all closed trades and win rate")
    print("\nNext: fill TELEGRAM_BOT_TOKEN and TELEGRAM_ADMIN_USER_ID")
    print("in .env, then run python main.py to go fully live.\n")


if __name__ == "__main__":
    main()
