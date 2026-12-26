"""A small simulated brokerage: robin_stocks' reads plus an OrderConnection. Never contacts the network."""

import datetime as dt
import uuid

from tradingbot.broker import OrderRejected, OrderUnknown


class FakeRobinhood:
    """
    Orders wait as 'confirmed' until fill() is called. Set `next_order` to change how the next
    order is answered: 'accept', 'reject', 'lost' (placed, but the reply never arrives) or
    'dropped' (never arrived, and no reply).
    """

    def __init__(self, cash=50_000.0, equity=50_000.0, prices=None, held=None):
        self.cash, self.equity = cash, equity
        self.prices = prices or {}
        self.held = held or {}
        self.placed = []
        self.outside = {}
        self.next_order = 'accept'
        self.lookups_fail = False
        self.quote_age_seconds = 0
        self.now = lambda: dt.datetime.now(dt.timezone.utc)  # when quotes are stamped
        self.halted_symbols = set()
        self.account = self.stocks = self.options = self

    # account
    def build_user_profile(self):
        return {'cash': str(self.cash), 'equity': str(self.equity)}

    def build_holdings(self):
        return {
            s: {'quantity': str(q), 'average_buy_price': '1', 'equity': '1', 'percent_change': '0'}
            for s, q in self.held.items()
        }

    # stocks
    def get_latest_price(self, symbols):
        return [str(self.prices.get(s, 0)) for s in symbols]

    def get_stock_quote_by_symbol(self, symbol):
        updated = self.now() - dt.timedelta(seconds=self.quote_age_seconds)
        return {
            'last_trade_price': str(self.prices.get(symbol, 0)),
            'updated_at': updated.astimezone(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
            'trading_halted': symbol in self.halted_symbols,
        }

    # order connection (tradingbot.execution.OrderConnection)
    def problem(self):
        return None

    def balances(self):
        return {'cash': self.cash, 'equity': self.equity}

    def positions(self):
        """What the orders filled so far leave, plus `outside`: changes without an order, like a transfer."""
        if self.lookups_fail:
            raise ConnectionError('positions failed')
        held = dict(self.outside)
        for order in self.placed:
            change = order['filled'] if order['side'] == 'BUY' else -order['filled']
            held[order['symbol']] = held.get(order['symbol'], 0) + change
        return held

    def traded(self, symbol):
        if self.lookups_fail:
            raise ConnectionError('orders failed')
        return [
            {
                'id': o['id'],
                'side': o['side'],
                'filled': o['filled'],
                'average_price': o['average_price'],
                'created_at': dt.datetime.fromisoformat(o['created_at']),
            }
            for o in self.placed
            if o['symbol'] == symbol and o['filled']
        ]

    def trade_by_hand(self, side, symbol, shares, price, filled=None):
        """An order the owner placed in the Robinhood app, filled at once unless `filled` says less."""
        order = {
            'id': str(uuid.uuid4()),
            'key': None,
            'side': side,
            'symbol': symbol,
            'quantity': shares,
            'price': price,
            'created_at': self.now().isoformat(),
        }
        self.placed.append(order)
        self.fill(order, shares if filled is None else filled, price)
        return order

    def place(self, key, side, symbol, shares, limit):
        assert key not in [o['key'] for o in self.placed], 'the same order was sent twice'
        answer, self.next_order = self.next_order, 'accept'
        if answer == 'reject':
            raise OrderRejected('Not enough buying power.')
        if answer != 'dropped':
            order = {
                'id': str(uuid.uuid4()),
                'key': key,
                'side': side,
                'symbol': symbol,
                'quantity': shares,
                'price': limit,
                'state': 'confirmed',
                'filled': 0.0,
                'average_price': None,
                'created_at': self.now().isoformat(),
            }
            self.placed.append(order)
        if answer != 'accept':
            raise OrderUnknown(f'No reply to the order for {symbol}')
        return order['id']

    def status(self, order_id):
        if self.lookups_fail:
            return None
        order = next(o for o in self.placed if o['id'] == order_id)
        return {k: order[k] for k in ('state', 'filled', 'average_price')}

    def find(self, key):
        if self.lookups_fail:
            raise ConnectionError('lookup failed')
        return next((o['id'] for o in self.placed if o['key'] == key), None)

    def cancel(self, order_id):
        for order in self.placed:
            if order['id'] == order_id and order['state'] not in ('filled', 'rejected'):
                order['state'] = 'cancelled'

    def fill(self, order=None, shares=None, price=None):
        """Fill the newest order, fully or up to `shares` in total."""
        order = order or self.placed[-1]
        total = order['quantity']
        done = total if shares is None else shares
        order['filled'] = float(done)
        order['average_price'] = price or order['price']
        order['state'] = 'filled' if done >= total else 'partially_filled'
