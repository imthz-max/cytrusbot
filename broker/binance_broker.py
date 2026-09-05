"""
Live crypto broker via Binance.
Requires: pip install python-binance
Defaults to Binance TESTNET (BINANCE_TESTNET=true) — flip to false only
after paper + testnet validation passes.
"""
import logging

from binance.client import Client
from binance.exceptions import BinanceAPIException

from .base import Broker, OrderRequest, OrderResult, PositionSnapshot, OrderSide, Market
from .config import BrokerConfig

logger = logging.getLogger("cytrusbot.broker.binance")


class BinanceBroker(Broker):
    name = "binance"

    def __init__(self):
        if not BrokerConfig.BINANCE_API_KEY or not BrokerConfig.BINANCE_API_SECRET:
            raise RuntimeError("Set BINANCE_API_KEY and BINANCE_API_SECRET.")
        self.client = Client(
            BrokerConfig.BINANCE_API_KEY,
            BrokerConfig.BINANCE_API_SECRET,
            testnet=BrokerConfig.BINANCE_TESTNET,
        )

    def place_order(self, order: OrderRequest) -> OrderResult:
        try:
            side = Client.SIDE_BUY if order.side == OrderSide.BUY else Client.SIDE_SELL
            if order.order_type == "LIMIT":
                resp = self.client.create_order(
                    symbol=order.symbol.upper(),
                    side=side,
                    type=Client.ORDER_TYPE_LIMIT,
                    timeInForce=Client.TIME_IN_FORCE_GTC,
                    quantity=order.quantity,
                    price=str(order.limit_price),
                )
            else:
                resp = self.client.create_order(
                    symbol=order.symbol.upper(),
                    side=side,
                    type=Client.ORDER_TYPE_MARKET,
                    quantity=order.quantity,
                )
            fills = resp.get("fills", [])
            avg_price = (
                sum(float(f["price"]) * float(f["qty"]) for f in fills) / order.quantity
                if fills else None
            )
            logger.info("[BINANCE] order %s: %s %s x%s",
                        resp.get("orderId"), order.side.value, order.symbol, order.quantity)
            return OrderResult(
                success=True,
                external_order_id=str(resp.get("orderId")),
                filled_price=avg_price,
                filled_quantity=float(resp.get("executedQty", 0)),
                status=resp.get("status", "OPEN"),
            )
        except BinanceAPIException as e:
            logger.error("[BINANCE] order failed: %s", e)
            return OrderResult(success=False, status="REJECTED", error=str(e))

    def cancel_order(self, external_order_id: str) -> bool:
        try:
            # Binance cancel requires symbol too — caller should track symbol alongside id
            # in your Order table (see models.Order) and pass it via a wrapper if needed.
            raise NotImplementedError(
                "Use cancel_order_for_symbol(symbol, order_id) — Binance requires the symbol."
            )
        except Exception as e:
            logger.error("[BINANCE] cancel failed: %s", e)
            return False

    def cancel_order_for_symbol(self, symbol: str, external_order_id: str) -> bool:
        try:
            self.client.cancel_order(symbol=symbol.upper(), orderId=int(external_order_id))
            return True
        except BinanceAPIException as e:
            logger.error("[BINANCE] cancel failed: %s", e)
            return False

    def get_positions(self) -> list[PositionSnapshot]:
        try:
            account = self.client.get_account()
        except BinanceAPIException as e:
            logger.error("[BINANCE] get_positions failed: %s", e)
            return []
        out = []
        for bal in account["balances"]:
            free, locked = float(bal["free"]), float(bal["locked"])
            total = free + locked
            if total <= 0 or bal["asset"] in ("USDT", "BUSD", "USD"):
                continue
            out.append(PositionSnapshot(symbol=bal["asset"], quantity=total, avg_price=0.0))
        return out

    def get_balance(self) -> float:
        try:
            balance = self.client.get_asset_balance(asset="USDT")
            return float(balance["free"]) if balance else 0.0
        except BinanceAPIException as e:
            logger.error("[BINANCE] get_balance failed: %s", e)
            return 0.0

    def get_ltp(self, symbol: str, market: Market) -> float:
        ticker = self.client.get_symbol_ticker(symbol=symbol.upper())
        return float(ticker["price"])
