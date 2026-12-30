"""
The bot's own books: cash and positions, saved in the Store.

In PAPER mode the bot trades against this instead of the real account, so the
journal and performance pages show what the strategy *would* have done.
Fills are assumed at the limit price.

In LIVE mode a second book (its own `key`) records only what the bot bought in the
real account, so it never sells shares the user bought themselves.
"""

import copy
import datetime as dt
from contextlib import contextmanager


class InsufficientFunds(Exception):
    pass


class PaperPortfolio:
    KEY = 'paper_portfolio'

    def __init__(self, store, key=KEY):
        self.store = store
        self.key = key
        self._state = store.get_json(key) or {}

    # ---------------- state ----------------
    @property
    def initialized(self):
        return 'cash' in self._state

    @contextmanager
    def atomic(self):
        """
        Save the changes made to this book inside the block together with everything else written
        to the store there. If any of it fails, none is saved and the book is as it was before,
        so what the running bot believes always matches the database.
        """
        before = copy.deepcopy(self._state)
        orders = list(self._state.get('orders', []))
        try:
            with self.store.transaction():
                yield
        except BaseException:
            for order, saved in zip(orders, before.get('orders', [])):
                order.update(saved)  # callers hold on to these dicts, so restore them in place
            if 'orders' in before:
                before['orders'] = orders
            self._state = before
            raise

    def _save(self):
        self.store.set_json(self.key, self._state)

    def start(self, starting_cash, now=None):
        now = now or dt.datetime.now(dt.timezone.utc)
        self._state = {
            'cash': float(starting_cash),
            'starting_cash': float(starting_cash),
            'started_at': now.isoformat(timespec='seconds'),
            'positions': {},
        }
        self._save()

    def set_allocation(self, amount, now=None):
        """Change how much money this book may use, keeping its positions and results."""
        if not self.initialized:
            self.start(amount, now)
            return
        self._state['cash'] = self.cash + float(amount) - self.starting_cash
        self._state['starting_cash'] = float(amount)
        self._save()

    def reset(self, starting_cash, now=None):
        with self.atomic():
            self.store.reset_paper_history()
            self.start(starting_cash, now)

    @property
    def cash(self):
        return self._state.get('cash', 0.0)

    @property
    def starting_cash(self):
        return self._state.get('starting_cash', 0.0)

    @property
    def started_at(self):
        """When this portfolio began, or None. A reset begins a new one."""
        return self._state.get('started_at')

    @property
    def positions(self):
        return self._state.get('positions', {})

    @property
    def orders(self):
        """Real orders without a final outcome yet (LIVE only). Call save() after changing one."""
        return self._state.setdefault('orders', [])

    @property
    def counted(self):
        """
        {symbol: {order id: [shares, dollars]}}: how much of each order for that stock, the owner's own
        included, this book already accounts for (LIVE only). Call save() after changing it.
        """
        return self._state.setdefault('counted', {})

    def save(self):
        self._save()

    def count_buy(self, day):
        """Count a buy order placed on `day`."""
        self._state['buys'] = {'day': day.isoformat(), 'count': self.buys_on(day) + 1}
        self._save()

    def buys_on(self, day):
        buys = self._state.get('buys') or {}
        return buys.get('count', 0) if buys.get('day') == day.isoformat() else 0

    def shares(self, symbol):
        return self.positions.get(symbol, {}).get('shares', 0.0)

    def avg_cost(self, symbol):
        return self.positions.get(symbol, {}).get('avg_cost', 0.0)

    def full_shares(self, symbol):
        """Shares held right after the last buy: how large the position was before any partial sale."""
        return max(self.shares(symbol), self.positions.get(symbol, {}).get('full', 0.0))

    def equity(self, prices):
        """Cash plus positions at `prices` (falls back to avg cost if a price is missing)."""
        value = self.cash
        for symbol, pos in self.positions.items():
            value += pos['shares'] * (prices.get(symbol) or pos['avg_cost'])
        return value

    # ---------------- trading ----------------
    def buy(self, symbol, shares, price, already_paid=False):
        """`already_paid`: record a fill that has happened in the real account, whatever the cash says."""
        cost = shares * price
        if not already_paid and cost > self.cash + 1e-9:
            raise InsufficientFunds(f'Paper cash ${self.cash:,.2f} < ${cost:,.2f}')
        pos = self.positions.setdefault(symbol, {'shares': 0.0, 'avg_cost': 0.0})
        total = pos['shares'] + shares
        pos['avg_cost'] = (pos['shares'] * pos['avg_cost'] + cost) / total
        pos['shares'] = total
        pos.pop('full', None)
        self._state['cash'] = self.cash - cost
        self._save()

    def sell(self, symbol, shares, price):
        """Returns (realized P/L, average cost of the shares sold)."""
        pos = self.positions.get(symbol)
        if not pos or shares > pos['shares'] + 1e-9:
            raise ValueError(f"Paper portfolio holds {self.shares(symbol)} {symbol}, can't sell {shares}")
        avg = pos['avg_cost']
        pnl = (price - avg) * shares
        pos.setdefault('full', pos['shares'])  # what a partial sale took it down from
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
            'started_at': self.started_at,
            'pnl': round(equity - start, 2) if start else 0,
            'return_pct': (equity / start - 1) if start else 0,
            'positions': {
                s: {**p, 'price': prices.get(s), 'value': round(p['shares'] * (prices.get(s) or p['avg_cost']), 2)}
                for s, p in self.positions.items()
            },
        }
