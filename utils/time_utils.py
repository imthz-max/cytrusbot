"""
utils/time_utils.py — CytrusBot
IST timezone helpers and market hours gate.
"""

from datetime import datetime, time
import pytz

IST = pytz.timezone("Asia/Kolkata")


def now_ist() -> datetime:
    """Current datetime in IST."""
    return datetime.now(IST)


def is_nse_open() -> bool:
    """Returns True if NSE market is currently open."""
    now = now_ist()

    # Skip weekends
    if now.weekday() >= 5:
        return False

    market_open  = time(9, 15)
    market_close = time(15, 25)   # 5 min buffer before 3:30 PM

    return market_open <= now.time() <= market_close


def is_pre_market() -> bool:
    """Returns True during pre-market scan window (9:00–9:15 AM IST)."""
    now = now_ist()
    if now.weekday() >= 5:
        return False
    return time(9, 0) <= now.time() < time(9, 15)


def seconds_until_market_open() -> int:
    """Seconds until NSE opens. Returns 0 if already open."""
    if is_nse_open():
        return 0
    now = now_ist()
    open_today = now.replace(hour=9, minute=15, second=0, microsecond=0)
    if now > open_today:
        # Already past today's open — count to tomorrow
        from datetime import timedelta
        open_today += timedelta(days=1)
    return max(0, int((open_today - now).total_seconds()))
