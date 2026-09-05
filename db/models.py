"""
db/models.py — CytrusBot
All database table definitions using SQLAlchemy ORM.
"""

from datetime import datetime
from sqlalchemy import (
    Column, Integer, Float, String, Boolean,
    DateTime, Text, Enum as SAEnum
)
from sqlalchemy.orm import DeclarativeBase
import enum


class Base(DeclarativeBase):
    pass


# ─── Enums ───────────────────────────────────────────────────────────────────

class MarketType(str, enum.Enum):
    EQUITY = "equity"
    CRYPTO = "crypto"

class SignalAction(str, enum.Enum):
    BUY  = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"

class TradeStatus(str, enum.Enum):
    OPEN      = "OPEN"
    CLOSED    = "CLOSED"
    CANCELLED = "CANCELLED"
    PAPER     = "PAPER"


# ─── Tables ──────────────────────────────────────────────────────────────────

class NewsLog(Base):
    """Every scraped news item from all sources."""
    __tablename__ = "news_log"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    source          = Column(String(64), nullable=False)       # e.g. "polymarket", "glint_trade", "et_rss"
    headline        = Column(Text, nullable=False)
    url             = Column(String(512), unique=True)         # dedup key
    url_hash        = Column(String(64), unique=True)          # md5 of url
    raw_text        = Column(Text)
    sentiment_score = Column(Float)                            # -1.0 to +1.0, null until processed
    asset_tag       = Column(String(64))                       # e.g. "BTCUSDT", "TATASILV", "NIFTY"
    market_type     = Column(SAEnum(MarketType))
    processed       = Column(Boolean, default=False)
    created_at      = Column(DateTime, default=datetime.utcnow)


class Signal(Base):
    """Generated trade signals before risk check."""
    __tablename__ = "signals"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    asset           = Column(String(32), nullable=False)       # e.g. "LTC/USDT", "TATASILV"
    market_type     = Column(SAEnum(MarketType), nullable=False)
    action          = Column(SAEnum(SignalAction), nullable=False)
    entry_price     = Column(Float)
    stop_loss       = Column(Float)
    take_profit     = Column(Float)
    confidence      = Column(Float)                            # 0.0 – 1.0
    sentiment_score = Column(Float)
    source_news_id  = Column(Integer)                          # FK to news_log.id
    approved        = Column(Boolean, default=False)           # passed risk check?
    reject_reason   = Column(String(256))                      # if not approved
    created_at      = Column(DateTime, default=datetime.utcnow)


class Trade(Base):
    """Executed trades (real or paper)."""
    __tablename__ = "trades"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    signal_id       = Column(Integer)                          # FK to signals.id
    asset           = Column(String(32), nullable=False)
    market_type     = Column(SAEnum(MarketType), nullable=False)
    action          = Column(SAEnum(SignalAction), nullable=False)
    status          = Column(SAEnum(TradeStatus), default=TradeStatus.OPEN)
    is_paper        = Column(Boolean, default=True)
    broker_order_id = Column(String(128))                      # from Kite / Binance
    entry_price     = Column(Float, nullable=False)
    exit_price      = Column(Float)
    quantity        = Column(Float, nullable=False)
    stop_loss       = Column(Float)
    take_profit     = Column(Float)
    pnl             = Column(Float)                            # filled on close
    pnl_pct         = Column(Float)
    leverage        = Column(Float, default=1.0)               # 1.0 for equity
    opened_at       = Column(DateTime, default=datetime.utcnow)
    closed_at       = Column(DateTime)
    close_reason    = Column(String(128))                      # "TP hit", "SL hit", "manual", "time exit"


class Portfolio(Base):
    """Daily portfolio snapshot."""
    __tablename__ = "portfolio"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    date            = Column(DateTime, default=datetime.utcnow)
    total_capital   = Column(Float)
    open_positions  = Column(Integer)
    daily_pnl       = Column(Float)
    daily_pnl_pct   = Column(Float)
    cumulative_pnl  = Column(Float)
    win_count       = Column(Integer, default=0)
    loss_count      = Column(Integer, default=0)
    is_halted       = Column(Boolean, default=False)           # kill switch active


class BotState(Base):
    """Persistent bot state flags."""
    __tablename__ = "bot_state"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    key             = Column(String(64), unique=True, nullable=False)
    value           = Column(String(256))
    updated_at      = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    # Keys used:
    # "is_paused"         → "true" / "false"
    # "daily_loss_pct"    → float string, reset at midnight
    # "kite_access_token" → updated by daily token refresh
