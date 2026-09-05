"""
db/database.py — CytrusBot
Session factory, DB init, and helper context manager.
"""

from contextlib import contextmanager
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, Session
from loguru import logger

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import config
from db.models import Base


# Create engine — SQLite for dev, swap to Postgres in prod via DATABASE_URL
engine = create_engine(
    config.DATABASE_URL,
    connect_args={"check_same_thread": False} if "sqlite" in config.DATABASE_URL else {},
    echo=False,
)

SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


def init_db() -> None:
    """Create all tables if they don't exist. Safe to call on every startup."""
    Base.metadata.create_all(bind=engine)
    logger.info(f"[DB] Initialized at {config.DATABASE_URL}")


@contextmanager
def get_db() -> Session:
    """Context manager for DB sessions. Always closes on exit."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception as e:
        session.rollback()
        logger.error(f"[DB] Session error, rolled back: {e}")
        raise
    finally:
        session.close()


def ping_db() -> bool:
    """Check DB connection is alive."""
    try:
        with get_db() as db:
            db.execute(text("SELECT 1"))
        return True
    except Exception as e:
        logger.error(f"[DB] Ping failed: {e}")
        return False
