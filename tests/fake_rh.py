"""A stand-in for robin_stocks.robinhood that behaves like a small brokerage. Never contacts the network."""

import datetime as dt
import uuid

INSTRUMENT_URL = 'https://broker.test/instruments/{}/'


class FakeRobinhood:
    """
    Orders wait as 'confirmed' until fill() is called. Set `next_order` to change how the next
    order is answered: 'accept', 'reject', 'lost' (placed, but the reply never arrives) or
    'dropped' (never reached Robinhood, and no reply).
    """

    def __init__(self, cash=50_000.0, equity=50_000.0, prices=None, held=None):
        self.cash, self.equity = cash, equity
        self.prices = prices or {}
        self.held = held or {}
        self.placed = []
        self.next_order = 'accept'
        self.lookups_fail = False
        self.quote_age_seconds = 0
        self.halted_symbols = set()
        self.account = self.stocks = self.orders = self.options = self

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
        updated = dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=self.quote_age_seconds)
        return {
            'last_trade_price': str(self.prices.get(symbol, 0)),
            'updated_at': updated.strftime('%Y-%m-%dT%H:%M:%SZ'),
            'trading_halted': symbol in self.halted_symbols,
        }

    def get_instruments_by_symbols(self, symbol, info=None):
        return [INSTRUMENT_URL.format(symbol)]

    # orders
    def _order(self, side, symbol, quantity, limit, time_in_force):
        answer, self.next_order = self.next_order, 'accept'
        if answer == 'reject':
            return {'non_field_errors': ['Not enough buying power.']}
        if answer == 'dropped':
            return None
        order = {
            'id': str(uuid.uuid4()),
            'symbol': symbol,
            'instrument': INSTRUMENT_URL.format(symbol),
            'side': side,
            'quantity': f'{quantity:.8f}',
            'price': f'{limit:.8f}',
            'time_in_force': time_in_force,
            'state': 'confirmed',
            'cumulative_quantity': '0.00000000',
            'average_price': None,
            'created_at': dt.datetime.now(dt.timezone.utc).isoformat().replace('+00:00', 'Z'),
        }
        self.placed.append(order)
        return None if answer == 'lost' else dict(order)

    def order_buy_limit(self, symbol, quantity, limitPrice, timeInForce='gtc'):
        return self._order('buy', symbol, quantity, limitPrice, timeInForce)

    def order_sell_limit(self, symbol, quantity, limitPrice, timeInForce='gtc'):
        return self._order('sell', symbol, quantity, limitPrice, timeInForce)

    def get_stock_order_info(self, order_id):
        if self.lookups_fail:
            return None
        return next(dict(o) for o in self.placed if o['id'] == order_id)

    def get_all_stock_orders(self, start_date=None):
        return [None] if self.lookups_fail else [dict(o) for o in self.placed]

    def cancel_stock_order(self, order_id):
        for order in self.placed:
            if order['id'] == order_id and order['state'] not in ('filled', 'rejected'):
                order['state'] = 'cancelled'
        return {}

    def fill(self, order=None, shares=None, price=None):
        """Fill the newest order, fully or up to `shares` in total."""
        order = order or self.placed[-1]
        total = float(order['quantity'])
        done = total if shares is None else shares
        order['cumulative_quantity'] = str(done)
        order['average_price'] = str(price or float(order['price']))
        order['state'] = 'filled' if done >= total else 'partially_filled'
