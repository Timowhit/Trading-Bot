"""Order execution: simulated fills on paper, and real orders tracked until Robinhood reports the outcome."""

import datetime as dt
import sqlite3
import threading

import pytest
from fake_rh import FakeRobinhood

from tradingbot.broker import LiveTradingDisabled, RobinhoodBroker
from tradingbot.execution import (
    CANCEL_AFTER_SECONDS,
    LIVE_BOOK_KEY,
    LOST_ORDER_SECONDS,
    MAX_LIVE_BUYS_PER_DAY,
    MAX_QUOTE_AGE_SECONDS,
    LiveExecutor,
    OrderNotPlaced,
    PaperExecutor,
)
from tradingbot.market_clock import ET
from tradingbot.paper import PaperPortfolio
from tradingbot.storage import Store

NOW = dt.datetime.now(ET)


def later(seconds):
    return NOW + dt.timedelta(seconds=seconds)


@pytest.fixture
def store(tmp_path):
    return Store(str(tmp_path / 'db.sqlite3'))


@pytest.fixture
def rh():
    rh = FakeRobinhood()
    rh.now = lambda: NOW  # one clock for quotes and orders, however long the run takes
    return rh


@pytest.fixture
def live(store, rh):
    book = PaperPortfolio(store, key=LIVE_BOOK_KEY)
    book.start(1_000, NOW)
    problems = []
    ex = LiveExecutor(RobinhoodBroker(rh), rh, lambda: True, book, threading.Lock(), on_problem=problems.append)
    ex.problems = problems
    ex.begin(account_cash=50_000)
    return ex


# ---------------- where real orders may go ----------------
def test_the_robin_stocks_connection_never_places_orders(rh):
    broker = RobinhoodBroker(rh)
    for order in (broker.buy_limit, broker.sell_limit):
        with pytest.raises(LiveTradingDisabled):
            order('AAA', 1, 10.0)


def test_live_executor_refuses_orders_once_the_mode_is_not_live(live, rh):
    live.is_live = lambda: False
    with pytest.raises(LiveTradingDisabled):
        live.buy('AAA', 1, 10.0, 'dip', NOW)
    assert rh.placed == [] and live.book.orders == []


def test_every_order_has_its_own_key_saved_before_it_is_sent(live, rh, store):
    saved = []
    place = rh.place

    def look_then_place(key, *args):
        saved.append((key, PaperPortfolio(store, key=LIVE_BOOK_KEY).orders[-1]['key']))
        return place(key, *args)

    rh.place = look_then_place
    live.buy('AAA', 1, 10.0, 'dip', NOW)
    live.buy('BBB', 1, 10.0, 'dip', NOW)
    assert all(sent == stored for sent, stored in saved) and len({sent for sent, _ in saved}) == 2


def test_account_without_equity_is_an_error_not_an_empty_account(rh):
    rh.build_user_profile = lambda: {'dividend_total': 0}  # what robin_stocks returns for an expired session
    with pytest.raises(RuntimeError):
        RobinhoodBroker(rh).account()


# ---------------- paper ----------------
def test_paper_orders_fill_at_once(store):
    book = PaperPortfolio(store)
    book.start(1_000, NOW)
    ex = PaperExecutor(book, threading.Lock())
    [buy] = ex.buy('AAA', 5, 100.0, 'dip', NOW)
    assert (buy.side, buy.shares, buy.price, buy.pnl) == ('BUY', 5, 100.0, None)
    assert ex.available_cash() == 500
    [sell] = ex.sell('AAA', 5, 110.0, 'peak', NOW)
    assert (sell.side, sell.pnl, sell.avg_cost) == ('SELL', 50.0, 100.0)
    with pytest.raises(OrderNotPlaced):
        ex.buy('AAA', 500, 100.0, 'too big', NOW)


# ---------------- live ----------------
def test_live_buy_only_counts_once_robinhood_fills_it(live, rh):
    assert live.buy('AAA', 5, 100.0, 'dip', NOW) == []
    assert live.book.shares('AAA') == 0
    assert live.blocked('AAA', NOW) and not live.blocked('BBB', NOW)
    assert live.available_cash() == 500  # the open order's cost is set aside
    assert live.settle(later(5)) == []
    rh.fill(price=99.5)
    [fill] = live.settle(later(10))
    assert (fill.side, fill.shares, fill.price, fill.reason) == ('BUY', 5, 99.5, 'dip')
    assert live.book.shares('AAA') == 5 and live.book.cash == pytest.approx(502.5)
    assert live.blocked('AAA', later(10)) is None
    assert live.settle(later(20)) == []  # not counted twice


def test_live_partial_fills_add_up_and_the_rest_is_cancelled(live, rh):
    live.buy('AAA', 5, 100.0, 'dip', NOW)
    rh.fill(shares=2, price=99.0)
    [first] = live.settle(later(5))
    assert (first.shares, first.price) == (2, 99.0)
    rh.fill(shares=3, price=99.5)  # third share at 100.5 brings the average to 99.5
    [second] = live.settle(later(CANCEL_AFTER_SECONDS + 1))
    assert (second.shares, second.price) == (1, pytest.approx(100.5))
    assert rh.placed[0]['state'] == 'cancelled'
    assert live.settle(later(CANCEL_AFTER_SECONDS + 5)) == []
    assert live.book.shares('AAA') == 3 and live.book.orders == []


def test_live_sell_realizes_profit_from_the_actual_fill(live, rh):
    live.buy('AAA', 5, 100.0, 'dip', NOW)
    rh.fill(price=100.0)
    live.settle(NOW)
    live.sell('AAA', 5, 109.0, 'peak', NOW)
    rh.fill(price=110.0)
    [sell] = live.settle(NOW)
    assert (sell.pnl, sell.avg_cost) == (50.0, 100.0)
    assert live.book.cash == 1_050


def test_live_spends_no_more_than_the_limit_or_the_account_has(live):
    assert live.available_cash() == 1_000  # the user's limit, not the $50k account
    live.begin(account_cash=300)
    assert live.available_cash() == 300


def test_rejected_order_is_reported_and_retried_later_not_at_once(live, rh):
    rh.next_order = 'reject'
    with pytest.raises(OrderNotPlaced, match='buying power'):
        live.buy('AAA', 5, 100.0, 'dip', NOW)
    assert live.book.orders == [] and live.available_cash() == 1_000
    assert live.blocked('AAA', later(60))
    assert live.blocked('AAA', later(3600)) is None
    assert len(live.problems) == 1


def test_order_rejected_after_being_accepted_is_reported(live, rh):
    live.buy('AAA', 5, 100.0, 'dip', NOW)
    rh.placed[0]['state'] = 'rejected'
    assert live.settle(later(5)) == []
    assert live.book.orders == [] and live.blocked('AAA', later(5)) and len(live.problems) == 1


def test_lost_reply_is_never_sent_again_and_the_order_is_found(live, rh):
    rh.next_order = 'lost'
    live.buy('AAA', 5, 100.0, 'dip', NOW)
    assert live.blocked('AAA', NOW)
    rh.fill(price=100.0)
    [fill] = live.settle(later(5))
    assert fill.shares == 5 and len(rh.placed) == 1


def test_order_that_never_arrived_is_dropped_after_a_while(live, rh):
    rh.next_order = 'dropped'
    live.buy('AAA', 5, 100.0, 'dip', NOW)
    live.settle(later(5))
    assert live.blocked('AAA', later(5))  # it may still show up
    rh.lookups_fail = True
    live.settle(later(LOST_ORDER_SECONDS + 1))
    assert live.book.orders  # a failed lookup proves nothing
    rh.lookups_fail = False
    live.settle(later(LOST_ORDER_SECONDS + 2))
    assert live.book.orders == []


def test_open_orders_survive_a_restart(live, rh, store):
    live.buy('AAA', 5, 100.0, 'dip', NOW)
    rh.fill(price=100.0)
    book = PaperPortfolio(store, key=LIVE_BOOK_KEY)
    restarted = LiveExecutor(live.broker, rh, lambda: True, book, threading.Lock())
    assert [f.shares for f in restarted.settle(later(30))] == [5]
    assert PaperPortfolio(store, key=LIVE_BOOK_KEY).shares('AAA') == 5


def test_lookup_failure_keeps_the_order_open(live, rh):
    live.buy('AAA', 5, 100.0, 'dip', NOW)
    rh.lookups_fail = True
    assert live.settle(later(5)) == [] and len(live.book.orders) == 1


def test_closing_cancels_open_orders_but_keeps_what_filled(live, rh):
    live.buy('AAA', 5, 100.0, 'dip', NOW)
    rh.fill(shares=2, price=100.0)
    [fill] = live.close(later(5))
    assert fill.shares == 2 and rh.placed[0]['state'] == 'cancelled' and live.book.orders == []


def test_runaway_buying_is_capped_but_selling_is_not(live, rh):
    live.buy('KEEP', 1, 1.0, 'dip', NOW)
    rh.fill()
    live.settle(NOW)
    for i in range(MAX_LIVE_BUYS_PER_DAY - 1):
        live.buy(f'S{i}', 1, 1.0, 'dip', NOW)
    with pytest.raises(OrderNotPlaced, match='today'):
        live.buy('ONE', 1, 1.0, 'dip', NOW)
    live.sell('KEEP', 1, 1.0, 'stop', NOW)
    assert rh.placed[-1]['side'] == 'SELL'
    rh.quote_age_seconds = -24 * 3600  # tomorrow, with tomorrow's quotes
    live.buy('ONE', 1, 1.0, 'dip', NOW + dt.timedelta(days=1))


def test_changing_the_limit_keeps_positions_and_results(store):
    book = PaperPortfolio(store, key=LIVE_BOOK_KEY)
    book.set_allocation(1_000, NOW)
    book.buy('AAA', 5, 100.0)
    book.set_allocation(600, NOW)
    assert (book.cash, book.starting_cash, book.shares('AAA')) == (100, 600, 5)
    book.set_allocation(2_000, NOW)
    assert book.cash == 1_500


def test_live_and_paper_books_are_separate(store):
    PaperPortfolio(store).start(10_000, NOW)
    PaperPortfolio(store, key=LIVE_BOOK_KEY).start(500, NOW)
    assert PaperPortfolio(store).cash == 10_000


@pytest.mark.parametrize('trouble', ['old quote', 'halted stock', 'no quote', 'no timestamp'])
def test_live_does_not_buy_on_a_quote_it_cannot_trust(live, rh, trouble):
    if trouble == 'old quote':
        rh.quote_age_seconds = MAX_QUOTE_AGE_SECONDS + 5
    elif trouble == 'halted stock':
        rh.halted_symbols.add('AAA')
    elif trouble == 'no quote':
        rh.get_stock_quote_by_symbol = lambda symbol: None
    else:
        rh.get_stock_quote_by_symbol = lambda symbol: {'last_trade_price': '100'}
    with pytest.raises(OrderNotPlaced):
        live.buy('AAA', 5, 100.0, 'dip', NOW)
    assert rh.placed == []


def test_no_new_positions_until_every_order_is_accounted_for(live, rh):
    live.buy('AAA', 1, 100.0, 'dip', NOW)
    rh.lookups_fail = True
    live.settle(later(5))
    with pytest.raises(OrderNotPlaced, match='AAA'):
        live.buy('BBB', 1, 100.0, 'dip', later(5))
    rh.lookups_fail = False
    live.settle(later(10))
    rh.next_order = 'dropped'
    live.buy('BBB', 1, 100.0, 'dip', later(10))
    with pytest.raises(OrderNotPlaced, match='BBB'):
        live.buy('CCC', 1, 100.0, 'dip', later(11))


# ---------------- storage ----------------
def test_paper_and_live_equity_in_the_same_second_are_both_kept(store):
    store.record_equity(NOW, 1_000, 1_000, 'PAPER')
    store.record_equity(NOW, 500, 500, 'LIVE')
    assert [store.equity_curve(m)[0]['equity'] for m in ('PAPER', 'LIVE')] == [1_000, 500]


def test_equity_history_from_older_versions_is_kept(tmp_path):
    path = str(tmp_path / 'old.sqlite3')
    db = sqlite3.connect(path)
    db.execute(
        'CREATE TABLE equity (ts TEXT PRIMARY KEY, equity REAL NOT NULL, cash REAL NOT NULL, mode TEXT NOT NULL)'
    )
    db.execute("INSERT INTO equity VALUES ('2026-12-01T10:00:00-05:00', 900, 100, 'PAPER')")
    db.commit()
    db.close()
    for _ in range(2):  # opening it again changes nothing
        store = Store(path)
        assert store.equity_curve() == [{'ts': '2026-12-01T10:00:00-05:00', 'equity': 900, 'cash': 100}]
        store.close()


def test_a_fill_is_still_reported_when_the_cancel_after_it_fails(live, rh):
    live.buy('AAA', 4, 10.0, 'dip', NOW)
    rh.fill(shares=1)

    def broken(order_id):
        raise ConnectionError('no route')

    rh.cancel = broken
    [fill] = live.settle(later(CANCEL_AFTER_SECONDS))
    assert (fill.side, fill.shares) == ('BUY', 1)
    assert live.book.orders[0]['filled'] == 1  # still open, so it is checked and cancelled later
    with pytest.raises(OrderNotPlaced):
        live.buy('BBB', 1, 10.0, 'dip', later(CANCEL_AFTER_SECONDS))


# ---------------- holdings compared with the brokerage ----------------
def buy_and_fill(live, rh, symbol='AAA', shares=5):
    live.buy(symbol, shares, 100.0, 'dip', NOW)
    rh.fill()
    live.settle(later(1))


def restarted(live, store):
    """The bot after a restart: nothing remembered except what it saved."""
    book = PaperPortfolio(store, key=LIVE_BOOK_KEY)
    problems = []
    ex = LiveExecutor(live.broker, live.connection, lambda: True, book, threading.Lock(), on_problem=problems.append)
    ex.problems = problems
    ex.begin(account_cash=50_000)
    return ex


def test_after_a_restart_matching_holdings_allow_new_positions(live, rh, store):
    buy_and_fill(live, rh)
    ex = restarted(live, store)
    ex.buy('BBB', 1, 10.0, 'dip', NOW)
    assert len(rh.placed) == 2 and ex.problems == []


def test_after_a_restart_missing_shares_stop_every_new_position(live, rh, store):
    buy_and_fill(live, rh)
    rh.outside = {'AAA': -2}  # gone without an order: a transfer or a reverse split
    ex = restarted(live, store)
    for _ in range(2):
        with pytest.raises(OrderNotPlaced, match='say 5 AAA, but the brokerage shows 3'):
            ex.buy('BBB', 1, 10.0, 'dip', NOW)
    assert len(rh.placed) == 1 and len(ex.problems) == 1  # told once
    rh.outside = {}
    ex.buy('BBB', 1, 10.0, 'dip', NOW)
    assert len(rh.placed) == 2


def test_missing_shares_do_not_stop_a_sale(live, rh):
    buy_and_fill(live, rh)
    rh.outside = {'AAA': -2}
    live.sell('AAA', 5, 90.0, 'Stop-loss', NOW)
    assert rh.placed[-1]['side'] == 'SELL'


def test_shares_the_bot_does_not_know_stop_buying_more_of_that_stock_only(live, rh):
    rh.outside = {'AAA': 3}
    with pytest.raises(OrderNotPlaced, match='buys no AAA'):
        live.buy('AAA', 1, 10.0, 'dip', NOW)
    live.buy('BBB', 1, 10.0, 'dip', NOW)
    assert [o['symbol'] for o in rh.placed] == ['BBB']


def test_nothing_is_bought_while_holdings_cannot_be_read(live, rh):
    def fail():
        raise ConnectionError('gone')

    working, rh.positions = rh.positions, fail
    with pytest.raises(OrderNotPlaced, match='could not be compared'):
        live.buy('AAA', 1, 10.0, 'dip', NOW)
    assert rh.placed == [] and live.book.orders == [] and len(live.problems) == 1
    rh.positions = working
    live.buy('AAA', 1, 10.0, 'dip', NOW)
    assert len(rh.placed) == 1


def test_fills_not_booked_yet_are_not_a_mismatch(live, rh):
    buy_and_fill(live, rh)
    live.sell('AAA', 5, 110.0, 'peak', NOW)
    rh.fill()
    live.buy('BBB', 1, 10.0, 'dip', NOW)  # AAA is already gone at the brokerage
    rh.fill()
    live.buy('CCC', 1, 10.0, 'dip', NOW)
    assert len(rh.placed) == 4 and live.problems == []


# ---------------- shares the owner sold by hand ----------------
def money_adds_up(live):
    """Cash plus the cost of what is held equals the starting cash plus every profit booked."""
    cost = sum(p['shares'] * p['avg_cost'] for p in live.book.positions.values())
    profit = sum(t['pnl'] for t in live.book.store.trades() if t['side'] == 'SELL')
    return live.book.cash + cost == pytest.approx(live.book.starting_cash + profit)


@pytest.mark.parametrize('sold', [5, 2])
def test_shares_sold_by_hand_are_booked_at_their_real_price_and_buying_resumes(live, rh, store, sold):
    buy_and_fill(live, rh)
    rh.trade_by_hand('SELL', 'AAA', sold, 90.0)
    with pytest.raises(OrderNotPlaced, match='No new positions'):  # not settled yet
        live.buy('BBB', 1, 10.0, 'dip', NOW)
    [fill] = live.reconcile(later(60))
    assert (fill.side, fill.symbol, fill.shares, fill.price, fill.pnl) == ('SELL', 'AAA', sold, 90.0, -10.0 * sold)
    assert live.book.shares('AAA') == 5 - sold and live.book.cash == 500 + sold * 90 and money_adds_up(live)
    live.buy('BBB', 1, 10.0, 'dip', NOW)
    assert rh.placed[-1]['symbol'] == 'BBB'
    assert live.reconcile(later(120)) == restarted(live, store).reconcile(later(180)) == []  # booked once
    assert len([t for t in store.trades() if t['side'] == 'SELL']) == 1


def test_a_sale_by_hand_while_the_bot_was_off_is_booked_after_the_restart(live, rh, store):
    buy_and_fill(live, rh)
    rh.trade_by_hand('SELL', 'AAA', 2, 90.0)
    ex = restarted(live, store)
    assert [f.shares for f in ex.reconcile(later(60))] == [2]
    ex.sell('AAA', ex.book.shares('AAA'), 80.0, 'Stop-loss', NOW)
    assert rh.placed[-1]['quantity'] == 3  # not the 5 it once had, which Robinhood would refuse


def test_a_hand_sale_that_fills_in_parts_is_booked_as_it_fills(live, rh):
    buy_and_fill(live, rh)
    order = rh.trade_by_hand('SELL', 'AAA', 5, 90.0, filled=2)
    assert [(f.shares, f.price) for f in live.reconcile(later(60))] == [(2, 90.0)]
    rh.fill(order, price=96.0)  # the average of all 5, so the last 3 went at 100
    assert [(f.shares, f.price) for f in live.reconcile(later(120))] == [(3, 100.0)]
    assert live.book.cash == pytest.approx(500 + 5 * 96) and money_adds_up(live)


def test_the_bots_own_sales_are_never_taken_for_the_owners(live, rh, store):
    buy_and_fill(live, rh)
    live.sell('AAA', 2, 110.0, 'peak', NOW)
    rh.fill()
    assert live.reconcile(later(2)) == []  # its own order is still open in the book
    live.settle(later(3))
    rh.outside = {'AAA': -2}  # and now 2 shares disappear without an order
    ex = restarted(live, store)
    assert ex.reconcile(later(4)) == [] and ex.book.shares('AAA') == 3


def test_sales_from_before_the_position_explain_nothing(live, rh):
    rh.outside = {'AAA': 5}
    rh.trade_by_hand('SELL', 'AAA', 5, 50.0)  # the owner's own shares, earlier
    buy_and_fill(live, rh)
    rh.outside = {'AAA': 0}
    assert live.reconcile(later(60)) == [] and live.book.shares('AAA') == 5


@pytest.mark.parametrize('trouble', ['transfer', 'part explained', 'no price'])
def test_missing_shares_without_a_matching_sale_are_not_guessed_at(live, rh, store, trouble):
    buy_and_fill(live, rh)
    if trouble == 'transfer':
        rh.outside = {'AAA': -5}
    else:
        order = rh.trade_by_hand('SELL', 'AAA', 2, 90.0)
        if trouble == 'part explained':
            rh.outside = {'AAA': -1}
        else:
            order['average_price'] = None
    assert live.reconcile(later(60)) == []
    assert live.book.shares('AAA') == 5 and live.book.cash == 500 and len(store.trades()) == 1
    with pytest.raises(OrderNotPlaced, match='No new positions'):
        live.buy('BBB', 1, 10.0, 'dip', NOW)


@pytest.mark.parametrize('orders_readable', [True, False])
@pytest.mark.parametrize('restart', [False, True])
def test_selling_the_rest_does_not_hide_missing_shares(live, rh, store, restart, orders_readable):
    buy_and_fill(live, rh)
    rh.outside = {'AAA': -2}
    working = rh.traded
    if not orders_readable:

        def fail(symbol):
            raise ConnectionError('gone')

        rh.traded = fail
    assert live.reconcile(later(60)) == []
    rh.traded = working
    live.sell('AAA', 5, 80.0, 'Stop-loss', later(60))  # accepted, nothing filled yet
    ex = restarted(live, store) if restart else live
    with pytest.raises(OrderNotPlaced, match='say 5 AAA, but the brokerage shows 3'):
        ex.buy('BBB', 1, 10.0, 'dip', NOW)
    assert [o['side'] for o in rh.placed] == ['BUY', 'SELL']
    assert ex.book.shares('AAA') == 5 and ex.book.cash == 500 and len(store.trades()) == 1


def test_a_stale_holdings_list_changes_nothing(live, rh):
    before = rh.positions()
    buy_and_fill(live, rh)
    fresh, rh.positions = rh.positions, lambda: before  # doesn't show the bot's own purchase yet
    assert live.reconcile(later(60)) == [] and live.book.shares('AAA') == 5
    with pytest.raises(OrderNotPlaced, match='No new positions'):
        live.buy('BBB', 1, 10.0, 'dip', NOW)
    rh.positions = fresh
    rh.trade_by_hand('SELL', 'AAA', 5, 90.0)
    rh.positions = lambda: {'AAA': 5.0}  # doesn't show the owner's sale yet
    assert live.reconcile(later(120)) == []
    rh.positions = fresh
    assert [f.shares for f in live.reconcile(later(180))] == [5]


@pytest.mark.parametrize('read', ['positions', 'traded'])
def test_a_failed_read_books_nothing_and_is_repeated(live, rh, read):
    buy_and_fill(live, rh)
    rh.trade_by_hand('SELL', 'AAA', 5, 90.0)
    working = getattr(rh, read)

    def fail(*args):
        raise ConnectionError('gone')

    setattr(rh, read, fail)
    assert live.reconcile(later(60)) == [] and live.book.shares('AAA') == 5
    with pytest.raises(OrderNotPlaced):
        live.buy('BBB', 1, 10.0, 'dip', NOW)
    setattr(rh, read, working)
    assert len(live.reconcile(later(120))) == 1
    live.buy('BBB', 1, 10.0, 'dip', NOW)


def test_nothing_is_bought_while_earlier_orders_cannot_be_read(live, rh):
    def fail(symbol):
        raise ConnectionError('gone')

    rh.traded = fail
    with pytest.raises(OrderNotPlaced, match='could not be compared'):
        live.buy('AAA', 1, 10.0, 'dip', NOW)
    assert rh.placed == [] and live.book.orders == []


def test_a_hand_sale_that_cannot_be_saved_is_booked_once_later(live, rh, store, monkeypatch):
    buy_and_fill(live, rh)
    rh.trade_by_hand('SELL', 'AAA', 5, 90.0)

    def full(*args, **kwargs):
        raise sqlite3.OperationalError('disk full')

    with monkeypatch.context() as patch:
        patch.setattr(store, 'record_trade', full)
        assert live.reconcile(later(60)) == []
    assert live.book.shares('AAA') == 5 and live.book.cash == 500
    assert len(live.reconcile(later(120))) == 1 and live.reconcile(later(180)) == [] and money_adds_up(live)


def test_shares_bought_back_by_hand_leave_the_books_alone(live, rh):
    buy_and_fill(live, rh)
    rh.trade_by_hand('SELL', 'AAA', 5, 90.0)
    rh.trade_by_hand('BUY', 'AAA', 5, 80.0)
    assert live.reconcile(later(60)) == [] and live.book.shares('AAA') == 5
    rh.trade_by_hand('SELL', 'AAA', 1, 70.0)
    assert [f.shares for f in live.reconcile(later(120))] == [1]
