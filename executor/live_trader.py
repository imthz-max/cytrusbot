"""
executor/live_trader.py — CytrusBot
Phase 4: Live Execution

Same pipeline position and same two responsibilities as paper_trader.py:
  1. open_new_trades() — find approved signals with no trade yet, place a
                          REAL order via Zerodha (equity) or Binance (crypto)
  2. check_exits()     — check open live trades against current prices,
                          place a REAL closing order when SL/TP is hit

Reuses paper_trader's position sizing, P&L, and exit-check logic as-is
(they're pure functions — the only thing that changes is where the fill
price comes from: a real broker instead of a simulated one).

Trade rows are created with is_paper=False. Requires a `broker_order_id`
column on your Trade model (see integration notes) so fills can be
reconciled against the broker later.

Called from execution_engine.py in place of run_paper_trader() when
BROKER_MODE=live.
"""

from __future__ import annotations

from datetime import datetime

from loguru import logger

import config
from db.database import get_db
from db.models import MarketType, Signal, SignalAction, Trade, TradeStatus
from scrapers.price_fetcher import fetch_current_price

from executor.paper_trader import _calculate_quantity, _calculate_pnl, _check_exit

from broker.base import OrderRequest, OrderSide, Market
from broker.zerodha_broker import ZerodhaBroker
try:
    from broker.binance_broker import BinanceBroker
except ModuleNotFoundError:
    BinanceBroker = None  # type: ignore[assignment]

_zerodha: ZerodhaBroker | None = None
_binance: BinanceBroker | None = None


def _broker_for(market_type: MarketType):
    """Lazily construct the broker client — avoids logging into Kite/Binance
    at import time if BROKER_MODE ends up being paper for this run."""
    global _zerodha, _binance
    # Use mock broker when dry‑run mode is enabled
    if config.BrokerConfig.is_dry_run():
        from broker.mock_broker import MockBroker
        # Return mock broker; market enum chosen based on type
        return MockBroker(), Market.NSE if market_type == MarketType.EQUITY else Market.CRYPTO
    if market_type == MarketType.EQUITY:
        if _zerodha is None:
            _zerodha = ZerodhaBroker()
        return _zerodha, Market.NSE
    else:
        if _binance is None:
            _binance = BinanceBroker()
        return _binance, Market.CRYPTO


# ── Core operations ───────────────────────────────────────────────────────────

def _open_new_trades(db) -> int:
    """Same signal-selection logic as paper_trader, but places a real order
    and uses the broker's actual fill price instead of the reference price.
    """
    existing_signal_ids = {
        t.signal_id for t in db.query(Trade.signal_id).all()
        if t.signal_id is not None
    }
    pending_signals = (
        db.query(Signal)
        .filter(
            Signal.approved == True,        # noqa: E712
            Signal.action != SignalAction.HOLD,
        )
        .all()
    )

    opened = 0
    for signal in pending_signals:
        if signal.id in existing_signal_ids:
            continue

        ref_price = fetch_current_price(signal.asset, signal.market_type)
        if ref_price is None:
            logger.warning(f"[LIVE] Cannot size trade for {signal.asset} — price unavailable")
            continue

        quantity = _calculate_quantity(signal.market_type, ref_price, signal.stop_loss)
        if quantity is None:
            continue

        # Equities trade in whole shares
        if signal.market_type == MarketType.EQUITY:
            quantity = float(int(quantity))
            if quantity < 1:
                logger.warning(f"[LIVE] Sized quantity <1 share for {signal.asset} — skipping")
                continue

        try:
            broker, market = _broker_for(signal.market_type)
        except Exception as e:
            logger.error(f"[LIVE] Broker init failed for {signal.asset}: {e}")
            continue

        side = OrderSide.BUY if signal.action == SignalAction.BUY else OrderSide.SELL
        order = OrderRequest(
            symbol=signal.asset,
            market=market,
            side=side,
            quantity=quantity,
            signal_source=f"signal:{signal.id}",
        )
        result = broker.place_order(order)

        if not result.success:
            logger.error(f"[LIVE] Order REJECTED for {signal.asset}: {result.error}")
            continue  # leave signal as-is; stale-signal expiry will retire it after 4h

        fill_price = result.filled_price or ref_price

        trade = Trade(
            signal_id=signal.id,
            asset=signal.asset,
            market_type=signal.market_type,
            action=signal.action,
            entry_price=round(fill_price, 4),
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit,
            quantity=quantity,
            status=TradeStatus.OPEN,
            is_paper=False,
            opened_at=datetime.utcnow(),
        )
        if hasattr(Trade, "broker_order_id"):
            trade.broker_order_id = result.external_order_id
        db.add(trade)
        opened += 1

        logger.info(
            f"[LIVE] Opened {signal.action.value} {signal.asset} | "
            f"broker={broker.name} order_id={result.external_order_id} | "
            f"fill={fill_price:.4f} | qty={quantity} | "
            f"SL={signal.stop_loss} | TP={signal.take_profit}"
        )

    return opened


def _check_exits(db) -> int:
    """Same SL/TP check as paper_trader, but the exit itself is a real
    closing order sent to the broker, and P&L is booked off the actual fill.
    """
    open_trades = (
        db.query(Trade)
        .filter(
            Trade.status == TradeStatus.OPEN,
            Trade.is_paper == False,        # noqa: E712
        )
        .all()
    )

    if not open_trades:
        logger.debug("[LIVE] No open live trades to check")
        return 0

    closed = 0
    for trade in open_trades:
        current_price = fetch_current_price(trade.asset, trade.market_type)
        if current_price is None:
            logger.warning(f"[LIVE] Price unavailable for {trade.asset} — skipping exit check")
            continue

        exit_reason = _check_exit(trade, current_price)
        if exit_reason is None:
            continue

        try:
            broker, market = _broker_for(trade.market_type)
        except Exception as e:
            logger.error(f"[LIVE] Broker init failed while closing {trade.asset}: {e}")
            continue

        close_side = OrderSide.SELL if trade.action == SignalAction.BUY else OrderSide.BUY
        order = OrderRequest(
            symbol=trade.asset,
            market=market,
            side=close_side,
            quantity=trade.quantity,
            signal_source=f"exit:{trade.id}",
        )
        result = broker.place_order(order)

        if not result.success:
            logger.error(f"[LIVE] Close order REJECTED for {trade.asset}: {result.error}")
            continue  # will retry next cycle — position stays open at the broker meanwhile

        fill_price = result.filled_price or current_price
        pnl, pnl_pct = _calculate_pnl(trade, fill_price)

        trade.exit_price   = round(fill_price, 4)
        trade.pnl          = pnl
        trade.pnl_pct       = pnl_pct
        trade.status        = TradeStatus.CLOSED
        trade.close_reason  = exit_reason
        trade.closed_at     = datetime.utcnow()
        closed += 1

        result_label = "PROFIT" if pnl >= 0 else "LOSS"
        logger.info(
            f"[LIVE] Closed {trade.asset} via {exit_reason.upper()} | "
            f"entry={trade.entry_price:.4f} exit={fill_price:.4f} | "
            f"P&L={pnl:+.4f} ({pnl_pct:+.2f}%) [{result_label}]"
        )

    return closed


# ── Public runner ─────────────────────────────────────────────────────────────

def run_live_trader() -> tuple[int, int]:
    """Drop-in replacement for run_paper_trader() — same signature,
    real orders instead of simulated fills.
    """
    opened = closed = 0
    with get_db() as db:
        opened = _open_new_trades(db)
        closed = _check_exits(db)

    logger.info(f"[LIVE] Run complete — {opened} opened, {closed} closed")
    return opened, closed
