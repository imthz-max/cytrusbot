"""
nlp/pipeline.py — CytrusBot
Processes unprocessed NewsLog rows: tags an asset + scores sentiment,
then marks them processed=True.

Deliberately decoupled from the scrapers (see main.py scheduling) so
scraping and NLP can run on different intervals and fail/retry
independently — if NLP logic changes later, you can also just flip
processed back to False on old rows to have them reprocessed.
"""

from loguru import logger

from db.database import get_db
from db.models import NewsLog
from nlp.asset_tagger import tag_asset
from nlp.sentiment import analyze_sentiment

BATCH_SIZE = 50  # cap per run so a large backlog can't block the scheduler loop


def run_nlp_pipeline() -> int:
    """Process up to BATCH_SIZE unprocessed NewsLog rows.
    Returns the count of rows successfully processed."""
    processed_count = 0

    with get_db() as db:
        rows = (
            db.query(NewsLog)
            .filter(NewsLog.processed == False)  # noqa: E712 — SQLAlchemy needs ==, not `is`
            .limit(BATCH_SIZE)
            .all()
        )

        if not rows:
            logger.debug("[NLP] No unprocessed rows")
            return 0

        for row in rows:
            text_for_analysis = f"{row.headline} {row.raw_text or ''}".strip()

            try:
                asset_tag, market_type = tag_asset(text_for_analysis)
                score = analyze_sentiment(text_for_analysis)

                row.asset_tag = asset_tag
                row.market_type = market_type
                row.sentiment_score = score
                row.processed = True
                processed_count += 1
            except Exception as e:
                # Leave processed=False on failure so this row gets
                # retried next run instead of silently being skipped forever.
                logger.error(f"[NLP] Failed on NewsLog id={row.id}: {e}")
                continue

    logger.info(f"[NLP] Processed {processed_count} rows")
    return processed_count
