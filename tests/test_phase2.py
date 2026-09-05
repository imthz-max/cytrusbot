"""
tests/test_phase2.py — CytrusBot
Smoke test for Phase 2: price fetching + indicators + signal generation.
Tests both live data fetch AND the full signal pipeline end-to-end.

Run: python -m tests.test_phase2
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from utils.logger import setup_logger
setup_logger()

from db.database import init_db, get_db
from db.models import Signal
from scrapers.price_fetcher import fetch_equity_ohlcv, fetch_crypto_ohlcv
from signals.indicator_engine import calculate_indicators
from signals.signal_generator import run_signal_generator


def main() -> None:
    print("\n=== CytrusBot Phase 2 Smoke Test ===\n")

    init_db()

    # ── 1. Price fetch ────────────────────────────────────────────────────────
    print("1. Fetching NSE price data (RELIANCE)...")
    df_eq = fetch_equity_ohlcv("RELIANCE")
    if df_eq.empty:
        print("   FAILED — yfinance returned no data")
    else:
        print(f"   {len(df_eq)} candles, latest close: ₹{df_eq['close'].iloc[-1]:.2f}")

    print("\n2. Fetching crypto price data (BTC/USDT)...")
    df_cr = fetch_crypto_ohlcv("BTC/USDT")
    if df_cr.empty:
        print("   FAILED — CoinGecko returned no data")
    else:
        print(f"   {len(df_cr)} candles, latest close: ${df_cr['close'].iloc[-1]:.2f}")

    # ── 2. Indicator calculation ──────────────────────────────────────────────
    print("\n3. Calculating indicators (RELIANCE)...")
    if not df_eq.empty:
        ind = calculate_indicators(df_eq, asset="RELIANCE")
        if ind:
            print(f"   RSI:   {ind['rsi']:.1f}")
            print(f"   MACD:  {ind['macd']:.4f}  |  Signal: {ind['macd_signal']:.4f}")
            print(f"   ADX:   {ind['adx']:.1f}")
            print(f"   ATR:   {ind['atr']:.4f}")
            print(f"   EMA20: {ind['ema20']:.2f}  |  EMA50: {ind.get('ema50', 'N/A')}")
            print(f"   Price: ₹{ind['price']:.2f}")
        else:
            print("   FAILED — indicator calculation returned None (check log)")
    else:
        print("   Skipped (no price data)")

    # ── 3. Full signal generation ─────────────────────────────────────────────
    print("\n4. Running full signal generator across all watchlist assets...")
    count = run_signal_generator()
    print(f"   {count} signal(s) generated\n")

    # ── 4. Show what's in DB ──────────────────────────────────────────────────
    print("5. Signals in DB:")
    with get_db() as db:
        signals = db.query(Signal).order_by(Signal.created_at.desc()).limit(10).all()
        if not signals:
            print("   No signals yet — all assets returned HOLD (normal if market")
            print("   conditions don't meet the 2-condition threshold right now)")
        for s in signals:
            print(
                f"   [{s.asset:<14}] {s.action.value:<4} | "
                f"price={s.entry_price:.4f} | "
                f"conf={s.confidence:.2f} | "
                f"SL={s.stop_loss} | TP={s.take_profit}"
            )

    print("\n=== Done ===\n")
    print("Note: 0 signals is normal — HOLD means no asset currently meets")
    print("the 2-condition threshold (RSI<35, MACD crossover, EMA50, ADX>20).")
    print("Signals appear when real setups form in live market data.\n")


if __name__ == "__main__":
    main()
