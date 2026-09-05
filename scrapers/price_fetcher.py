"""
scrapers/price_fetcher.py — CytrusBot
Fetches OHLCV candle data for the watchlist.

NSE equities  → yfinance (free, no key, .NS suffix)
Crypto pairs  → CoinGecko free API (no key, rate-limited to ~30 req/min)

Returns a pandas DataFrame with columns:
  open, high, low, close, volume  (all float, lowercase)
indexed by date (DatetimeIndex, UTC-normalised).

Both functions return an empty DataFrame on any failure — callers must
check `df.empty` before passing to the indicator engine.
"""

from __future__ import annotations

import time
from typing import Optional

import httpx
import pandas as pd
import yfinance as yf
from loguru import logger

import config
from db.models import MarketType

# ── NSE symbol map ────────────────────────────────────────────────────────────
NSE_SYMBOL_MAP: dict[str, str] = {
    "ETERNAL":  "ETERNAL.NS",
    "TATASILV": "TATSILV.NS",
    "RELIANCE": "RELIANCE.NS",
    "TCS":      "TCS.NS",
    "INFY":     "INFY.NS",
    "HDFCBANK": "HDFCBANK.NS",
    "SBIN":     "SBIN.NS",
    "ITC":      "ITC.NS",
}

# ── CoinGecko coin ID map ─────────────────────────────────────────────────────
COINGECKO_ID_MAP: dict[str, str] = {
    "BTC/USDT":      "bitcoin",
    "ETH/USDT":      "ethereum",
    "LTC/USDT":      "litecoin",
    "SOL/USDT":      "solana",
    "DOGE/USDT":     "dogecoin",
    "1000PEPE/USDT": "pepe",
}

COINGECKO_BASE = "https://api.coingecko.com/api/v3"

# Retry config for yfinance rate limiting
_YF_MAX_RETRIES = 5
_YF_RETRY_DELAY = 5   # base seconds between retries; will be exponential backoff applied
_YF_CALL_SLEEP  = 3    # seconds between successive equity fetches


def _empty() -> pd.DataFrame:
    return pd.DataFrame()


# ── NSE / equity ──────────────────────────────────────────────────────────────

def fetch_equity_ohlcv(ticker: str, period: str = "60d") -> pd.DataFrame:
    """Fetch daily OHLCV for an NSE equity via yfinance.
    Uses a browser User-Agent session to avoid Yahoo Finance rate limiting.
    Retries up to _YF_MAX_RETRIES times on failure.
    Returns empty DataFrame on failure.
    """
    import requests

    yf_symbol = NSE_SYMBOL_MAP.get(ticker)
    if not yf_symbol:
        logger.warning(f"[PRICE] No yfinance mapping for '{ticker}' — add it to NSE_SYMBOL_MAP")
        return _empty()

    # Pass a real browser User-Agent — Yahoo Finance rate-limits
    # bare Python/requests calls but passes browser-looking sessions through.
    session = requests.Session()
    session.headers.update({
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/125.0.0.0 Safari/537.36"
        )
    })

    for attempt in range(1, _YF_MAX_RETRIES + 1):
        try:
            tk = yf.Ticker(yf_symbol, session=session)
            df = tk.history(period=period, interval="1d", auto_adjust=True)

            if df is None or df.empty:
                logger.warning(f"[PRICE] yfinance returned empty data for {yf_symbol}")
                return _empty()

            # Ticker.history() returns lowercase columns already
            df.columns = [c.lower() for c in df.columns]
            cols = [c for c in ["open", "high", "low", "close", "volume"] if c in df.columns]
            df = df[cols].dropna()
            if "volume" not in df.columns:
                df["volume"] = 0.0

            logger.debug(f"[PRICE] {yf_symbol}: {len(df)} candles fetched")
            return df

        except Exception as e:
            err_str = str(e)
            if "429" in err_str or "RateLimit" in err_str or "Too Many" in err_str:
                if attempt < _YF_MAX_RETRIES:
                    # Exponential backoff: double the wait time each attempt
                    backoff = _YF_RETRY_DELAY * (2 ** (attempt - 1))
                    logger.warning(
                        f"[PRICE] yfinance rate limited for {yf_symbol} "
                        f"(attempt {attempt}/{_YF_MAX_RETRIES}) — "
                        f"retrying in {backoff}s"
                    )
                    time.sleep(backoff)
                    continue
                else:
                    logger.error(
                        f"[PRICE] yfinance rate limit persists for {yf_symbol} "
                        f"after {_YF_MAX_RETRIES} attempts — skipping this run"
                    )
            else:
                logger.error(f"[PRICE] yfinance fetch failed for {yf_symbol}: {e}")
            return _empty()

    return _empty()


# ── Crypto ────────────────────────────────────────────────────────────────────

def fetch_crypto_ohlcv(pair: str, days: int = 30) -> pd.DataFrame:
    """Fetch daily OHLCV for a crypto pair via CoinGecko free API.

    CoinGecko's /ohlc endpoint returns [timestamp, open, high, low, close]
    — no volume. Volume column is added as 0.0 so downstream code that
    expects 5 columns doesn't need special-casing.

    Args:
        pair: config.CRYPTO_WATCHLIST pair, e.g. "LTC/USDT"
        days: lookback in days. CoinGecko free tier caps at 90 for daily.

    Returns:
        DataFrame with columns [open, high, low, close, volume],
        DatetimeIndex. Empty on error.
    """
    coin_id = COINGECKO_ID_MAP.get(pair)
    if not coin_id:
        logger.warning(f"[PRICE] No CoinGecko mapping for '{pair}' — add it to COINGECKO_ID_MAP")
        return _empty()

    url = f"{COINGECKO_BASE}/coins/{coin_id}/ohlc"
    params = {"vs_currency": "usd", "days": str(days)}

    try:
        resp = httpx.get(url, params=params, timeout=15.0)
        resp.raise_for_status()
        raw = resp.json()

        if not raw:
            logger.warning(f"[PRICE] CoinGecko returned empty data for {coin_id}")
            return _empty()

        df = pd.DataFrame(raw, columns=["timestamp", "open", "high", "low", "close"])
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
        df = df.set_index("timestamp").sort_index()
        df["volume"] = 0.0   # CoinGecko OHLC endpoint doesn't include volume
        df = df[["open", "high", "low", "close", "volume"]].dropna()

        logger.debug(f"[PRICE] {pair} ({coin_id}): {len(df)} candles fetched")
        return df

    except httpx.HTTPStatusError as e:
        if e.response.status_code == 429:
            logger.warning(f"[PRICE] CoinGecko rate limit hit for {coin_id} — will retry next run")
        else:
            logger.error(f"[PRICE] CoinGecko HTTP error for {coin_id}: {e}")
        return _empty()
    except Exception as e:
        logger.error(f"[PRICE] CoinGecko fetch failed for {coin_id}: {e}")
        return _empty()


# ── Convenience: fetch all watchlist symbols ──────────────────────────────────

def fetch_current_price(asset: str, market_type: MarketType) -> Optional[float]:
    """Return the latest price for a single asset.
    Lighter than fetch_equity_ohlcv / fetch_crypto_ohlcv — used by the
    paper trader to check SL/TP conditions without pulling full OHLCV history.

    Equity  → last daily close via yfinance Ticker (may be T-1 after market close)
    Crypto  → real-time via CoinGecko /simple/price (lightweight, no volume data)

    Returns None on any failure so callers can skip rather than crash.
    """
    if market_type == MarketType.EQUITY:
        return _fetch_equity_spot(asset)
    else:
        return _fetch_crypto_spot(asset)


def _fetch_equity_spot(ticker: str) -> Optional[float]:
    import requests
    yf_symbol = NSE_SYMBOL_MAP.get(ticker)
    if not yf_symbol:
        logger.warning(f"[PRICE] No yfinance mapping for '{ticker}'")
        return None
    session = requests.Session()
    session.headers.update({
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/125.0.0.0 Safari/537.36"
        )
    })
    try:
        tk = yf.Ticker(yf_symbol, session=session)
        hist = tk.history(period="2d", interval="1d", auto_adjust=True)
        if hist is None or hist.empty:
            return None
        return float(hist["Close"].iloc[-1])
    except Exception as e:
        logger.error(f"[PRICE] Equity spot fetch failed for {yf_symbol}: {e}")
        return None


def _fetch_crypto_spot(pair: str) -> Optional[float]:
    coin_id = COINGECKO_ID_MAP.get(pair)
    if not coin_id:
        logger.warning(f"[PRICE] No CoinGecko mapping for '{pair}'")
        return None
    url = f"{COINGECKO_BASE}/simple/price"
    params = {"ids": coin_id, "vs_currencies": "usd"}
    try:
        resp = httpx.get(url, params=params, timeout=10.0)
        resp.raise_for_status()
        data = resp.json()
        return float(data[coin_id]["usd"])
    except Exception as e:
        logger.error(f"[PRICE] Crypto spot fetch failed for {coin_id}: {e}")
        return None
    """Fetch OHLCV for every symbol in EQUITY_WATCHLIST.
    Returns dict of {ticker: df}. Entries with empty df had fetch errors.
    Adds a small sleep between calls to avoid hammering Yahoo Finance.
    """
    result: dict[str, pd.DataFrame] = {}
    for ticker in config.EQUITY_WATCHLIST:
        result[ticker] = fetch_equity_ohlcv(ticker)
        time.sleep(_YF_CALL_SLEEP)   # 3s between calls to respect Yahoo's rate limit
    return result


def fetch_all_crypto() -> dict[str, pd.DataFrame]:
    """Fetch OHLCV for every pair in CRYPTO_WATCHLIST.
    Returns dict of {pair: df}. Adds a 1.5s sleep between CoinGecko calls
    to stay well within the free tier rate limit.
    """
    result: dict[str, pd.DataFrame] = {}
    for pair in config.CRYPTO_WATCHLIST:
        result[pair] = fetch_crypto_ohlcv(pair)
        time.sleep(1.5)   # CoinGecko free tier: ~30 req/min → 2s safe interval
    return result


if __name__ == "__main__":
    # Standalone smoke test — verifies both sources are reachable.
    print("\n=== Price Fetcher Smoke Test ===\n")

    print("NSE — RELIANCE:")
    df = fetch_equity_ohlcv("RELIANCE")
    if df.empty:
        print("  FAILED — check error above")
    else:
        print(f"  {len(df)} candles, latest close: {df['close'].iloc[-1]:.2f}")

    print("\nNSE — ETERNAL:")
    df = fetch_equity_ohlcv("ETERNAL")
    if df.empty:
        print("  FAILED — ETERNAL.NS may need to be changed to ZOMATO.NS if Eternal is still listed under old ticker")
    else:
        print(f"  {len(df)} candles, latest close: {df['close'].iloc[-1]:.2f}")

    print("\nCrypto — BTC/USDT:")
    df = fetch_crypto_ohlcv("BTC/USDT")
    if df.empty:
        print("  FAILED — check error above")
    else:
        print(f"  {len(df)} candles, latest close: {df['close'].iloc[-1]:.2f}")

    print("\nCrypto — LTC/USDT:")
    df = fetch_crypto_ohlcv("LTC/USDT")
    if df.empty:
        print("  FAILED — check error above")
    else:
        print(f"  {len(df)} candles, latest close: {df['close'].iloc[-1]:.2f}")

    print("\n=== Done ===\n")
