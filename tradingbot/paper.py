"""
Paper portfolio: simulated cash and positions, saved in the Store.

In PAPER mode the bot trades against this instead of the real account, so the
journal and performance pages show what the strategy *would* have done.
Fills are assumed at the limit price.
"""

import datetime as dt


class InsufficientFunds(Exception):
    pass


class PaperPortfolio:
    KEY = 'paper_portfolio'

    def __init__(self, store):
        self.store = store
        self._state = store.get_json(self.KEY) or {}

    # ---------------- state ----------------
    @property
    def initialized(self):
        return 'cash' in self._state

    def _save(self):
        self.store.set_json(self.KEY, self._state)

    def start(self, starting_cash, now=None):
        now = now or dt.datetime.now(dt.timezone.utc)
        self._state = {
            'cash': float(starting_cash),
            'starting_cash': float(starting_cash),
            'started_at': now.isoformat(timespec='seconds'),
            'positions': {},
        }
        self._save()

    def reset(self, starting_cash, now=None):
        self.store.reset_paper_history()
        self.start(starting_cash, now)

    @property
    def cash(self):
        return self._state.get('cash', 0.0)

    @property
    def starting_cash(self):
        return self._state.get('starting_cash', 0.0)

    @property
    def positions(self):
        return self._state.get('positions', {})

    def shares(self, symbol):
        return self.positions.get(symbol, {}).get('shares', 0.0)

    def avg_cost(self, symbol):
        return self.positions.get(symbol, {}).get('avg_cost', 0.0)

    def equity(self, prices):
        """Cash plus positions at `prices` (falls back to avg cost if a price is missing)."""
        value = self.cash
        for symbol, pos in self.positions.items():
            value += pos['shares'] * (prices.get(symbol) or pos['avg_cost'])
        return value

    # ---------------- trading ----------------
    def buy(self, symbol, shares, price):
        cost = shares * price
        if cost > self.cash + 1e-9:
            raise InsufficientFunds(f'Paper cash ${self.cash:,.2f} < ${cost:,.2f}')
        pos = self.positions.setdefault(symbol, {'shares': 0.0, 'avg_cost': 0.0})
        total = pos['shares'] + shares
        pos['avg_cost'] = (pos['shares'] * pos['avg_cost'] + cost) / total
        pos['shares'] = total
        self._state['cash'] = self.cash - cost
        self._save()

    def sell(self, symbol, shares, price):
        """Returns (realized P/L, average cost of the shares sold)."""
        pos = self.positions.get(symbol)
        if not pos or shares > pos['shares'] + 1e-9:
            raise ValueError(f"Paper portfolio holds {self.shares(symbol)} {symbol}, can't sell {shares}")
        avg = pos['avg_cost']
        pnl = (price - avg) * shares
        pos['shares'] -= shares
        if pos['shares'] <= 1e-9:
            del self.positions[symbol]
        self._state['cash'] = self.cash + shares * price
        self._save()
        return round(pnl, 2), avg

    def summary(self, prices):
        equity = self.equity(prices)
        start = self.starting_cash or 0
        return {
            'initialized': self.initialized,
            'cash': round(self.cash, 2),
            'equity': round(equity, 2),
            'starting_cash': start,
            'started_at': self._state.get('started_at'),
            'pnl': round(equity - start, 2) if start else 0,
            'return_pct': (equity / start - 1) if start else 0,
            'positions': {
                s: {**p, 'price': prices.get(s), 'value': round(p['shares'] * (prices.get(s) or p['avg_cost']), 2)}
                for s, p in self.positions.items()
            },
        }
