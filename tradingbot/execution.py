"""
Order execution: turns the engine's decisions into fills.

Both save a fill, its journal entry and what `on_fill` records together (book_fill).
PaperExecutor fills at once in the simulated portfolio. LiveExecutor places real
orders and only counts shares once the brokerage reports them filled. The bot loop uses
either one the same way:

    begin(account_cash)      start of a pass over the stocks
    settle(now) -> [Fill]    what filled since the last call
    reconcile(now) -> [Fill] what the owner sold of the bot's shares without the bot
    blocked(symbol, now)     why this symbol can't be traded right now, or None
    buy(...), sell(...)      -> [Fill]; raise OrderNotPlaced
    close(now) -> [Fill]     the bot is stopping: leave no open orders behind
"""

import datetime as dt
import logging
import uuid
from dataclasses import dataclass
from typing import Protocol

from .broker import LiveTradingDisabled, OrderUnknown
from .market_clock import ET
from .paper import InsufficientFunds

log = logging.getLogger(__name__)

LIVE_BOOK_KEY = 'live_portfolio'

CANCEL_AFTER_SECONDS = 60  # a limit order that hasn't filled by then is priced off an old quote
LOST_ORDER_SECONDS = 180  # how long an unanswered order may take to become visible
RETRY_AFTER_SECONDS = 15 * 60  # wait before trying a symbol again after a rejection
MAX_QUOTE_AGE_SECONDS = 5 * 60  # don't buy on an older quote than this
SHARE_TOLERANCE = 1e-6  # rounding when comparing share counts
SOLD_BY_HAND = 'Sold by hand in Robinhood'  # reason of a sale the bot didn't make
MAX_LIVE_BUYS_PER_DAY = 20  # stops a faulty strategy from churning real money; sells are never capped

DONE_STATES = ('filled', 'cancelled', 'canceled', 'rejected', 'failed', 'voided')
REFUSED_STATES = ('rejected', 'failed', 'voided')


class OrderNotPlaced(Exception):
    """The order wasn't placed; the message says why."""


@dataclass
class Fill:
    side: str  # 'BUY' or 'SELL'
    symbol: str
    shares: float
    price: float
    reason: str
    pnl: float = None
    avg_cost: float = None
    sold_on: dt.date = None  # only for a sale the owner made: the Eastern date of their order


def book_fill(book, mode, side, symbol, shares, price, reason, now, on_fill, already_paid=False, sold_on=None):
    """
    Move the shares and cash in `book`, write the trade to the journal and call on_fill(fill, now)
    in one transaction, so none is ever saved without the others. on_fill may only write to the
    store. The caller holds the book's lock. Returns the Fill; raises InsufficientFunds, ValueError
    or sqlite3.Error with nothing changed.
    """
    pnl = avg_cost = None
    with book.atomic():
        if side == 'BUY':
            book.buy(symbol, shares, price, already_paid)
        else:
            pnl, avg_cost = book.sell(symbol, shares, price)
        book.store.record_trade(now, symbol, side, shares, price, reason, mode, pnl=pnl, avg_cost=avg_cost)
        fill = Fill(side, symbol, shares, price, reason, pnl, avg_cost, sold_on)
        on_fill(fill, now)
    return fill


class OrderConnection(Protocol):
    """
    What a brokerage connection must offer before the bot can trade a real account with it.
    `key` is made by the bot, one per order: the brokerage must refuse to act twice on the same key.
    """

    def problem(self):
        """Why no order can be sent now (not signed in, for example), or None. Makes no network call."""

    def balances(self):
        """{'cash', 'equity'} of the account the orders trade in."""

    def positions(self):
        """{symbol: shares} held in that account. Raises when the list can't be read in full."""

    def traded(self, symbol):
        """
        Every order for `symbol` in that account that bought or sold shares, whoever placed it:
        [{'id', 'side' 'BUY' or 'SELL', 'filled' shares, 'average_price', 'created_at' aware datetime}].
        Raises when the list can't be read in full.
        """

    def place(self, key, side, symbol, shares, limit):
        """
        Send a limit order that is good for today; return its id. Raises OrderRejected when it was
        definitely not placed and OrderUnknown when there was no usable reply.
        """

    def status(self, order_id):
        """{'state', 'filled' shares, 'average_price' or None}, or None if it couldn't be read."""

    def find(self, key):
        """The id of the order with this key, or None if there is none. Raises if the lookup failed."""

    def cancel(self, order_id):
        """Ask for a cancellation. The order may still fill first."""


class PaperExecutor:
    mode = 'PAPER'

    def __init__(self, book, lock, on_fill=lambda fill, now: None):
        self.book = book
        self.lock = lock
        self.on_fill = on_fill

    def begin(self, account_cash):
        pass

    def available_cash(self):
        with self.lock:
            return self.book.cash

    def blocked(self, symbol, now):
        return None

    def settle(self, now):
        return []

    def reconcile(self, now):
        return []

    def close(self, now):
        return []

    def buy(self, symbol, shares, limit, reason, now):
        try:
            with self.lock:
                return [book_fill(self.book, self.mode, 'BUY', symbol, shares, limit, reason, now, self.on_fill)]
        except InsufficientFunds as e:
            raise OrderNotPlaced(f'Not enough paper cash: {e}') from e

    def sell(self, symbol, shares, limit, reason, now):
        with self.lock:
            return [book_fill(self.book, self.mode, 'SELL', symbol, shares, limit, reason, now, self.on_fill)]


class LiveExecutor:
    """
    Args:
        broker: where quotes come from
        connection: an OrderConnection, where orders go
        is_live: checked before every order; False refuses it
        book: PaperPortfolio(store, key=LIVE_BOOK_KEY), the bot's share of the account
        lock: guards `book` (the web app reads it)
        on_problem: called with a message the user should see
        on_event: called with (kind, detail) for the activity record
        on_fill: see book_fill

    An order is saved in the book before it is sent, so after a crash or a lost reply the
    bot looks it up instead of sending it twice.
    """

    mode = 'LIVE'

    def __init__(
        self,
        broker,
        connection,
        is_live,
        book,
        lock,
        on_problem=lambda message: None,
        on_event=lambda kind, detail: None,
        on_fill=lambda fill, now: None,
    ):
        self.broker = broker
        self.connection = connection
        self.is_live = is_live
        self.book = book
        self.lock = lock
        self.on_problem = on_problem
        self.on_event = on_event
        self.on_fill = on_fill
        self.account_cash = 0.0
        self.unchecked = set()  # symbols whose open order couldn't be read last time
        self.retry_at = {}  # symbol -> when it may be traded again after a rejection
        self.reported_holdings = None  # the last holdings problem the user was told about
        self.unexplained = {}  # symbol -> missing shares already logged as unexplained, None before that

    def begin(self, account_cash):
        self.account_cash = account_cash

    def available_cash(self):
        """What the bot may still spend: within the user's limit, the real cash and open buys."""
        with self.lock:
            open_buys = sum((o['shares'] - o['filled']) * o['limit'] for o in self.book.orders if o['side'] == 'BUY')
            return min(self.book.cash, self.account_cash) - open_buys

    def blocked(self, symbol, now):
        with self.lock:
            if any(o['symbol'] == symbol for o in self.book.orders):
                return 'Waiting for an open order'
        retry_at = self.retry_at.get(symbol)
        if retry_at and now < retry_at:
            return f'Last order was rejected; trying again after {retry_at:%H:%M} ET'
        return None

    # ---------------- placing ----------------
    def _check_certain(self, symbol, now):
        """New positions need a clear picture: every order accounted for and a fresh quote."""
        with self.lock:
            unknown = self.unchecked | {o['symbol'] for o in self.book.orders if o['id'] is None}
        if unknown:
            raise OrderNotPlaced(f'Waiting to learn what happened to the order for {", ".join(sorted(unknown))}')
        quote = self.broker.quote(symbol)
        if quote.get('trading_halted'):
            raise OrderNotPlaced(f'Trading in {symbol} is halted')
        updated = quote.get('updated_at')
        if not updated:
            raise OrderNotPlaced(f'No current quote for {symbol}')
        age = (now - dt.datetime.fromisoformat(updated.replace('Z', '+00:00'))).total_seconds()
        if age > MAX_QUOTE_AGE_SECONDS:
            raise OrderNotPlaced(f'The latest {symbol} quote is {age / 60:.0f} minutes old')
        self._check_holdings(symbol)

    def _check_holdings(self, symbol):
        """
        Compare the book with the brokerage before every buy, so also after a restart or a lost
        connection. Missing shares stop every new position. Extra shares may be the user's own, but
        in `symbol` they could also be a fill the bot never heard of, so they stop buying more of it.
        The trades made in `symbol` so far are saved, so reconcile() can tell later ones apart.
        """
        try:
            actual = self.connection.positions()
        except Exception as e:
            self._holdings_problem(f"The bot's holdings could not be compared with the brokerage: {e}")
        problem = self._holdings_difference(actual, symbol)
        if problem:
            self._holdings_problem(problem)
        try:
            counted = _progress(self.connection.traded(symbol))
        except Exception as e:
            self._holdings_problem(f"The bot's holdings could not be compared with the brokerage: {e}")
        with self.lock:
            self.book.counted[symbol] = {**self.book.counted.get(symbol, {}), **counted}
            self.book.save()
        self.reported_holdings = None

    def _holdings_difference(self, actual, symbol):
        """
        What doesn't match, or None. Shares in open orders may or may not have traded already, but a
        sale never accounts for shares that were missing before it was placed.
        """
        with self.lock:
            booked = {s: p['shares'] for s, p in self.book.positions.items()}
            open_shares = {'BUY': {}, 'SELL': {}}
            for order in self.book.orders:
                if order.get('already_short'):
                    continue
                waiting = open_shares[order['side']]
                waiting[order['symbol']] = waiting.get(order['symbol'], 0) + order['shares'] - order['filled']
        for held, shares in sorted(booked.items()):
            if actual.get(held, 0) < shares - open_shares['SELL'].get(held, 0) - SHARE_TOLERANCE:
                return (
                    f"The bot's records say {shares:g} {held}, but the brokerage shows {actual.get(held, 0):g}. "
                    'No new positions until they match.'
                )
        expected = booked.get(symbol, 0) + open_shares['BUY'].get(symbol, 0)
        if actual.get(symbol, 0) > expected + SHARE_TOLERANCE:
            return (
                f"The brokerage shows {actual[symbol]:g} {symbol}, but the bot's records say {expected:g}. "
                f'The bot buys no {symbol} until they match.'
            )
        return None

    def _holdings_problem(self, message):
        """Refuse the buy. The user is told once, not at every try."""
        if message != self.reported_holdings:
            self.reported_holdings = message
            self.on_problem(message)
        raise OrderNotPlaced(message)

    def buy(self, symbol, shares, limit, reason, now):
        if shares != int(shares):  # also when the settings file was edited by hand while the bot ran
            raise OrderNotPlaced('Fractional shares are for paper trading only')
        self._check_certain(symbol, now)
        with self.lock:
            if self.book.buys_on(now.date()) >= MAX_LIVE_BUYS_PER_DAY:
                raise OrderNotPlaced(f'Already placed {MAX_LIVE_BUYS_PER_DAY} buy orders today')
            self.book.count_buy(now.date())
        return self._place('BUY', symbol, shares, limit, reason, now)

    def sell(self, symbol, shares, limit, reason, now):
        return self._place('SELL', symbol, shares, limit, reason, now)

    def _place(self, side, symbol, shares, limit, reason, now):
        if not self.is_live():
            raise LiveTradingDisabled('The bot is trading on paper, so real orders are refused')
        order = {
            'key': str(uuid.uuid4()),
            'id': None,
            'side': side,
            'symbol': symbol,
            'shares': shares,
            'limit': limit,
            'reason': reason,
            'placed_at': now.isoformat(),
            'filled': 0.0,
            'cost': 0.0,
            'already_short': side == 'SELL' and symbol in self.unexplained,
        }
        with self.lock:
            self.book.orders.append(order)
            self.book.save()
        self.on_event('order', f'{side} {shares:g} {symbol} at ${limit} or better ({reason})')
        try:
            order_id = self.connection.place(order['key'], side, symbol, shares, limit)
        except OrderUnknown as e:
            log.warning(f'{e}. Looking it up instead of sending it again.')
            return []
        except Exception as e:
            self._remove(order)
            self._refused(order, e, now)
            raise OrderNotPlaced(f'Order not placed: {e}') from e
        with self.lock:
            order['id'] = order_id
            self.book.save()
        log.info(f'{side} order sent: {shares:g} {symbol} at ${limit} or better')
        return []

    def _remove(self, order):
        with self.lock:
            self.book.orders.remove(order)
            self.book.save()

    def _refused(self, order, why, now):
        self.retry_at[order['symbol']] = now + dt.timedelta(seconds=RETRY_AFTER_SECONDS)
        self.on_event('refused', f'{order["side"]} {order["symbol"]}: {why}')
        self.on_problem(f'The brokerage did not accept the order to {order["side"]} {order["symbol"]}: {why}')

    # ---------------- following up ----------------
    def settle(self, now, cancel_after=CANCEL_AFTER_SECONDS):
        fills = []
        self.unchecked = set()
        for order in list(self.book.orders):
            try:
                fill = self._settle_one(order, now, cancel_after)
            except Exception as e:
                log.warning(f'Could not check the {order["symbol"]} order, trying again soon: {e}')
                self.unchecked.add(order['symbol'])
                continue
            if fill:
                fills.append(fill)
        return fills

    def close(self, now):
        """Cancel whatever is still open. Orders that can't be checked stay in the book for next time."""
        fills = self.settle(now, cancel_after=0)
        return fills + self.settle(now, cancel_after=0)

    def _settle_one(self, order, now, cancel_after):
        age = (now - dt.datetime.fromisoformat(order['placed_at'])).total_seconds()
        if order['id'] is None and not self._find(order, age):
            return None
        status = self.connection.status(order['id'])
        if status is None:
            if age >= cancel_after:
                self._cancel(order)  # it may still be open, and a cancellation never adds risk
            raise RuntimeError('no answer from the brokerage')
        fill = self._apply(order, status, now)
        complete = status['state'] != 'filled' or order['filled'] >= order['shares']
        caught_up = order['filled'] >= status['filled']
        if status['state'] in DONE_STATES and complete and caught_up:
            self._remove(order)
            if status['state'] in REFUSED_STATES:
                self._refused(order, status['state'], now)
            elif status['state'] != 'filled':
                self._record_cancelled(order)
        elif status['state'] not in DONE_STATES and age >= cancel_after:
            self._cancel(order)
        return fill

    def _cancel(self, order):
        """
        Ask for a cancellation. Never raises: a fill found just before must still be reported. The order
        stays in the book until the brokerage reports its final state, so a failed request is repeated.
        """
        try:
            self.connection.cancel(order['id'])
        except Exception as e:
            log.warning(f'Could not cancel the {order["symbol"]} order, trying again soon: {e}')
            self.unchecked.add(order['symbol'])

    def _record_cancelled(self, order):
        """Only once the brokerage confirms it. The order is over, so a failed record changes nothing."""
        detail = f'{order["side"]} {order["symbol"]}: {order["filled"]:g} of {order["shares"]:g} shares filled'
        try:
            self.on_event('cancel', detail)
        except Exception as e:
            log.warning(f'Could not record the cancelled order ({detail}): {e}')

    # ---------------- sales the owner made ----------------
    def reconcile(self, now):
        """
        Book what the owner sold of the bot's shares in the brokerage's own app. Two answers must agree:
        the account holds fewer shares than the book, and orders the bot didn't place sold exactly that
        many. Anything else (an old list, a transfer, a split, a failed read) changes nothing, and
        _check_holdings() keeps refusing new positions. Sends no orders and never raises.
        """
        with self.lock:
            waiting = {o['symbol'] for o in self.book.orders}  # these may be filling right now
            booked = {s: p['shares'] for s, p in self.book.positions.items() if s not in waiting}
        if not booked:
            return []
        try:
            actual = self.connection.positions()
        except Exception as e:
            log.warning(f'Could not compare the holdings with the brokerage, trying again soon: {e}')
            return []
        fills = []
        for symbol, shares in sorted(booked.items()):
            missing = shares - actual.get(symbol, 0)
            if missing <= SHARE_TOLERANCE:
                self.unexplained.pop(symbol, None)
                continue
            self.unexplained.setdefault(symbol, None)
            try:
                fill = self._book_hand_sale(symbol, missing, now)
            except Exception as e:
                log.warning(f'Could not find out why {missing:g} {symbol} are missing, trying again soon: {e}')
                continue
            if fill:
                fills.append(fill)
        return fills

    def _book_hand_sale(self, symbol, missing, now):
        """The Fill for `missing` shares at the price they were sold for, or None if no sale explains them."""
        orders = self.connection.traded(symbol)
        with self.lock:
            counted = self.book.counted.get(symbol)
        sales, net = [], 0.0
        for order in orders if counted is not None else []:
            shares, cost = counted.get(order['id'], (0.0, 0.0))
            new = order['filled'] - shares
            if new > SHARE_TOLERANCE and order['side'] == 'SELL':
                sales.append((new, order['filled'] * order['average_price'] - cost, order['created_at']))
            net += new if order['side'] == 'SELL' else -new
        price = sum(s[1] for s in sales) / sum(s[0] for s in sales) if sales else 0
        if price <= 0 or abs(net - missing) > SHARE_TOLERANCE:
            if self.unexplained.get(symbol) != missing:
                self.unexplained[symbol] = missing
                log.warning(f'{missing:g} {symbol} are missing at the brokerage and no sale explains them')
            return None
        # The earliest order: one from the day of the purchase makes this a day trade
        sold_on = min(s[2] for s in sales).astimezone(ET).date()
        with self.lock, self.book.atomic():
            self.book.counted[symbol] = {**counted, **_progress(orders)}
            self.on_event('reconciled', f'{missing:g} {symbol} at ${price:,.2f}')
            fill = book_fill(
                self.book, self.mode, 'SELL', symbol, missing, price, SOLD_BY_HAND, now, self.on_fill, sold_on=sold_on
            )
        self.unexplained.pop(symbol, None)
        return fill

    def _find(self, order, age):
        """An order whose reply was lost: adopt it if the brokerage has it, forget it if it never arrived."""
        order_id = self.connection.find(order['key'])
        if order_id:
            with self.lock:
                order['id'] = order_id
                self.book.save()
            return True
        if age >= LOST_ORDER_SECONDS:
            log.warning(f'The {order["side"]} order for {order["symbol"]} never reached the brokerage')
            self._remove(order)
        return False

    def _apply(self, order, status, now):
        """Book and journal the shares filled since the last look, at the price they really cost."""
        new = status['filled'] - order['filled']
        if new <= 0 or status['average_price'] is None:
            return None
        cost = status['filled'] * status['average_price']
        price = (cost - order['cost']) / new
        # The order's progress is saved with the position and the trade, so after a crash or a failed
        # write the fill is still to be booked, exactly once
        with self.lock, self.book.atomic():
            order['filled'], order['cost'] = status['filled'], cost
            # So reconcile() never takes the bot's own order for one the owner placed
            if order['symbol'] in self.book.counted:  # always, unless the position is older than this record
                self.book.counted[order['symbol']][order['id']] = [status['filled'], cost]
            return book_fill(
                self.book,
                self.mode,
                order['side'],
                order['symbol'],
                new,
                price,
                order['reason'],
                now,
                self.on_fill,
                already_paid=True,
            )


def _progress(orders):
    """{order id: [shares, dollars]} traded so far, from OrderConnection.traded()."""
    return {o['id']: [o['filled'], o['filled'] * o['average_price']] for o in orders}
