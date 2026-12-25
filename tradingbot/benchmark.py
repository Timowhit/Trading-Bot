"""Daily closes of the fund the Performance page compares the bot with, kept in the database."""

import datetime as dt
import threading

from .autotest import last_finished_day
from .market_clock import MarketClock

SYMBOL = 'SPY'
STORE_KEY = f'benchmark:{SYMBOL}'
HISTORY_DAYS = 1260  # five years, the most Robinhood gives for daily bars
RETRY = dt.timedelta(minutes=10)  # after a failed or incomplete answer


class Benchmark:
    """
    Fetches the closes at most once per finished trading day. While Robinhood can't be reached,
    the saved ones are used, so an older comparison stays available.

    Args:
        broker: needs daily_bars(symbol, days) -> [(date, close)]
        store: tradingbot.storage.Store
        login_check: returns None when prices can be read, else why not
        now, log: injectable for tests
    """

    def __init__(self, broker, store, login_check, now=MarketClock.now, log=print):
        self.broker = broker
        self.store = store
        self.login_check = login_check
        self.now = now
        self.log = log
        self._retry_at = None
        self._fetching = threading.Lock()  # one fetch at a time; other requests use the saved closes

    def closes(self, extra_holidays=()):
        """[(date, close)] on finished trading days, oldest first; empty if there never was an answer."""
        now = self.now()
        due = last_finished_day(MarketClock(extra_holidays=extra_holidays), now)
        saved = self._saved()
        if saved and saved[-1][0] >= due:
            return saved
        if (self._retry_at and now < self._retry_at) or not self._fetching.acquire(blocking=False):
            return saved
        try:
            self._retry_at = now + RETRY
            problem = self.login_check()
            if problem:
                self.log(f'{SYMBOL} prices for the comparison are not available: {problem}')
                return saved
            fresh = [(day, close) for day, close in self.broker.daily_bars(SYMBOL, HISTORY_DAYS) if day <= due]
            if not fresh:
                return saved
            self.store.set_json(STORE_KEY, [[day.isoformat(), close] for day, close in fresh])
            return fresh
        except Exception as e:
            self.log(f'{SYMBOL} prices for the comparison could not be loaded: {e}')
            return saved
        finally:
            self._fetching.release()

    def _saved(self):
        return [(dt.date.fromisoformat(day), close) for day, close in self.store.get_json(STORE_KEY) or []]
