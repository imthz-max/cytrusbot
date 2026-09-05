"""
Phase 4 config — reads everything from environment variables.
Add these to your .env (see .env.example.phase4).
"""
import os
from enum import Enum


class BrokerMode(str, Enum):
    PAPER = "paper"
    LIVE = "live"


class BrokerConfig:
    # Global switch — start in PAPER, flip to LIVE only after validation.
    MODE: BrokerMode = BrokerMode(os.getenv("BROKER_MODE", "paper").lower())

    # --- Zerodha Kite (NSE equities) ---
    ZERODHA_API_KEY: str = os.getenv("ZERODHA_API_KEY", "")
    ZERODHA_API_SECRET: str = os.getenv("ZERODHA_API_SECRET", "")
    # Kite access tokens expire daily — regenerate with zerodha_auth.py each morning.
    ZERODHA_ACCESS_TOKEN: str = os.getenv("ZERODHA_ACCESS_TOKEN", "")

    # --- Binance (crypto) ---
    BINANCE_API_KEY: str = os.getenv("BINANCE_API_KEY", "")
    BINANCE_API_SECRET: str = os.getenv("BINANCE_API_SECRET", "")
    BINANCE_TESTNET: bool = os.getenv("BINANCE_TESTNET", "true").lower() == "true"

    # --- Paper trading ---
    PAPER_STARTING_CASH: float = float(os.getenv("PAPER_STARTING_CASH", "100000"))
    PAPER_SLIPPAGE_PCT: float = float(os.getenv("PAPER_SLIPPAGE_PCT", "0.05"))  # simulated slippage

    # --- Dry‑run flag for live‑trader testing ---
    DRY_RUN_LIVE: bool = os.getenv("DRY_RUN_LIVE", "false").lower() == "true"

    @classmethod
    def is_live(cls) -> bool:
        return cls.MODE == BrokerMode.LIVE

    @classmethod
    def is_dry_run(cls) -> bool:
        return cls.DRY_RUN_LIVE

    @classmethod
    def validate_for_live(cls) -> list[str]:
        """Returns a list of missing config keys required before LIVE mode is safe to use."""
        missing = []
        if not cls.ZERODHA_API_KEY:
            missing.append("ZERODHA_API_KEY")
        if not cls.ZERODHA_ACCESS_TOKEN:
            missing.append("ZERODHA_ACCESS_TOKEN")
        if not cls.BINANCE_API_KEY:
            missing.append("BINANCE_API_KEY")
        if not cls.BINANCE_API_SECRET:
            missing.append("BINANCE_API_SECRET")
        return missing
