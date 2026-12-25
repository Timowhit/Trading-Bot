"""Daily closing prices for the pages, kept in the database."""

import datetime as dt
import logging
import threading

from .autotest import last_finished_day
from .market_clock import MarketClock

log = logging.getLogger(__name__)

BENCHMARK = 'SPY'  # what the Performance page compares the bot with
HISTORY_DAYS = 1260  # five years, the most Robinhood gives for daily bars
RETRY = dt.timedelta(minutes=10)  # after a failed or incomplete answer


def _key(symbol):
    return f'closes:{symbol}'


class PriceHistory:
    """
    Fetches a symbol's closes at most once per finished trading day. While Robinhood can't be
    reached, the saved ones are used, so an older chart stays available.

    Args:
        broker: needs daily_bars(symbol, days) -> [(date, close)]
        store: tradingbot.storage.Store
        login_check: returns None when prices can be read, else why not
        now: injectable for tests
    """

    def __init__(self, broker, store, login_check, now=MarketClock.now):
        self.broker = broker
        self.store = store
        self.login_check = login_check
        self.now = now
        self._retry_at = {}  # symbol -> when it may be asked for again
        self._lock = threading.Lock()

    def closes(self, symbol, extra_holidays=()):
        """[(date, close)] on finished trading days, oldest first; empty if there never was an answer."""
        now = self.now()
        due = last_finished_day(MarketClock(extra_holidays=extra_holidays), now)
        saved = self._saved(symbol)
        if saved and saved[-1][0] >= due:
            return saved
        with self._lock:  # one request asks; others arriving meanwhile use the saved closes
            if symbol in self._retry_at and now < self._retry_at[symbol]:
                return saved
            self._retry_at[symbol] = now + RETRY
        try:
            problem = self.login_check()
            if problem:
                log.warning(f'Daily prices of {symbol} are not available: {problem}')
                return saved
            fresh = [(day, close) for day, close in self.broker.daily_bars(symbol, HISTORY_DAYS) if day <= due]
            if fresh:
                self.store.set_json(_key(symbol), [[day.isoformat(), close] for day, close in fresh])
            return fresh or saved
        except Exception as e:
            log.warning(f'Daily prices of {symbol} could not be loaded: {e}')
            return saved

    def _saved(self, symbol):
        return [(dt.date.fromisoformat(day), close) for day, close in self.store.get_json(_key(symbol)) or []]
