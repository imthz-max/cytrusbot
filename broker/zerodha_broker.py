"""
Live NSE equity broker via Zerodha Kite Connect.
Requires: pip install kiteconnect
Access token expires every day at ~7:30 AM IST — regenerate with
`python -m broker.zerodha_auth` each morning before market open, or automate
it with a scheduled login (Kite does not support headless re-auth; the login
step needs a browser once per session/day).
"""
import logging

from kiteconnect import KiteConnect

from .base import Broker, OrderRequest, OrderResult, PositionSnapshot, OrderSide, Market
from .config import BrokerConfig

logger = logging.getLogger("cytrusbot.broker.zerodha")


class ZerodhaBroker(Broker):
    name = "zerodha"

    def __init__(self):
        if not BrokerConfig.ZERODHA_API_KEY or not BrokerConfig.ZERODHA_ACCESS_TOKEN:
            raise RuntimeError(
                "Zerodha credentials missing — set ZERODHA_API_KEY and "
                "ZERODHA_ACCESS_TOKEN (see broker/zerodha_auth.py)."
            )
        self.kite = KiteConnect(api_key=BrokerConfig.ZERODHA_API_KEY)
        self.kite.set_access_token(BrokerConfig.ZERODHA_ACCESS_TOKEN)

    def place_order(self, order: OrderRequest) -> OrderResult:
        try:
            transaction_type = (
                self.kite.TRANSACTION_TYPE_BUY if order.side == OrderSide.BUY
                else self.kite.TRANSACTION_TYPE_SELL
            )
            order_type = (
                self.kite.ORDER_TYPE_LIMIT if order.order_type == "LIMIT"
                else self.kite.ORDER_TYPE_MARKET
            )
            kite_order_id = self.kite.place_order(
                variety=self.kite.VARIETY_REGULAR,
                exchange=self.kite.EXCHANGE_NSE,
                tradingsymbol=order.symbol,
                transaction_type=transaction_type,
                quantity=int(order.quantity),
                order_type=order_type,
                price=order.limit_price if order.order_type == "LIMIT" else None,
                product=self.kite.PRODUCT_MIS,   # intraday; use PRODUCT_CNC for delivery
            )
            logger.info("[ZERODHA] placed order %s: %s %s x%s",
                        kite_order_id, order.side.value, order.symbol, order.quantity)
            return OrderResult(success=True, external_order_id=kite_order_id, status="OPEN")
        except Exception as e:
            logger.error("[ZERODHA] order failed: %s", e)
            return OrderResult(success=False, status="REJECTED", error=str(e))

    def cancel_order(self, external_order_id: str) -> bool:
        try:
            self.kite.cancel_order(variety=self.kite.VARIETY_REGULAR, order_id=external_order_id)
            return True
        except Exception as e:
            logger.error("[ZERODHA] cancel failed: %s", e)
            return False

    def get_positions(self) -> list[PositionSnapshot]:
        try:
            positions = self.kite.positions()["net"]
        except Exception as e:
            logger.error("[ZERODHA] get_positions failed: %s", e)
            return []
        out = []
        for p in positions:
            if p["quantity"] == 0:
                continue
            out.append(PositionSnapshot(
                symbol=p["tradingsymbol"],
                quantity=p["quantity"],
                avg_price=p["average_price"],
                market_price=p["last_price"],
                unrealized_pnl=p["unrealised"],
            ))
        return out

    def get_balance(self) -> float:
        try:
            margins = self.kite.margins()
            return float(margins["equity"]["available"]["live_balance"])
        except Exception as e:
            logger.error("[ZERODHA] get_balance failed: %s", e)
            return 0.0

    def get_ltp(self, symbol: str, market: Market) -> float:
        quote = self.kite.ltp(f"NSE:{symbol}")
        return float(quote[f"NSE:{symbol}"]["last_price"])
