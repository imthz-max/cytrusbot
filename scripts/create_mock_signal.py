"""
Create a mock approved signal in the database.
This script can be used from the command line to seed a signal for the dry‑run
live‑trader. It uses the same defaults as the existing test utilities.

Example usage:
    DRY_RUN_LIVE=true ./cytrusenv/bin/python3 -m scripts.create_mock_signal \
        --asset TEST_MOCK --market crypto --action buy
"""

import argparse
import os
import sys

# Ensure the project root is on PYTHONPATH when running as a module
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if project_root not in sys.path:
    sys.path.append(project_root)

from db.database import init_db, get_db
from db.models import Signal, MarketType, SignalAction


def create_mock_signal(
    asset: str = "TEST_MOCK",
    market_type: MarketType = MarketType.CRYPTO,
    action: SignalAction = SignalAction.BUY,
    entry_price: float = 100.0,
    stop_loss: float = 95.0,
    take_profit: float = 130.0,
    confidence: float = 0.8,
) -> int:
    """Insert an approved signal and return its primary key.

    The signal is marked ``approved=True`` so the live‑trader will pick it up.
    """
    init_db()
    with get_db() as db:
        s = Signal(
            asset=asset,
            market_type=market_type,
            action=action,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            confidence=confidence,
            approved=True,
            reject_reason=None,
        )
        db.add(s)
        db.flush()
        signal_id = s.id
        print(f"Created approved signal id={signal_id} asset={asset}")
        return signal_id


def _parse_market(value: str) -> MarketType:
    try:
        return MarketType[value.upper()]
    except KeyError:
        raise argparse.ArgumentTypeError(f"Invalid market type: {value}")


def _parse_action(value: str) -> SignalAction:
    try:
        return SignalAction[value.upper()]
    except KeyError:
        raise argparse.ArgumentTypeError(f"Invalid action: {value}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a mock approved signal for dry‑run testing")
    parser.add_argument("--asset", default="TEST_MOCK", help="Asset symbol to use")
    parser.add_argument("--market", default="crypto", type=_parse_market, help="Market type (crypto|equity)")
    parser.add_argument("--action", default="buy", type=_parse_action, help="Signal action (buy|sell|hold)")
    parser.add_argument("--entry", type=float, default=100.0, help="Entry price")
    parser.add_argument("--sl", type=float, default=95.0, help="Stop loss price")
    parser.add_argument("--tp", type=float, default=130.0, help="Take profit price")
    parser.add_argument("--confidence", type=float, default=0.8, help="Confidence (0‑1)")

    args = parser.parse_args()
    create_mock_signal(
        asset=args.asset,
        market_type=args.market,
        action=args.action,
        entry_price=args.entry,
        stop_loss=args.sl,
        take_profit=args.tp,
        confidence=args.confidence,
    )


if __name__ == "__main__":
    main()
