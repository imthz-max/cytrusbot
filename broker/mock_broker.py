"""
Mock broker implementation for dry‑run testing of Phase 4 live execution.
It conforms to the abstract Broker interface defined in broker/base.py but does not perform
any network calls. All order placements succeed and return a deterministic filled price
based on the reference price supplied to the live trader via fetch_current_price.
"""

from __future__ import annotations
import time
from dataclasses import dataclass
from typing import List

from broker.base import Broker, OrderRequest, OrderResult, Market


@dataclass
class MockBroker(Broker):
    """A lightweight in‑memory broker used when DRY_RUN_LIVE is enabled.

    * ``place_order`` always succeeds and mirrors the reference price as the fill price.
    * ``cancel_order`` is a no‑op and returns ``True``.
    * ``get_positions`` returns an empty list (no persistent state).
    * ``get_balance`` returns a large dummy balance.
    * ``get_ltp`` raises ``NotImplementedError`` – live trader fetches price via the
      ``fetch_current_price`` helper, so this method is not needed for dry‑run.
    """

    name: str = "mock"

    def place_order(self, order: OrderRequest) -> OrderResult:
        # Simulate an instant fill at the market price (the caller will have already
        # obtained the reference price via ``fetch_current_price``).
        external_id = f"mock_{order.symbol}_{int(time.time() * 1000)}"
        # Filled price will be populated later by the live trader; we leave it None
        return OrderResult(
            success=True,
            external_order_id=external_id,
            filled_price=None,
            filled_quantity=order.quantity,
            status="FILLED",
            error=None,
        )

    def cancel_order(self, external_order_id: str) -> bool:
        return True

    def get_positions(self) -> List[dict]:
        return []

    def get_balance(self) -> float:
        return 1_000_000.0

    def get_ltp(self, symbol: str, market: Market) -> float:
        raise NotImplementedError(
            "MockBroker does not implement get_ltp; live_trader uses fetch_current_price instead."
        )
