"""
Keeps the comparison of strategies (comparison.py) up to date: starts one when the owner asks, and
calculates it again after every trading day.

It only reads closing prices and settings. It never changes a setting, the paper portfolio or an order,
so it goes on while the bot is stopped, halted or trading a real account.
"""

import logging
import threading

from .autotest import METHOD_VERSION, last_finished_day
from .comparison import calculate, freeze, options
from .market_clock import MarketClock

log = logging.getLogger(__name__)


class ComparisonKeeper:
    """
    Args:
        store: tradingbot.storage.Store
        settings: tradingbot.settings.SettingsFile, only read
        price_history: needs closes(symbol, extra_holidays) -> [(date, close)]
        now: injectable for tests
        version: of the calculation; a comparison started with another one is not calculated any more
    """

    def __init__(self, store, settings, price_history, now=MarketClock.now, version=METHOD_VERSION):
        self.store = store
        self.settings = settings
        self.price_history = price_history
        self.now = now
        self.version = version
        self._starting = threading.Lock()
        self._used = None  # the comparison and closes last calculated with

    def start(self, chosen, replace=False):
        """
        Begin a new comparison with the strategies `chosen` (ids from comparison.options).

        Returns:
            None when started, else why not. Without `replace` one that is still going is not ended
        """
        settings = self.settings.load()
        frozen, problem = freeze(settings, chosen, self._clock(settings), self.now(), self.version)
        if problem:
            return problem
        with self._starting:
            newest = self._newest()
            if newest and newest['setup']['version'] == self.version and not replace:
                return 'A comparison is already running.'
            self.store.record_comparison(self.now(), frozen)
        log.info(f'Comparing strategies from {frozen["start"]}: {", ".join(s["label"] for s in frozen["setups"])}')
        return None

    def update(self):
        """Calculate the newest comparison through the last finished day. Does nothing if that is done already."""
        newest = self._newest()
        if not newest or newest['setup']['version'] != self.version:
            return
        settings = self.settings.load()
        clock = self._clock(settings)
        frozen, result = newest['setup'], newest['result']
        due = last_finished_day(clock, self.now()).isoformat()
        if due < frozen['start'] or (result and result['through'] == due):
            return
        holidays = settings.get('extra_market_holidays') or []
        closes = {symbol: self.price_history.closes(symbol, holidays) for symbol in frozen['stocks']}
        used = (newest['id'], holidays, closes)
        if used == self._used:
            return  # still waiting for the same prices
        fresh = calculate(frozen, closes, clock)
        if result and fresh['days'] < result['days']:
            log.warning('The comparison of strategies kept its last result: some closing prices are missing now')
        else:
            self.store.save_comparison_result(newest['id'], fresh)
        self._used = used

    def report(self):
        """{'options', 'newest', 'earlier'} for the Performance page. Reads only what is saved."""
        found = self.store.comparisons()
        offered = options(self.settings.load())
        return {
            'options': [{'id': key, **{k: v for k, v in o.items() if k != 'settings'}} for key, o in offered.items()],
            'newest': self._shown(found[0], current=True) if found else None,
            'earlier': [self._shown(row) for row in found[1:]],
        }

    def _shown(self, row, current=False):
        frozen = row['setup']
        outdated = frozen['version'] != self.version
        return {
            'start': frozen['start'],
            'cash': frozen['cash'],
            'stocks': frozen['stocks'],
            'setups': [{k: s[k] for k in ('key', 'label', 'description')} for s in frozen['setups']],
            'result': row['result'],
            'running': current and not outdated,
            'outdated': outdated,
        }

    def _newest(self):
        return next(iter(self.store.comparisons(limit=1)), None)

    @staticmethod
    def _clock(settings):
        return MarketClock(extra_holidays=settings.get('extra_market_holidays') or [])
