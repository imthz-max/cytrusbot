"""
config.py — CytrusBot
Central config loader. All modules import from here — never import os.getenv directly.
"""

import os
from dotenv import load_dotenv
from pathlib import Path
from broker.config import BrokerConfig

# Load .env from project root
load_dotenv(Path(__file__).parent / ".env")


def _require(key: str) -> str:
    """Get an env var or raise a clear error at startup."""
    val = os.getenv(key)
    if not val:
        raise EnvironmentError(
            f"[CytrusBot] Missing required env var: {key}\n"
            f"→ Copy .env.example to .env and fill it in."
        )
    return val


def _get(key: str, default: str = "") -> str:
    return os.getenv(key, default)


# ─── Telegram ────────────────────────────────────────────────────────────────
TELEGRAM_BOT_TOKEN: str      = _require("TELEGRAM_BOT_TOKEN")
TELEGRAM_ADMIN_USER_ID: int  = int(_require("TELEGRAM_ADMIN_USER_ID"))

# ─── Gemini ──────────────────────────────────────────────────────────────────
GEMINI_API_KEY: str          = _require("GEMINI_API_KEY")
GEMINI_MODEL: str            = "gemini-2.0-flash"

# ─── Zerodha ─────────────────────────────────────────────────────────────────
KITE_API_KEY: str            = _get("KITE_API_KEY")
KITE_API_SECRET: str         = _get("KITE_API_SECRET")
KITE_ACCESS_TOKEN: str       = _get("KITE_ACCESS_TOKEN")   # Refreshed daily

# ─── Binance ─────────────────────────────────────────────────────────────────
BINANCE_API_KEY: str         = _get("BINANCE_API_KEY")
BINANCE_SECRET_KEY: str      = _get("BINANCE_SECRET_KEY")

# ─── CoinDCX ─────────────────────────────────────────────────────────────────
COINDCX_API_KEY: str         = _get("COINDCX_API_KEY")
COINDCX_SECRET_KEY: str      = _get("COINDCX_SECRET_KEY")

# ─── Database ────────────────────────────────────────────────────────────────
DATABASE_URL: str            = _get("DATABASE_URL", "sqlite:///db/cytrusbot.db")

# ─── Bot behaviour ───────────────────────────────────────────────────────────
PAPER_MODE: bool             = _get("PAPER_MODE", "True").lower() == "true"
MAX_OPEN_POSITIONS: int      = int(_get("MAX_OPEN_POSITIONS", "3"))
CAPITAL_INR: float           = float(_get("CAPITAL_INR", "50000"))
CAPITAL_USDT: float          = float(_get("CAPITAL_USDT", "100"))
MAX_RISK_PER_TRADE_PCT: float = float(_get("MAX_RISK_PER_TRADE_PCT", "10"))
DAILY_LOSS_LIMIT_PCT: float  = float(_get("DAILY_LOSS_LIMIT_PCT", "5"))
SENTIMENT_THRESHOLD: float   = float(_get("SENTIMENT_THRESHOLD", "0.40"))

# ─── Market hours (IST) ──────────────────────────────────────────────────────
NSE_OPEN_HOUR: int           = 9
NSE_OPEN_MIN: int            = 15
NSE_CLOSE_HOUR: int          = 15
NSE_CLOSE_MIN: int           = 25   # 5 min buffer before actual close

# ─── Paths ───────────────────────────────────────────────────────────────────
ROOT_DIR: Path               = Path(__file__).parent
LOG_DIR: Path                = ROOT_DIR / "logs"
DB_DIR: Path                 = ROOT_DIR / "db"
LOG_DIR.mkdir(exist_ok=True)
DB_DIR.mkdir(exist_ok=True)

# ─── Log level ────────────────────────────────────────────────────────────────
LOG_LEVEL: str               = _get("LOG_LEVEL", "INFO")

# ─── Crypto pairs to watch ────────────────────────────────────────────────────
CRYPTO_WATCHLIST: list[str]  = [
    "BTC/USDT", "ETH/USDT", "LTC/USDT",
    "SOL/USDT", "DOGE/USDT", "1000PEPE/USDT",
]

# ─── Indian stocks to watch ───────────────────────────────────────────────────
EQUITY_WATCHLIST: list[str]  = [
    "ETERNAL", "TATASILV", "RELIANCE", "TCS",
    "INFY", "HDFCBANK", "SBIN", "ITC",
]


def print_config_summary() -> None:
    """Print a safe summary of loaded config (no secrets)."""
    from rich.console import Console
    from rich.table import Table

    console = Console()
    table = Table(title="🍊 CytrusBot Config", show_header=True)
    table.add_column("Setting", style="cyan")
    table.add_column("Value", style="white")

    table.add_row("Paper mode",        str(PAPER_MODE))
    table.add_row("Capital (INR)",     f"₹{CAPITAL_INR:,.0f}")
    table.add_row("Capital (USDT)",    f"${CAPITAL_USDT:.0f}")
    table.add_row("Max positions",     str(MAX_OPEN_POSITIONS))
    table.add_row("Risk per trade",    f"{MAX_RISK_PER_TRADE_PCT}%")
    table.add_row("Daily loss limit",  f"{DAILY_LOSS_LIMIT_PCT}%")
    table.add_row("Sentiment thresh",  str(SENTIMENT_THRESHOLD))
    table.add_row("DB",                DATABASE_URL)
    table.add_row("Telegram ID",       str(TELEGRAM_ADMIN_USER_ID))
    table.add_row("Kite token set",    "✓" if KITE_ACCESS_TOKEN else "✗ (needs refresh)")
    table.add_row("Binance key set",   "✓" if BINANCE_API_KEY else "✗")

    console.print(table)


if __name__ == "__main__":
    print_config_summary()
