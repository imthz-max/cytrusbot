"""
utils/logger.py — CytrusBot
Loguru setup: console + rotating file log.
Import this once in main.py — all other modules use `from loguru import logger`.
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from loguru import logger
import config


def setup_logger() -> None:
    logger.remove()  # Remove default handler

    # Console — clean format with color
    logger.add(
        sys.stdout,
        format="<green>{time:HH:mm:ss}</green> | <level>{level:<8}</level> | <cyan>{name}</cyan> — {message}",
        level=config.LOG_LEVEL,
        colorize=True,
    )

    # File — full format, rotate daily, keep 14 days
    logger.add(
        config.LOG_DIR / "cytrusbot_{time:YYYY-MM-DD}.log",
        format="{time:YYYY-MM-DD HH:mm:ss} | {level:<8} | {name}:{function}:{line} — {message}",
        level="DEBUG",
        rotation="00:00",     # New file at midnight
        retention="14 days",
        compression="zip",
        encoding="utf-8",
    )

    logger.info("🍊 CytrusBot logger initialized")
