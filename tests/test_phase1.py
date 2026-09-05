"""
tests/test_phase1.py — CytrusBot
Manual smoke test for Phase 1 (scraper + NLP pipeline) — runs both
once and prints what landed in the DB, without starting the full
scheduler loop.

Run: python -m tests.test_phase1
(Not pytest — plain script so you get clear, readable output.)
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from utils.logger import setup_logger

setup_logger()

from db.database import init_db, get_db
from db.models import NewsLog
from nlp.pipeline import run_nlp_pipeline
from scrapers.rss_scraper import ETMarketsRSSScraper


def main() -> None:
    print("\n=== CytrusBot Phase 1 Smoke Test ===\n")

    init_db()

    print("1. Running ET RSS scraper...")
    inserted = ETMarketsRSSScraper().run()
    print(f"   -> {inserted} new rows inserted\n")

    print("2. Running NLP pipeline...")
    processed = run_nlp_pipeline()
    print(f"   -> {processed} rows processed\n")

    print("3. Sample of tagged rows:")
    with get_db() as db:
        rows = (
            db.query(NewsLog)
            .filter(NewsLog.processed == True)  # noqa: E712
            .order_by(NewsLog.created_at.desc())
            .limit(10)
            .all()
        )
        if not rows:
            print("   No processed rows yet — either nothing matched the")
            print("   watchlist, or the scraper returned 0 items. Check the")
            print("   logs above for the actual reason before assuming a bug.")
        for row in rows:
            tag = row.asset_tag or "—"
            score = (
                f"{row.sentiment_score:+.2f}"
                if row.sentiment_score is not None
                else "—"
            )
            print(f"   [{tag:>10}] ({score})  {row.headline[:70]}")

    print("\n=== Done ===\n")


if __name__ == "__main__":
    main()
