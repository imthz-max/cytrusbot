"""
signals/indicator_engine.py — CytrusBot
Calculates technical indicators on an OHLCV DataFrame using pandas-ta.

Returns a flat dict of indicator values for the most recent candle —
the signal generator only needs the latest values, not the full series.

Indicators calculated:
  RSI(14)       — momentum oscillator, 0-100
  MACD(12,26,9) — trend + momentum (line, signal, histogram)
  ATR(14)       — volatility, used for SL/TP sizing
  ADX(14)       — trend strength (directionless)
  EMA(20)       — short-term trend
  EMA(50)       — medium-term trend (requires ≥50 candles)
"""

from __future__ import annotations

from typing import Optional

import pandas as pd
import pandas_ta as ta
from loguru import logger

# Minimum candles needed before indicators are meaningful.
# 50 for EMA50, plus buffer for MACD's 26-period slow MA.
MIN_CANDLES = 60


def calculate_indicators(df: pd.DataFrame, asset: str = "") -> Optional[dict]:
    """Run all indicators on df and return a dict of the latest values.

    Args:
        df: OHLCV DataFrame from price_fetcher, columns [open,high,low,close,volume]
        asset: symbol name for logging only

    Returns:
        dict with keys: rsi, macd, macd_signal, macd_hist, atr,
                        adx, ema20, ema50, price, prev_macd, prev_macd_signal
        None if df is empty, too short, or indicator calculation fails.
    """
    if df is None or df.empty:
        logger.warning(f"[INDICATORS:{asset}] Empty DataFrame — skipping")
        return None

    if len(df) < MIN_CANDLES:
        logger.warning(
            f"[INDICATORS:{asset}] Only {len(df)} candles "
            f"(need ≥{MIN_CANDLES}) — skipping"
        )
        return None

    try:
        # Work on a copy so we don't mutate the caller's df
        df = df.copy()

        # RSI
        df.ta.rsi(length=14, append=True)

        # MACD
        df.ta.macd(fast=12, slow=26, signal=9, append=True)

        # ATR
        df.ta.atr(length=14, append=True)

        # ADX
        df.ta.adx(length=14, append=True)

        # EMAs
        df.ta.ema(length=20, append=True)
        df.ta.ema(length=50, append=True)

        # pandas-ta column names vary slightly by version — find them
        # by prefix rather than hardcoding, so a version bump doesn't break this.
        rsi_col      = _find_col(df, "RSI_")
        macd_col     = _find_col(df, "MACD_")
        macd_sig_col = _find_col(df, "MACDs_")
        macd_h_col   = _find_col(df, "MACDh_")
        atr_col      = _find_col(df, "ATRr_") or _find_col(df, "ATR_")
        adx_col      = _find_col(df, "ADX_")
        ema20_col    = _find_col(df, "EMA_20")
        ema50_col    = _find_col(df, "EMA_50")

        missing = [
            name for name, col in [
                ("RSI", rsi_col), ("MACD", macd_col),
                ("MACDs", macd_sig_col), ("ATR", atr_col),
                ("ADX", adx_col), ("EMA20", ema20_col),
            ] if col is None
        ]
        if missing:
            logger.error(f"[INDICATORS:{asset}] Missing columns: {missing}. "
                         f"Available: {list(df.columns)}")
            return None

        last  = df.iloc[-1]
        prev  = df.iloc[-2]

        result = {
            "price":        float(last["close"]),
            "rsi":          _safe_float(last, rsi_col),
            "macd":         _safe_float(last, macd_col),
            "macd_signal":  _safe_float(last, macd_sig_col),
            "macd_hist":    _safe_float(last, macd_h_col),
            "atr":          _safe_float(last, atr_col),
            "adx":          _safe_float(last, adx_col),
            "ema20":        _safe_float(last, ema20_col),
            "ema50":        _safe_float(last, ema50_col) if ema50_col else None,
            # Previous candle's MACD values — needed to detect crossovers
            "prev_macd":         _safe_float(prev, macd_col),
            "prev_macd_signal":  _safe_float(prev, macd_sig_col),
        }

        logger.debug(
            f"[INDICATORS:{asset}] "
            f"price={result['price']:.4f} "
            f"RSI={result['rsi']:.1f} "
            f"ADX={result['adx']:.1f} "
            f"ATR={result['atr']:.4f}"
        )
        return result

    except Exception as e:
        logger.error(f"[INDICATORS:{asset}] Calculation failed: {e}")
        return None


def _find_col(df: pd.DataFrame, prefix: str) -> Optional[str]:
    """Return the first column name starting with `prefix`, or None."""
    matches = [c for c in df.columns if str(c).startswith(prefix)]
    return matches[0] if matches else None


def _safe_float(row: pd.Series, col: Optional[str]) -> Optional[float]:
    """Return float value of row[col], or None if col is None or value is NaN."""
    if col is None or col not in row.index:
        return None
    val = row[col]
    try:
        f = float(val)
        return None if pd.isna(f) else f
    except (TypeError, ValueError):
        return None
