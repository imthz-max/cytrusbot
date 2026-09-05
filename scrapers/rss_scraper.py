"""
scrapers/rss_scraper.py — CytrusBot
Scrapes the Economic Times Markets RSS feed for headlines that feed
the NLP/sentiment pipeline.

NOTE: I verified this exact feed URL exists via web search (it's ET's
official Markets RSS feed), but I could NOT live-test that it returns
data from this sandboxed environment — economictimes.indiatimes.com is
blocked on my end. Run the __main__ block below on your Mac FIRST,
before wiring this into the scheduler, to confirm it actually works:

    source cytrusenv/bin/activate
    python -m scrapers.rss_scraper

If it prints 0 items or errors, the feed URL or site structure may have
changed — check the printed error before assuming the rest of the
pipeline is broken.
"""

import feedparser
from loguru import logger

from scrapers.base_scraper import BaseScraper, ScrapedItem

ET_MARKETS_RSS_URL = "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms"


class ETMarketsRSSScraper(BaseScraper):
    source_name = "et_rss"

    def fetch(self) -> list[ScrapedItem]:
        try:
            feed = feedparser.parse(ET_MARKETS_RSS_URL)
        except Exception as e:
            logger.error(f"[SCRAPER:{self.source_name}] Fetch failed: {e}")
            return []

        # feedparser sets bozo=1 on malformed XML rather than raising —
        # check it explicitly so a broken/changed feed doesn't silently
        # return zero usable items without anyone noticing why.
        if getattr(feed, "bozo", 0) and not feed.entries:
            logger.error(
                f"[SCRAPER:{self.source_name}] Malformed feed, 0 usable entries: "
                f"{getattr(feed, 'bozo_exception', 'unknown parse error')}"
            )
            return []

        items: list[ScrapedItem] = []
        for entry in feed.entries:
            headline = getattr(entry, "title", "").strip()
            url = getattr(entry, "link", "").strip()
            summary = getattr(entry, "summary", "") or getattr(entry, "description", "")
            if not headline or not url:
                continue
            items.append(ScrapedItem(headline=headline, url=url, raw_text=summary))

        return items


if __name__ == "__main__":
    # Standalone smoke test — does NOT touch the database, just verifies
    # the feed is alive and parses. Run this before anything else.
    print(f"Fetching: {ET_MARKETS_RSS_URL}\n")

    scraper = ETMarketsRSSScraper()
    results = scraper.fetch()

    print(f"Fetched {len(results)} items\n")
    if not results:
        print("⚠️  0 items — check the error logged above. The feed URL")
        print("   may have changed, or there's a network issue on this machine.")
    for item in results[:5]:
        print(f"- {item.headline}")
        print(f"  {item.url}\n")
