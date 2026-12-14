"""Plans price ingestion jobs with North-American market-hours awareness.

Schedule (America/New_York, DST-aware):
- 09:30-16:00 (regular session): every 5 min
- 07:00-09:30, 16:00-20:00 (pre/post): every 30 min
- otherwise, weekends and shared market holidays: suspended

The previous implementation subtracted a hard-coded 4 hours from a UTC hour,
which is the EDT offset. In winter (UTC-5) it shifted the whole window an hour
early: the final trading hour was downgraded to 30-minute cadence and pre-market
refreshes started at 08:30 ET. It also had no weekday or holiday gate, so it ran
a full refresh on a closed market every weekend.

The calendar suspends only when BOTH venues this app tracks are closed (shared
holidays). US-only and Canada-only holidays keep running: an extra call against
a closed venue is harmless, whereas suspending a venue that is actually open
would leave live prices stale.
"""

import logging
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from shared.time_utils import now_utc

logger = logging.getLogger("stockerpro.price.scheduler")

EASTERN = ZoneInfo("America/New_York")

PREMARKET_OPEN_MINUTES = 7 * 60          # 07:00 ET
TRADING_OPEN_MINUTES = 9 * 60 + 30       # 09:30 ET
TRADING_CLOSE_MINUTES = 16 * 60          # 16:00 ET
POSTMARKET_CLOSE_MINUTES = 20 * 60       # 20:00 ET

TRADING_INTERVAL_MINUTES = 5
EXTENDED_INTERVAL_MINUTES = 30


def _now_eastern() -> datetime:
    """Current time in the market's timezone (patched in tests)."""
    return datetime.now(EASTERN)


def _observed(day: date) -> date:
    """Exchange rule: a Saturday holiday is observed the preceding Friday."""
    if day.weekday() == 5:
        return day - timedelta(days=1)
    if day.weekday() == 6:
        return day + timedelta(days=1)
    return day


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _good_friday(year: int) -> date:
    """Easter Sunday (anonymous Gregorian algorithm) minus two days."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day) - timedelta(days=2)


def shared_market_holidays(year: int) -> set[date]:
    """Days on which both NYSE and TSX are closed.

    Deliberately the intersection only: New Year, Good Friday, Labour Day and
    Christmas. See the module docstring for why.
    """
    return {
        _observed(date(year, 1, 1)),
        _observed(date(year, 12, 25)),
        _nth_weekday(year, 9, 0, 1),   # Labour Day: first Monday of September
        _good_friday(year),
    }


def is_market_closed(now_et: datetime) -> bool:
    if now_et.weekday() >= 5:
        return True
    year = now_et.year
    # A New Year's Day that falls on a Saturday is observed on 31 December of
    # the *previous* calendar year, so the neighbouring years must be included.
    holidays = (
        shared_market_holidays(year - 1)
        | shared_market_holidays(year)
        | shared_market_holidays(year + 1)
    )
    return now_et.date() in holidays


class PriceIngestionScheduler:
    """Plans price ingestion jobs with market-hours awareness."""

    def __init__(self) -> None:
        # In-memory cadence gate: tracks when the last job was enqueued so
        # plan() can refuse to emit another until the current interval window
        # has elapsed (5 min trading / 30 min pre-post).  The planner ticks
        # every 60s, so without this gate the job would be re-enqueued every
        # tick once the prior run completes (Sep-2026 defect S1). The windowed
        # dedupe_key is the second line of defence.
        self._last_enqueued_at: datetime | None = None

    @property
    def interval_hours(self) -> float:
        """Current interval in hours (0 = suspended, 5/60 = trading, 30/60 = pre/post)."""
        return self._current_interval_minutes() / 60.0

    def _current_interval_minutes(self) -> int:
        now_et = _now_eastern()

        if is_market_closed(now_et):
            return 0

        minutes = now_et.hour * 60 + now_et.minute
        if TRADING_OPEN_MINUTES <= minutes < TRADING_CLOSE_MINUTES:
            return TRADING_INTERVAL_MINUTES
        if (
            PREMARKET_OPEN_MINUTES <= minutes < TRADING_OPEN_MINUTES
            or TRADING_CLOSE_MINUTES <= minutes < POSTMARKET_CLOSE_MINUTES
        ):
            return EXTENDED_INTERVAL_MINUTES
        return 0

    async def plan(self) -> list[dict[str, Any]]:
        interval = self._current_interval_minutes()
        if interval == 0:
            return []

        now = now_utc()
        if self._last_enqueued_at is not None:
            elapsed_min = (now - self._last_enqueued_at).total_seconds() / 60.0
            if elapsed_min < interval:
                logger.debug(
                    "[PRICE] Within %d-min window (%.1f min since last job) — skip",
                    interval, elapsed_min,
                )
                return []

        self._last_enqueued_at = now

        # Windowed dedupe_key: bucket time to the interval so consecutive planner
        # ticks within the same window (5min trading / 30min pre-post) produce the
        # same key and the enqueue dedup layer merges them.
        minute_of_day = now.hour * 60 + now.minute
        bucket = minute_of_day // interval
        dedupe_key = f"price_ingestion_{interval}m_{bucket}"

        return [{
            "job_type": "price_ingestion",
            "dedupe_key": dedupe_key,
            "priority": 40,
            "payload": {"interval_minutes": interval},
        }]
