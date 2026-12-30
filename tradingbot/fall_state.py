"""
The pause on new buys once the portfolio has fallen as far as the owner accepts.

What it needs is saved, so it holds across restarts, settings saves and preset changes: the best
profit so far, and since when buying is paused. Paper and live are kept apart. Only resume() ends
a pause; a recovery or a higher limit does not.
"""

from .risk import fall_from_best


class FallState:
    """
    Args:
        store: tradingbot.storage.Store
        mode: 'PAPER' or 'LIVE'
        book: the tradingbot.paper.PaperPortfolio of that mode

    Callers hold one lock around every call: the bot thread and web requests both write.
    """

    def __init__(self, store, mode, book):
        self.store = store
        self.mode = mode
        self.book = book
        self.key = f'fall:{mode}'

    def _load(self):
        """What was saved for this portfolio, or {}. A reset portfolio starts afresh."""
        state = self.store.get_json(self.key) or {}
        return state if state.get('started_at') == self.book.started_at else {}

    def _save(self, best_profit, paused):
        self.store.set_json(
            self.key, {'started_at': self.book.started_at, 'best_profit': best_profit, 'paused': paused}
        )

    def _best_before(self):
        """The best profit in the saved equity history, for a portfolio older than this rule. None = no history."""
        if self.mode != 'PAPER':  # the money a live book may use can have changed since
            return None
        values = [row['equity'] for row in self.store.equity_curve(self.mode)]  # a reset empties it
        return max(values) - self.book.starting_cash if values else None

    @property
    def paused(self):
        """{'at', 'reason'} while new buys are paused, or None."""
        return self._load().get('paused')

    def check(self, equity, limit, now):
        """
        Compare the portfolio with its highest value, and start a pause at the limit.

        Args:
            equity: what the portfolio is worth now
            limit: the largest fall the owner accepts, 0.2 = 20%

        Returns:
            (the pause in force or None, whether it started just now)
        """
        state = self._load()
        if state.get('paused'):
            return state['paused'], False
        profit = equity - self.book.starting_cash
        best = state.get('best_profit') if state else self._best_before()
        best = profit if best is None else max(best, profit)
        fall = fall_from_best(profit, best, self.book.starting_cash)
        paused = None
        if fall >= limit:
            highest = self.book.starting_cash + best
            paused = {
                'at': now.isoformat(timespec='seconds'),
                'reason': f'The portfolio is worth ${equity:,.2f}, {fall:.1%} below its highest value of '
                f'${highest:,.2f}. The largest fall you accept is {limit:.0%}.',
            }
        if paused or state.get('best_profit') != best:
            self._save(best, paused)
        return paused, bool(paused)

    def resume(self):
        """End a pause and measure the next fall from the value at the next check. Returns False if there was none."""
        if not self.paused:
            return False
        self._save(None, None)
        return True
