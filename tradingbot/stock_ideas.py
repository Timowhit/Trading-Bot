"""
One stock or fund at a time to add to the watchlist, for the card on Home.

The ideas are the picks of tradingbot/suggestions.py for the saved settings, looked for again once a
week and whenever the setup changes. The owner adds or ignores each one: nothing here changes the
watchlist, and an idea is a lead, not proof. Choosing stocks this way did not reliably do better than
the average of the list (notes/future/2026-12-30-strategy-approaches.md).
"""

import datetime as dt
import threading

from .autotest import settings_hash
from .market_clock import MarketClock
from .risk import SIMILAR_CORRELATION
from .settings import is_swing, stocks_from

FOUND_KEY = 'stock_ideas'
IGNORED_KEY = 'ignored_stock_ideas'  # {symbol: the day it was ignored}
IGNORED_DAYS = 90
LOOK_AGAIN_DAYS = 7
RETRY_AFTER = dt.timedelta(hours=1)


def pick_idea(result, stocks, ignored, today):
    """
    The best pick that would add something, or None.

    Args:
        result: what suggest() returned
        stocks: the symbols on the owner's list
        ignored: {symbol: ISO date it was ignored}

    Returns:
        a pick of `result`: not on the list, not ignored in the last IGNORED_DAYS, not moving together
        with a stock on the list, and better than the average of everything compared
    """
    for pick in result['picks']:
        ignored_on = ignored.get(pick['symbol'])
        if pick['symbol'] in stocks:
            continue
        if ignored_on and today < dt.date.fromisoformat(ignored_on) + dt.timedelta(days=IGNORED_DAYS):
            continue
        if pick['alike'] and pick['alike']['correlation'] >= SIMILAR_CORRELATION:
            continue
        if pick['ranked']['ratio'] <= result['average']['ranked']['ratio']:
            continue
        return pick
    return None


def describe_idea(pick, result):
    """The card: {'symbol', 'name', 'kind', 'reasons': [sentence]}."""

    def figures(row):
        return f'{row["annual_return"]:.1%} a year with a largest fall of {row["max_drawdown"]:.1%}'

    ranked, average = pick['ranked'], result['average']
    reasons = [
        f'With your strategy it made {figures(ranked)}, in the years before {result["check_from"]}. '
        f'The {result["compared"]} stocks and funds compared averaged {figures(average["ranked"])}.',
        f'Over the last year, which was not used to choose it, it made {pick["check"]["annual_return"]:.1%}, '
        f'against an average of {average["check"]["annual_return"]:.1%}.',
    ]
    if pick['alike']:
        close = pick['alike']
        reasons.append(
            f'Of your stocks it moves most like {close["symbol"]}: {close["correlation"]:.2f}, where 1 is the same and '
            f'0 is unrelated.'
        )
    if pick['not_compared']:
        reasons.append(f'It could not be compared with {", ".join(pick["not_compared"])}.')
    return {'symbol': pick['symbol'], 'name': pick['name'], 'kind': pick['kind'], 'reasons': reasons}


class StockIdeas:
    """
    Args:
        store: tradingbot.storage.Store, keeps the last search and what was ignored
        finder: tradingbot.suggestions.StockFinder
        now: injectable for tests
    """

    def __init__(self, store, finder, now=MarketClock.now):
        self.store = store
        self.finder = finder
        self.now = now
        self._lock = threading.Lock()  # guards _failed_at, and the change to the ignored list
        self._failed_at = None

    def current(self, settings):
        """
        Returns:
            {'idea': describe_idea() or None, 'due': whether look() should be called}
        """
        if not settings.get('suggest_stocks', True) or not is_swing(settings):
            return {'idea': None, 'due': False}
        now = self.now()
        found = self.store.get_json(FOUND_KEY)
        usable = bool(found) and found['settings_hash'] == settings_hash(settings)
        fresh = usable and now.date() < dt.date.fromisoformat(found['found_on']) + dt.timedelta(days=LOOK_AGAIN_DAYS)
        with self._lock:
            waiting = self._failed_at is not None and now < self._failed_at + RETRY_AFTER
        idea = None
        if usable:
            ignored = self.store.get_json(IGNORED_KEY) or {}
            pick = pick_idea(found['result'], stocks_from(settings), ignored, now.date())
            idea = pick and describe_idea(pick, found['result'])
        return {'idea': idea, 'due': not fresh and not waiting}

    def look(self, settings, budget=None):
        """Search in the background if it is due. Returns whether a search began."""
        if not self.current(settings)['due']:
            return False
        fingerprint = settings_hash(settings)

        def done(result):
            with self._lock:
                self._failed_at = None if result else self.now()
            if result:
                found = {'settings_hash': fingerprint, 'found_on': self.now().date().isoformat(), 'result': result}
                self.store.set_json(FOUND_KEY, found)

        return self.finder.start(settings, budget, done) is None

    def ignore(self, symbol):
        """Don't suggest `symbol` again for IGNORED_DAYS."""
        with self._lock:
            ignored = self.store.get_json(IGNORED_KEY) or {}
            ignored[symbol] = self.now().date().isoformat()
            self.store.set_json(IGNORED_KEY, ignored)
