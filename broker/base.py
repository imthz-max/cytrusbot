"""
Abstract broker interface. Self-contained — no dependency on your db.models,
so it can't collide with your Trade/Signal tables. Zerodha and Binance
broker classes implement this.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Optional


class OrderSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class Market(str, Enum):
    NSE = "NSE"
    CRYPTO = "CRYPTO"


@dataclass
class OrderRequest:
    symbol: str
    market: Market
    side: OrderSide
    quantity: float
    order_type: str = "MARKET"     # MARKET | LIMIT
    limit_price: Optional[float] = None
    signal_source: Optional[str] = None


@dataclass
class OrderResult:
    success: bool
    external_order_id: Optional[str] = None
    filled_price: Optional[float] = None
    filled_quantity: float = 0.0
    status: str = "PENDING"
    error: Optional[str] = None


@dataclass
class PositionSnapshot:
    symbol: str
    quantity: float
    avg_price: float
    market_price: Optional[float] = None
    unrealized_pnl: Optional[float] = None


class Broker(ABC):
    """Common interface all brokers must implement."""

    name: str = "base"

    @abstractmethod
    def place_order(self, order: OrderRequest) -> OrderResult:
        ...

    @abstractmethod
    def cancel_order(self, external_order_id: str) -> bool:
        ...

    @abstractmethod
    def get_positions(self) -> list[PositionSnapshot]:
        ...

    @abstractmethod
    def get_balance(self) -> float:
        ...

    @abstractmethod
    def get_ltp(self, symbol: str, market: Market) -> float:
        """Last traded price for a symbol."""
        ...
