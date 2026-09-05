"""
tests/test_pipeline_logic.py — CytrusBot
Offline regression test for the scraper -> dedup -> NLP pipeline using
synthetic headlines (no live network call). Complements test_phase1.py,
which hits the real ET RSS feed — this one tests pure logic correctness
and runs the same every time regardless of what's currently in the news.

Run: python -m tests.test_pipeline_logic

This test caught two real bugs during development, which is exactly
why it's kept around rather than thrown away after first use:
  1. DATABASE_URL in .env.example had an extra "cytrusbot/" path
     segment, pointing at a directory that doesn't exist.
  2. Asset tagging used substring matching, so the ITC alias "itc"
     matched inside the word "Bitcoin" (b-ITC-oin), mistagging crypto
     headlines as ITC equity news. Fixed with word-boundary regex.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from utils.logger import setup_logger

setup_logger()

from db.database import init_db, get_db
from db.models import NewsLog, MarketType
from nlp.pipeline import run_nlp_pipeline
from scrapers.base_scraper import ScrapedItem
from scrapers.rss_scraper import ETMarketsRSSScraper

FAKE_ITEMS = [
    ScrapedItem(
        headline="Reliance Industries shares surge 4% on strong Q4 earnings beat",
        url="https://example.com/test/1",
        raw_text="RIL posted record profit driven by retail and Jio segments.",
    ),
    ScrapedItem(
        headline="Bitcoin crashes below key support as selloff deepens",
        url="https://example.com/test/2",
        raw_text="BTC fell sharply amid broader risk-off sentiment in crypto markets.",
    ),
    ScrapedItem(
        headline="HDFC Bank shares slide after weak loan growth guidance",
        url="https://example.com/test/3",
        raw_text="Analysts flagged concerns over margin compression.",
    ),
    ScrapedItem(
        headline="Generic market wrap: Sensex, Nifty end flat in choppy trade",
        url="https://example.com/test/4",
        raw_text="No major directional cues from global markets.",
    ),
    # Intentional duplicate URL — tests in-batch dedup
    ScrapedItem(
        headline="Reliance Industries shares surge 4% on strong Q4 earnings beat",
        url="https://example.com/test/1",
        raw_text="Duplicate of item 1 — should NOT be inserted twice.",
    ),
]


def main() -> None:
    print("\n=== CytrusBot Pipeline Logic Test (offline, synthetic data) ===\n")

    # Monkeypatch the live fetch for this test run only.
    ETMarketsRSSScraper.fetch = lambda self: FAKE_ITEMS

    init_db()

    # Clean slate: remove any leftover rows from a previous test run so
    # results are reproducible regardless of how many times this is run.
    with get_db() as db:
        db.query(NewsLog).filter(NewsLog.url.like("https://example.com/test/%")).delete(
            synchronize_session=False
        )

    print("1. Scraping 5 synthetic items (1 intentional duplicate)...")
    inserted = ETMarketsRSSScraper().run()
    assert inserted == 4, f"FAIL: expected 4 inserted, got {inserted}"
    print(f"   PASS — {inserted} inserted, duplicate correctly skipped\n")

    print("2. Re-scraping the same items (cross-run dedup)...")
    inserted_again = ETMarketsRSSScraper().run()
    assert inserted_again == 0, f"FAIL: expected 0 on rerun, got {inserted_again}"
    print(f"   PASS — {inserted_again} inserted, all already known\n")

    print("3. Running NLP pipeline...")
    processed = run_nlp_pipeline()
    assert processed == 4, f"FAIL: expected 4 processed, got {processed}"
    print(f"   PASS — {processed} rows processed\n")

    print("4. Verifying asset tagging accuracy...")
    with get_db() as db:
        reliance = db.query(NewsLog).filter(NewsLog.url == "https://example.com/test/1").first()
        btc = db.query(NewsLog).filter(NewsLog.url == "https://example.com/test/2").first()
        hdfc = db.query(NewsLog).filter(NewsLog.url == "https://example.com/test/3").first()
        generic = db.query(NewsLog).filter(NewsLog.url == "https://example.com/test/4").first()

        assert reliance.asset_tag == "RELIANCE" and reliance.market_type == MarketType.EQUITY, (
            f"FAIL: Reliance headline mistagged as {reliance.asset_tag}/{reliance.market_type}"
        )
        assert btc.asset_tag == "BTC/USDT" and btc.market_type == MarketType.CRYPTO, (
            f"FAIL: Bitcoin headline mistagged as {btc.asset_tag}/{btc.market_type} "
            f"(this is the exact bug the word-boundary fix prevents)"
        )
        assert hdfc.asset_tag == "HDFCBANK", f"FAIL: HDFC headline mistagged as {hdfc.asset_tag}"
        assert generic.asset_tag is None, f"FAIL: generic headline wrongly tagged {generic.asset_tag}"

    print("   PASS — Reliance->RELIANCE, Bitcoin->BTC/USDT, HDFC->HDFCBANK, generic->untagged\n")

    print("=== ALL TESTS PASSED ===")
    print("\nNote: sentiment scores from VADER will skew mild/neutral-positive even")
    print("on negative financial headlines (e.g. 'crashes', 'selloff', 'slide' aren't")
    print("strongly negative in VADER's general-purpose lexicon). This is a known v1")
    print("limitation, not a bug — worth revisiting with a finance-tuned approach")
    print("(e.g. Gemini-based scoring) before Phase 2 relies heavily on these scores.\n")


if __name__ == "__main__":
    main()
