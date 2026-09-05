"""
signals/signal_generator.py — CytrusBot
Combines technical indicators + news sentiment → Signal DB rows.

Signal logic (v1 rule-based, not ML):
  BUY  → at least 2 of: RSI<35, MACD bullish crossover, price>EMA50, ADX>20
  SELL → at least 2 of: RSI>65, MACD bearish crossover, price<EMA50, ADX>20
  HOLD → neither threshold met

Confidence = (conditions_met / total_conditions) clamped 0-1
           + small sentiment boost if news confirms TA direction

SL/TP sizing uses ATR (2×ATR for SL, 3×ATR for TP → 1.5:1 minimum R:R).

Signals are written with approved=False — Phase 3 (risk layer) decides
whether to promote them to actual trades.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from loguru import logger
from sqlalchemy import desc

import config
from db.database import get_db
from db.models import MarketType, NewsLog, Signal, SignalAction
from scrapers.price_fetcher import fetch_equity_ohlcv, fetch_crypto_ohlcv
from signals.indicator_engine import calculate_indicators

# Don't emit a new signal for an asset if one was already generated
# within this many hours (avoids signal spam on the same price structure).
SIGNAL_COOLDOWN_HOURS = 4


def _recent_signal_exists(asset: str, db) -> bool:
    """True if a signal for this asset was generated within SIGNAL_COOLDOWN_HOURS."""
    from datetime import timedelta
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=SIGNAL_COOLDOWN_HOURS)
    existing = (
        db.query(Signal.id)
        .filter(Signal.asset == asset, Signal.created_at >= cutoff)
        .first()
    )
    return existing is not None


def _get_sentiment(asset: str, db) -> tuple[float, Optional[int]]:
    """Return (avg_sentiment, latest_news_id) for the asset from the last 24h.
    Falls back to (0.0, None) if no news found."""
    from datetime import timedelta
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=24)
    rows = (
        db.query(NewsLog)
        .filter(
            NewsLog.asset_tag == asset,
            NewsLog.processed == True,  # noqa: E712
            NewsLog.created_at >= cutoff,
        )
        .order_by(desc(NewsLog.created_at))
        .limit(10)
        .all()
    )
    if not rows:
        return 0.0, None
    scores = [r.sentiment_score for r in rows if r.sentiment_score is not None]
    avg = sum(scores) / len(scores) if scores else 0.0
    return avg, rows[0].id


def _determine_signal(ind: dict) -> tuple[SignalAction, float]:
    """Apply rule-based logic to indicator dict → (action, confidence 0-1).

    Returns (HOLD, 0.0) if indicators are incomplete or no clear signal.
    """
    rsi         = ind.get("rsi")
    macd        = ind.get("macd")
    macd_sig    = ind.get("macd_signal")
    prev_macd   = ind.get("prev_macd")
    prev_msig   = ind.get("prev_macd_signal")
    adx         = ind.get("adx")
    price       = ind.get("price")
    ema50       = ind.get("ema50")

    # Need at least RSI and MACD to make a call
    if any(v is None for v in [rsi, macd, macd_sig, prev_macd, prev_msig]):
        return SignalAction.HOLD, 0.0

    # MACD crossover detection
    macd_crossed_bullish = (prev_macd <= prev_msig) and (macd > macd_sig)
    macd_crossed_bearish = (prev_macd >= prev_msig) and (macd < macd_sig)

    trend_strong = (adx is not None and adx > 20)
    above_ema50  = (price is not None and ema50 is not None and price > ema50)
    below_ema50  = (price is not None and ema50 is not None and price < ema50)

    buy_conditions  = [rsi < 35, macd_crossed_bullish, above_ema50, trend_strong]
    sell_conditions = [rsi > 65, macd_crossed_bearish, below_ema50, trend_strong]

    buy_count  = sum(buy_conditions)
    sell_count = sum(sell_conditions)
    total      = len(buy_conditions)

    if buy_count >= 2 and buy_count > sell_count:
        confidence = buy_count / total
        return SignalAction.BUY, confidence

    if sell_count >= 2 and sell_count > buy_count:
        confidence = sell_count / total
        return SignalAction.SELL, confidence

    return SignalAction.HOLD, 0.0


def _apply_sentiment_boost(
    action: SignalAction,
    confidence: float,
    sentiment: float,
) -> float:
    """Nudge confidence slightly if news confirms TA direction.
    Never let news flip a HOLD → BUY/SELL; only boost existing signals.
    Max boost: 0.10 (keeps TA dominant).
    """
    if action == SignalAction.HOLD:
        return confidence
    if action == SignalAction.BUY and sentiment > 0.1:
        return min(1.0, confidence + 0.10)
    if action == SignalAction.SELL and sentiment < -0.1:
        return min(1.0, confidence + 0.10)
    return confidence


def _calc_sl_tp(
    action: SignalAction,
    price: float,
    atr: Optional[float],
) -> tuple[Optional[float], Optional[float]]:
    """Stop-loss = 2×ATR, take-profit = 3×ATR (1.5:1 R:R minimum).
    Returns (None, None) if ATR is unavailable."""
    if atr is None or atr <= 0:
        return None, None
    if action == SignalAction.BUY:
        sl = round(price - 2 * atr, 4)
        tp = round(price + 3 * atr, 4)
    elif action == SignalAction.SELL:
        sl = round(price + 2 * atr, 4)
        tp = round(price - 3 * atr, 4)
    else:
        return None, None
    return sl, tp


def _process_asset(
    asset: str,
    market_type: MarketType,
    db,
) -> bool:
    """Fetch price → calculate indicators → generate signal → write to DB.
    Returns True if a non-HOLD signal was written."""

    if _recent_signal_exists(asset, db):
        logger.debug(f"[SIGNAL:{asset}] Cooldown active — skipping")
        return False

    # Fetch OHLCV
    if market_type == MarketType.EQUITY:
        df = fetch_equity_ohlcv(asset)
    else:
        df = fetch_crypto_ohlcv(asset)

    if df.empty:
        logger.warning(f"[SIGNAL:{asset}] No price data — skipping")
        return False

    # Calculate indicators
    ind = calculate_indicators(df, asset=asset)
    if ind is None:
        return False

    # Determine action
    action, confidence = _determine_signal(ind)
    if action == SignalAction.HOLD:
        logger.debug(f"[SIGNAL:{asset}] HOLD — no signal emitted")
        return False

    # Sentiment
    sentiment, news_id = _get_sentiment(asset, db)
    confidence = _apply_sentiment_boost(action, confidence, sentiment)

    # SL / TP
    sl, tp = _calc_sl_tp(action, ind["price"], ind.get("atr"))

    signal = Signal(
        asset=asset,
        market_type=market_type,
        action=action,
        entry_price=round(ind["price"], 4),
        stop_loss=sl,
        take_profit=tp,
        confidence=round(confidence, 3),
        sentiment_score=round(sentiment, 3),
        source_news_id=news_id,
        approved=False,   # Phase 3 risk layer decides this
    )
    db.add(signal)

    logger.info(
        f"[SIGNAL:{asset}] {action.value} | "
        f"price={ind['price']:.4f} | "
        f"confidence={confidence:.2f} | "
        f"SL={sl} | TP={tp} | "
        f"sentiment={sentiment:+.2f}"
    )
    return True


def run_signal_generator() -> int:
    """Generate signals for all watchlist assets.
    Returns count of non-HOLD signals written to DB."""
    generated = 0

    with get_db() as db:
        for ticker in config.EQUITY_WATCHLIST:
            try:
                if _process_asset(ticker, MarketType.EQUITY, db):
                    generated += 1
            except Exception as e:
                logger.error(f"[SIGNAL:{ticker}] Unexpected error: {e}")

        for pair in config.CRYPTO_WATCHLIST:
            try:
                if _process_asset(pair, MarketType.CRYPTO, db):
                    generated += 1
            except Exception as e:
                logger.error(f"[SIGNAL:{pair}] Unexpected error: {e}")

    logger.info(f"[SIGNAL] Run complete — {generated} signals generated")
    return generated
