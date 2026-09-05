"""
scrapers/base_scraper.py — CytrusBot
Abstract base class all scrapers implement. Keeps a consistent
fetch -> dedup -> persist contract so main.py (and the scheduler)
can treat every scraper the same way regardless of source.
"""

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod

from loguru import logger

from db.database import get_db
from db.models import NewsLog


class ScrapedItem:
    """One raw item pulled from a source, before NLP processing."""

    __slots__ = ("headline", "url", "raw_text")

    def __init__(self, headline: str, url: str, raw_text: str = ""):
        self.headline = (headline or "").strip()
        self.url = (url or "").strip()
        self.raw_text = (raw_text or "").strip()


class BaseScraper(ABC):
    """Subclass this for every new source. Implement `fetch()` only —
    dedup + DB writes are handled here so every scraper behaves the same
    and one bad source can never take down the others."""

    source_name: str = "base"

    @abstractmethod
    def fetch(self) -> list[ScrapedItem]:
        """Pull raw items from the source. Must not raise on a network/parse
        failure — catch it, log it, and return [] instead. The scheduler
        calls this on a timer; an uncaught exception here would otherwise
        kill that scheduled job silently."""
        raise NotImplementedError

    @staticmethod
    def _url_hash(url: str) -> str:
        return hashlib.md5(url.encode("utf-8")).hexdigest()

    def run(self) -> int:
        """Fetch, dedup (both against DB history and within this batch),
        insert new rows one at a time. Returns count of new rows inserted.

        Each item gets its own short DB transaction — if one insert fails
        (e.g. a rare unique-constraint race), only that item is lost, not
        the whole batch.
        """
        items = self.fetch()
        if not items:
            logger.warning(f"[SCRAPER:{self.source_name}] 0 items fetched")
            return 0

        inserted = 0
        seen_hashes: set[str] = set()

        for item in items:
            if not item.url or not item.headline:
                continue  # skip malformed items rather than fail the batch

            url_hash = self._url_hash(item.url)
            if url_hash in seen_hashes:
                continue  # duplicate within this same fetch
            seen_hashes.add(url_hash)

            try:
                with get_db() as db:
                    exists = (
                        db.query(NewsLog.id)
                        .filter(NewsLog.url_hash == url_hash)
                        .first()
                    )
                    if exists:
                        continue
                    db.add(
                        NewsLog(
                            source=self.source_name,
                            headline=item.headline,
                            url=item.url,
                            url_hash=url_hash,
                            raw_text=item.raw_text,
                            processed=False,
                        )
                    )
                inserted += 1
            except Exception as e:
                logger.error(
                    f"[SCRAPER:{self.source_name}] Insert failed for "
                    f"'{item.headline[:50]}...': {e}"
                )
                continue

        logger.info(
            f"[SCRAPER:{self.source_name}] {inserted} new / {len(items)} fetched"
        )
        return inserted
