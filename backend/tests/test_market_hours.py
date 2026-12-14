"""Regression tests for market-hours gating.

Origin: ``price_ingestion_scheduler`` computed ``now_et.hour = utc.hour - 4``,
a hard-coded EDT offset. In winter the last trading hour was treated as
post-market and pre-market as the regular session, and there was no weekday or
holiday gate, so a full 219-symbol refresh ran on Sunday 2026-12-13 16:58 UTC.
"""
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from application.schedulers import price_ingestion_scheduler as mod

ET = ZoneInfo("America/New_York")


def _at(year, month, day, hour, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=ET)


@pytest.fixture
def freeze(monkeypatch):
    def _freeze(dt):
        monkeypatch.setattr(mod, "_now_eastern", lambda: dt)
    return _freeze


def test_sunday_is_suspended(freeze):
    # The exact moment the production log ran a full refresh.
    freeze(_at(2026, 12, 13, 11, 58))
    assert mod.PriceIngestionScheduler()._current_interval_minutes() == 0


def test_saturday_is_suspended(freeze):
    freeze(_at(2026, 12, 12, 12, 0))
    assert mod.PriceIngestionScheduler()._current_interval_minutes() == 0


def test_winter_last_trading_hour_is_five_minutes(freeze):
    """15:30 ET in winter. Old code returned 30 because UTC-4 == 19:30."""
    freeze(_at(2026, 12, 14, 15, 30))
    assert mod.PriceIngestionScheduler()._current_interval_minutes() == 5


def test_winter_premarket_is_thirty_minutes(freeze):
    """08:30 ET in winter. Old code treated UTC 12:30 as 08:30 and ran 5-min."""
    freeze(_at(2026, 12, 14, 8, 30))
    assert mod.PriceIngestionScheduler()._current_interval_minutes() == 30


def test_summer_session_is_five_minutes(freeze):
    # DST-aware: same wall-clock time, different UTC offset. A fixed -4 offset
    # cannot satisfy both this and the winter case above.
    freeze(_at(2026, 7, 14, 15, 30))
    assert mod.PriceIngestionScheduler()._current_interval_minutes() == 5


@pytest.mark.parametrize("hour,minute,expected", [
    (6, 29, 0),
    (7, 0, 30),
    (9, 29, 30),
    (9, 30, 5),
    (15, 59, 5),
    (16, 0, 30),
    (19, 59, 30),
    (20, 0, 0),
])
def test_session_boundaries(freeze, hour, minute, expected):
    freeze(_at(2026, 12, 14, hour, minute))
    assert mod.PriceIngestionScheduler()._current_interval_minutes() == expected


def test_christmas_is_closed(freeze):
    freeze(_at(2026, 12, 25, 11, 0))
    assert mod.PriceIngestionScheduler()._current_interval_minutes() == 0


def test_good_friday_is_closed(freeze):
    good_friday = mod._good_friday(2027)
    assert good_friday.weekday() == 4
    freeze(datetime(good_friday.year, good_friday.month, good_friday.day, 11, 0, tzinfo=ET))
    assert mod.PriceIngestionScheduler()._current_interval_minutes() == 0


def test_labour_day_is_closed(freeze):
    freeze(_at(2027, 9, 6, 11, 0))     # first Monday of September 2027
    assert mod.PriceIngestionScheduler()._current_interval_minutes() == 0


def test_us_only_holiday_keeps_running(freeze):
    """July 4 is a US holiday but a TSX trading day; the app tracks both."""
    freeze(_at(2027, 7, 5, 11, 0))     # observed Monday
    assert mod.PriceIngestionScheduler()._current_interval_minutes() == 5


def test_new_year_observed_on_friday(freeze):
    # 2028-01-01 is a Saturday -> observed Friday 2027-12-31.
    assert mod._observed(date(2028, 1, 1)) == date(2027, 12, 31)
    freeze(_at(2027, 12, 31, 11, 0))
    assert mod.PriceIngestionScheduler()._current_interval_minutes() == 0
