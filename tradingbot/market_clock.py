"""
US stock market clock.

Everything is computed in America/New_York time, so the bot behaves the same
whether the server runs in Eastern time, UTC (Render, Railway) or anywhere else.
Knows weekends, the regular NYSE holidays and the 1 PM early closes.

Unscheduled closures (e.g. a national day of mourning) can't be predicted;
add those dates through the `extra_holidays` argument.
"""

import datetime as dt
from zoneinfo import ZoneInfo

ET = ZoneInfo('America/New_York')

REGULAR_OPEN = dt.time(9, 30)
REGULAR_CLOSE = dt.time(16, 0)
EARLY_CLOSE = dt.time(13, 0)


def _nth_weekday(year, month, weekday, n):
    """n-th given weekday (Mon=0) of a month; n=-1 means the last one."""
    if n > 0:
        first = dt.date(year, month, 1)
        offset = (weekday - first.weekday()) % 7
        return first + dt.timedelta(days=offset + 7 * (n - 1))
    # Last occurrence: step back from the first day of the next month
    nxt = dt.date(year + (month == 12), month % 12 + 1, 1)
    last = nxt - dt.timedelta(days=1)
    return last - dt.timedelta(days=(last.weekday() - weekday) % 7)


def _easter(year):
    """Gregorian Easter Sunday (anonymous Gregorian algorithm)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741  (names follow the published algorithm)
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return dt.date(year, month, day + 1)


def _observed(day):
    """Saturday holidays move to Friday, Sunday holidays to Monday."""
    if day.weekday() == 5:
        return day - dt.timedelta(days=1)
    if day.weekday() == 6:
        return day + dt.timedelta(days=1)
    return day


def nyse_holidays(year):
    """Dict of {date: holiday name} for the regular NYSE holidays in a year."""
    days = {}

    # New Year's Day: NYSE does not close on Friday Dec 31 when Jan 1 is a Saturday
    new_year = dt.date(year, 1, 1)
    if new_year.weekday() != 5:
        days[_observed(new_year)] = "New Year's Day"

    days[_nth_weekday(year, 1, 0, 3)] = 'Martin Luther King Jr. Day'
    days[_nth_weekday(year, 2, 0, 3)] = "Washington's Birthday"
    days[_easter(year) - dt.timedelta(days=2)] = 'Good Friday'
    days[_nth_weekday(year, 5, 0, -1)] = 'Memorial Day'
    if year >= 2022:
        days[_observed(dt.date(year, 6, 19))] = 'Juneteenth'
    days[_observed(dt.date(year, 7, 4))] = 'Independence Day'
    days[_nth_weekday(year, 9, 0, 1)] = 'Labor Day'
    days[_nth_weekday(year, 11, 3, 4)] = 'Thanksgiving Day'
    days[_observed(dt.date(year, 12, 25))] = 'Christmas Day'
    return days


class MarketClock:
    """
    Answers "is the market open right now?" in Eastern time.

    Args:
        open_time: when the bot may start trading (never earlier than 9:30 ET)
        close_time: when the bot stops trading (never later than the real close)
        extra_holidays: iterable of dates (or 'YYYY-MM-DD' strings) to treat as closed
    """

    def __init__(self, open_time=REGULAR_OPEN, close_time=REGULAR_CLOSE, extra_holidays=()):
        self.open_time = max(open_time, REGULAR_OPEN)
        self.close_time = min(close_time, REGULAR_CLOSE)
        self.extra_holidays = {dt.date.fromisoformat(d) if isinstance(d, str) else d for d in extra_holidays}

    @staticmethod
    def now():
        return dt.datetime.now(ET)

    @staticmethod
    def _to_et(moment):
        if moment is None:
            return dt.datetime.now(ET)
        if moment.tzinfo is None:
            raise ValueError('MarketClock needs timezone-aware datetimes')
        return moment.astimezone(ET)

    def holiday_name(self, day):
        if day in self.extra_holidays:
            return 'Market closed (custom date)'
        return nyse_holidays(day.year).get(day)

    def is_trading_day(self, day):
        return day.weekday() < 5 and self.holiday_name(day) is None

    def is_early_close(self, day):
        """1 PM closes: July 3, the day after Thanksgiving, Christmas Eve."""
        if not self.is_trading_day(day):
            return False
        thanksgiving = _nth_weekday(day.year, 11, 3, 4)
        return day in (
            dt.date(day.year, 7, 3),
            thanksgiving + dt.timedelta(days=1),
            dt.date(day.year, 12, 24),
        )

    def session(self, day):
        """(open, close) as aware datetimes for the bot's trading window, or None."""
        if not self.is_trading_day(day):
            return None
        close = min(self.close_time, EARLY_CLOSE) if self.is_early_close(day) else self.close_time
        return (dt.datetime.combine(day, self.open_time, ET), dt.datetime.combine(day, close, ET))

    def is_open(self, moment=None):
        moment = self._to_et(moment)
        session = self.session(moment.date())
        return bool(session) and session[0] <= moment < session[1]

    def next_open(self, moment=None):
        """The next time the trading window opens (now, if it's open)."""
        moment = self._to_et(moment)
        day = moment.date()
        for _ in range(15):
            session = self.session(day)
            if session and moment < session[1]:
                return max(session[0], moment)
            day += dt.timedelta(days=1)
        return None

    def trading_days_back(self, day, count):
        """The `count` most recent trading days up to and including `day`."""
        days = []
        while len(days) < count:
            if self.is_trading_day(day):
                days.append(day)
            day -= dt.timedelta(days=1)
        return days

    def status(self, moment=None):
        """Plain-language market state for the dashboard."""
        moment = self._to_et(moment)
        day = moment.date()
        session = self.session(day)
        if session and session[0] <= moment < session[1]:
            return {
                'open': True,
                'reason': 'Open',
                'closes_at': session[1].isoformat(),
                'next_open': None,
                'early_close': self.is_early_close(day),
            }
        if day.weekday() >= 5:
            reason = 'Weekend'
        elif self.holiday_name(day):
            reason = self.holiday_name(day)
        elif session and moment < session[0]:
            reason = 'Before trading window'
        else:
            reason = 'After trading window'
        nxt = self.next_open(moment)
        return {
            'open': False,
            'reason': reason,
            'closes_at': None,
            'next_open': nxt.isoformat() if nxt else None,
            'next_open_label': nxt.strftime('%a %b %d, %I:%M %p ET') if nxt else None,
            'early_close': False,
        }
