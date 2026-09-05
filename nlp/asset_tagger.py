"""
nlp/asset_tagger.py — CytrusBot
Matches scraped headline/summary text against the equity and crypto
watchlists so NewsLog rows can be tagged with an asset_tag + market_type.

This is a v1 keyword-matching heuristic, NOT NLP entity extraction.
It's intentionally simple so it's easy to extend — if you notice a real
headline that should have matched but didn't, add the missing alias below
rather than rewriting the approach.

IMPORTANT: matching uses regex WORD BOUNDARIES (\\b), not plain substring
checks. Short aliases like "itc", "sol", "eth" are real words/substrings
embedded inside unrelated words — "itc" is inside "B-ITC-oin", "sol" is
inside "ab-SOL-ute"/"con-SOL-idate", "eth" is inside "weath-ER" type words.
Plain `alias in text` matching WILL silently mistag headlines; this was
caught during testing before it shipped.
"""

import re
from typing import Optional

import config
from db.models import MarketType

# Map each watchlist ticker to the words actually likely to appear in
# headlines (companies are rarely referred to by their NSE ticker symbol
# in prose). Extend these as you see real misses in your data.
EQUITY_ALIASES: dict[str, list[str]] = {
    "ETERNAL":  ["eternal", "zomato"],          # Eternal = rebranded Zomato
    "TATASILV": ["tata silver", "tatasilv"],
    "RELIANCE": ["reliance", "ril"],
    "TCS":      ["tcs", "tata consultancy"],
    "INFY":     ["infosys", "infy"],
    "HDFCBANK": ["hdfc bank", "hdfcbank"],
    "SBIN":     ["sbi", "state bank of india"],
    "ITC":      ["itc"],
}

CRYPTO_ALIASES: dict[str, list[str]] = {
    "BTC/USDT":      ["bitcoin", "btc"],
    "ETH/USDT":      ["ethereum", "eth"],
    "LTC/USDT":      ["litecoin", "ltc"],
    "SOL/USDT":      ["solana", "sol"],
    "DOGE/USDT":     ["dogecoin", "doge"],
    "1000PEPE/USDT": ["pepe"],
}


def _matches(alias: str, lowered_text: str) -> bool:
    """Word-boundary match — NOT substring match. `\\b` ensures "itc"
    matches the standalone word "itc" but not the middle of "bitcoin"."""
    pattern = r"\b" + re.escape(alias) + r"\b"
    return re.search(pattern, lowered_text) is not None


def tag_asset(text: str) -> tuple[Optional[str], Optional[MarketType]]:
    """Return (asset_tag, market_type) for the first watchlist match found
    in `text` — equities checked first, then crypto. Returns (None, None)
    if nothing matches; the NLP pipeline still scores sentiment on those
    rows, it just won't tie them to a tradeable asset.
    """
    if not text:
        return None, None

    lowered = text.lower()

    for ticker in config.EQUITY_WATCHLIST:
        for alias in EQUITY_ALIASES.get(ticker, [ticker.lower()]):
            if _matches(alias, lowered):
                return ticker, MarketType.EQUITY

    for pair in config.CRYPTO_WATCHLIST:
        for alias in CRYPTO_ALIASES.get(pair, [pair.lower()]):
            if _matches(alias, lowered):
                return pair, MarketType.CRYPTO

    return None, None
