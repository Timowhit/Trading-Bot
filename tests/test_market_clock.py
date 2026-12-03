import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from tradingbot.market_clock import ET, MarketClock, nyse_holidays

UTC = ZoneInfo('UTC')


def et(y, m, d, h, mi=0):
    return dt.datetime(y, m, d, h, mi, tzinfo=ET)


def test_2026_holidays():
    days = nyse_holidays(2026)
    expected = {
        dt.date(2026, 1, 1),
        dt.date(2026, 1, 19),
        dt.date(2026, 2, 16),
        dt.date(2026, 4, 3),
        dt.date(2026, 5, 25),
        dt.date(2026, 6, 19),
        dt.date(2026, 7, 3),
        dt.date(2026, 9, 7),
        dt.date(2026, 11, 26),
        dt.date(2026, 12, 25),
    }
    assert set(days) == expected


def test_saturday_new_year_not_observed_on_friday():
    # Jan 1 2022 was a Saturday; NYSE stayed open Friday Dec 31 2021
    assert dt.date(2021, 12, 31) not in nyse_holidays(2021)
    assert dt.date(2022, 1, 1) not in nyse_holidays(2022)


def test_good_friday_dates():
    assert dt.date(2024, 3, 29) in nyse_holidays(2024)
    assert dt.date(2025, 4, 18) in nyse_holidays(2025)


def test_open_uses_eastern_time_even_from_utc():
    clock = MarketClock()
    # 14:00 UTC on a Monday in December = 9:00 ET -> closed
    assert not clock.is_open(dt.datetime(2026, 11, 30, 14, 0, tzinfo=UTC))
    # 15:00 UTC = 10:00 ET -> open
    assert clock.is_open(dt.datetime(2026, 11, 30, 15, 0, tzinfo=UTC))


def test_weekend_and_holiday_closed():
    clock = MarketClock()
    assert not clock.is_open(et(2026, 11, 28, 11))  # Saturday
    assert not clock.is_open(et(2026, 11, 26, 11))  # Thanksgiving
    assert clock.status(et(2026, 11, 26, 11))['reason'] == 'Thanksgiving Day'


def test_early_close_day_after_thanksgiving():
    clock = MarketClock(close_time=dt.time(15, 59))
    assert clock.is_open(et(2026, 11, 27, 12, 30))
    assert not clock.is_open(et(2026, 11, 27, 13, 30))


def test_custom_window_is_clamped_to_real_hours():
    clock = MarketClock(open_time=dt.time(4, 0), close_time=dt.time(20, 0))
    assert not clock.is_open(et(2026, 11, 30, 9, 0))
    assert not clock.is_open(et(2026, 11, 30, 17, 0))


def test_next_open_skips_weekend():
    clock = MarketClock()
    friday_evening = et(2026, 11, 27, 18)
    assert clock.next_open(friday_evening) == et(2026, 11, 30, 9, 30)


def test_extra_holidays():
    clock = MarketClock(extra_holidays=['2026-11-30'])
    assert not clock.is_open(et(2026, 11, 30, 11))


def test_naive_datetime_rejected():
    with pytest.raises(ValueError):
        MarketClock().is_open(dt.datetime(2026, 11, 30, 11))


def test_trading_days_back_skips_holidays():
    days = MarketClock().trading_days_back(dt.date(2026, 11, 30), 5)
    assert days == [
        dt.date(2026, 11, 30),
        dt.date(2026, 11, 27),
        dt.date(2026, 11, 25),
        dt.date(2026, 11, 24),
        dt.date(2026, 11, 23),
    ]
