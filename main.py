"""
main.py — CytrusBot 🍊
Entry point. Boots logger, DB, and scheduler loop.
Run: python main.py
"""

import sys
import time
import schedule
from loguru import logger
from rich.console import Console

# ─── Boot order matters ──────────────────────────────────────────────────────
from utils.logger import setup_logger
setup_logger()

import config
from config import print_config_summary
from db.database import init_db, ping_db
from scrapers.rss_scraper import ETMarketsRSSScraper
from nlp.pipeline import run_nlp_pipeline
from signals.signal_generator import run_signal_generator
from signals.risk_manager import run_risk_manager, reset_daily_halt
from executor.execution_engine import run_execution_engine, reconcile_on_startup
from executor.paper_trader import get_recent_trade_events
from bot.notifier import (
    notify, notify_trade_open, notify_trade_close,
    notify_error, send_daily_digest,
)
from bot.telegram_bot import start_bot_thread

console = Console()


def run_et_rss_scraper() -> None:
    """Thin wrapper so an exception inside the scraper logs cleanly
    instead of killing the `schedule` library's job loop."""
    try:
        ETMarketsRSSScraper().run()
    except Exception as e:
        logger.error(f"[SCHEDULER] ET RSS scraper job failed: {e}")
        notify_error("ET RSS Scraper", e)


def run_nlp_pipeline_job() -> None:
    """Thin wrapper, same reasoning as above."""
    try:
        run_nlp_pipeline()
    except Exception as e:
        logger.error(f"[SCHEDULER] NLP pipeline job failed: {e}")
        notify_error("NLP Pipeline", e)


def run_signal_generator_job() -> None:
    """Thin wrapper for the Phase 2 signal generator."""
    try:
        run_signal_generator()
    except Exception as e:
        logger.error(f"[SCHEDULER] Signal generator job failed: {e}")
        notify_error("Signal Generator", e)


def run_risk_manager_job() -> None:
    """Thin wrapper for the Phase 3 risk manager."""
    try:
        run_risk_manager()
    except Exception as e:
        logger.error(f"[SCHEDULER] Risk manager job failed: {e}")
        notify_error("Risk Manager", e)


def reset_daily_halt_job() -> None:
    """Thin wrapper for midnight daily halt reset."""
    try:
        reset_daily_halt()
    except Exception as e:
        logger.error(f"[SCHEDULER] Daily halt reset job failed: {e}")
        notify_error("Daily Halt Reset", e)


def send_daily_digest_job() -> None:
    """Thin wrapper for 15:35 IST daily digest."""
    try:
        send_daily_digest()
    except Exception as e:
        logger.error(f"[SCHEDULER] Daily digest job failed: {e}")
        notify_error("Daily Digest", e)


def run_execution_engine_job() -> None:
    """Phase 6 execution engine + Phase 7 trade notifications."""
    try:
        run_execution_engine()
        # Notify on any trades opened or closed in the last 20 minutes
        opened, closed = get_recent_trade_events(minutes=20)
        for trade in opened:
            notify_trade_open(trade)
        for trade in closed:
            notify_trade_close(trade)
    except Exception as e:
        logger.error(f"[SCHEDULER] Execution engine job failed: {e}")
        notify_error("Execution Engine", e)


def startup_checks() -> None:
    """Run all pre-flight checks before starting the bot."""
    console.rule("[bold cyan]🍊 CytrusBot Starting[/bold cyan]")
    print_config_summary()

    # DB check
    if not ping_db():
        logger.critical("[BOOT] Database unreachable. Exiting.")
        sys.exit(1)
    logger.info("[BOOT] Database OK")

    # Paper mode warning
    if config.PAPER_MODE:
        logger.warning("[BOOT] ⚠️  PAPER MODE ON — no real orders will be placed")
    else:
        logger.warning("[BOOT] 🔴 LIVE MODE — real money at risk!")

    # Kite token check
    if not config.KITE_ACCESS_TOKEN:
        logger.warning("[BOOT] Kite access token missing — equity trading disabled")

    # Binance key check
    if not config.BINANCE_API_KEY:
        logger.warning("[BOOT] Binance key missing — crypto trading disabled")

    logger.success("[BOOT] Pre-flight checks complete ✓")


def schedule_jobs() -> None:
    """Register all recurring jobs."""

    # ── Scrapers ─────────────────────────────────────────────────────────────
    schedule.every(15).minutes.do(run_et_rss_scraper)
    # schedule.every(5).minutes.do(run_scraper, "glint_trade")           # Phase 1b
    # schedule.every(15).minutes.do(run_scraper, "polymarket")           # Phase 1b
    # schedule.every().day.at("09:00").do(run_scraper, "nse_premarket")  # Phase 1b

    # ── NLP pipeline ─────────────────────────────────────────────────────────
    schedule.every(10).minutes.do(run_nlp_pipeline_job)

    # ── Signal generator ─────────────────────────────────────────────────────
    schedule.every(15).minutes.do(run_signal_generator_job)

    # ── Risk manager ──────────────────────────────────────────────────────────
    schedule.every(15).minutes.do(run_risk_manager_job)

    # ── Execution engine (Phase 5 paper trader + Phase 6 orchestration) ───────
    schedule.every(15).minutes.do(run_execution_engine_job)

    # ── Daily halt reset ──────────────────────────────────────────────────────
    schedule.every().day.at("00:01").do(reset_daily_halt_job)

    # ── Daily digest (15:35 IST = market close) ───────────────────────────────
    schedule.every().day.at("15:35").do(send_daily_digest_job)

    logger.info("[SCHEDULER] All jobs registered (scraper, NLP, signals, risk, execution, digest)")


def main_loop() -> None:
    logger.info("[LOOP] Entering main scheduler loop. Ctrl+C to stop.")
    try:
        while True:
            schedule.run_pending()
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("[LOOP] Shutdown requested by user. Goodbye 🍊")
        sys.exit(0)


if __name__ == "__main__":
    startup_checks()
    init_db()
    schedule_jobs()

    reconcile_on_startup()

    # Start Telegram bot in background thread (Phase 7)
    start_bot_thread()
    notify("🍊 *CytrusBot started*\nAll systems online. Paper trading active.")

    logger.info("[BOOT] Running all pipeline jobs once immediately for verification...")
    run_et_rss_scraper()
    run_nlp_pipeline_job()
    run_signal_generator_job()
    run_risk_manager_job()
    run_execution_engine_job()

    main_loop()
