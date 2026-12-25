"""
A trade and the portfolio change it causes are saved together or not at all (QA-014).
Each test breaks the bot between the two and checks that the money and the journal agree.
"""

import datetime as dt
import os
import sqlite3
import subprocess
import sys
import threading

import pytest
from crash_child import CRASHED
from fake_rh import FakeRobinhood

from tradingbot.broker import RobinhoodBroker
from tradingbot.execution import LIVE_BOOK_KEY, LiveExecutor, PaperExecutor
from tradingbot.market_clock import ET
from tradingbot.paper import PaperPortfolio
from tradingbot.storage import Store

TESTS = os.path.dirname(os.path.abspath(__file__))
NOW = dt.datetime(2026, 12, 1, 11, 0, tzinfo=ET)
DISK_FULL = sqlite3.OperationalError('database or disk is full')


@pytest.fixture
def path(tmp_path):
    return str(tmp_path / 'bot.sqlite3')


@pytest.fixture
def store(path):
    store = Store(path)
    yield store
    store.close()


def reopened(path, key=PaperPortfolio.KEY):
    """(book, trades) as a restarted bot would read them."""
    store = Store(path)
    try:
        return PaperPortfolio(store, key=key), store.trades()
    finally:
        store.close()


def money(book):
    return book.cash, book.positions


def failing_once(monkeypatch, store, name):
    """The next call of store.<name> fails as it does on a full disk; later ones work."""

    def fail(*args, **kwargs):
        monkeypatch.undo()
        raise DISK_FULL

    monkeypatch.setattr(store, name, fail)


@pytest.fixture
def paper(store):
    book = PaperPortfolio(store)
    book.start(1_000, NOW)
    return PaperExecutor(book, threading.Lock())


@pytest.fixture
def rh():
    rh = FakeRobinhood()
    rh.now = lambda: NOW
    return rh


@pytest.fixture
def live(store, rh):
    book = PaperPortfolio(store, key=LIVE_BOOK_KEY)
    book.start(1_000, NOW)
    executor = LiveExecutor(RobinhoodBroker(rh), rh, lambda: True, book, threading.Lock(), log=lambda *a: None)
    executor.begin(50_000)
    return executor


# ---------------- the program dies ----------------
@pytest.mark.parametrize('moment', ['before the journal', 'after the journal'])
@pytest.mark.parametrize('mode', ['PAPER', 'LIVE'])
@pytest.mark.parametrize('side', ['BUY', 'SELL'])
def test_a_crash_between_the_trade_and_its_record_leaves_neither(path, side, mode, moment):
    env = {**os.environ, 'PYTHONPATH': os.pathsep.join([os.path.dirname(TESTS), TESTS])}
    child = [sys.executable, os.path.join(TESTS, 'crash_child.py'), path, side, mode, moment]
    done = subprocess.run(child, env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == CRASHED, done.stderr
    book, trades = reopened(path, LIVE_BOOK_KEY if mode == 'LIVE' else PaperPortfolio.KEY)
    assert trades == []
    assert money(book) == (800, {'AAA': {'shares': 2, 'avg_cost': 100}})
    if mode == 'LIVE':  # still open with nothing counted, so the next start books the fill
        [order] = book.orders
        assert order['filled'] == 0 and order['id']


# ---------------- the database refuses a write ----------------
@pytest.mark.parametrize('side', ['BUY', 'SELL'])
def test_a_failed_journal_write_undoes_the_paper_trade(paper, path, store, monkeypatch, side):
    paper.buy('AAA', 2, 100.0, 'dip', NOW)
    before = money(paper.book)[0], dict(paper.book.positions['AAA'])
    failing_once(monkeypatch, store, 'record_trade')
    trade = paper.buy if side == 'BUY' else paper.sell
    with pytest.raises(sqlite3.OperationalError):
        trade('AAA', 2, 110.0, 'test', NOW)
    assert (paper.book.cash, paper.book.positions['AAA']) == before  # what the running bot believes
    store.record_event(NOW, 'start')  # a later save must not bring half of the trade back
    book, trades = reopened(path)
    assert (book.cash, book.positions['AAA']) == before
    assert len(trades) == 1
    trade('AAA', 2, 110.0, 'test', NOW)  # and the bot can carry on
    assert len(store.trades()) == 2


@pytest.mark.parametrize('broken', ['record_trade', 'set_json'])
def test_a_real_fill_that_could_not_be_saved_is_booked_once_on_the_next_look(
    live, rh, path, store, monkeypatch, broken
):
    live.buy('AAA', 5, 100.0, 'dip', NOW)
    rh.fill(price=99.0)
    failing_once(monkeypatch, store, broken)
    assert live.settle(NOW) == []
    assert live.unchecked == {'AAA'}  # no new positions until it is known
    assert money(live.book) == (1_000, {}) and store.trades() == []
    [fill] = live.settle(NOW)
    assert live.settle(NOW) == []
    assert (fill.shares, fill.price) == (5, 99.0)
    book, trades = reopened(path, LIVE_BOOK_KEY)
    assert money(book) == (505, {'AAA': {'shares': 5, 'avg_cost': 99}}) and book.orders == []
    assert [(t['side'], t['shares'], t['mode']) for t in trades] == [('BUY', 5, 'LIVE')]
    assert len(rh.placed) == 1  # never sent again


def test_a_failed_paper_reset_keeps_the_old_portfolio_and_its_history(paper, path, store, monkeypatch):
    paper.buy('AAA', 2, 100.0, 'dip', NOW)
    failing_once(monkeypatch, store, 'set_json')
    with pytest.raises(sqlite3.OperationalError):
        paper.book.reset(5_000, NOW)
    assert paper.book.shares('AAA') == 2
    book, trades = reopened(path)
    assert book.cash == 800 and len(trades) == 1


# ---------------- transactions ----------------
def test_nothing_in_a_transaction_is_visible_until_it_is_complete(store, path):
    with store.transaction():
        store.set_json('a', 1)
        with store.transaction():
            store.set_json('b', 2)
        other = Store(path)
        assert (other.get_json('a'), other.get_json('b')) == (None, None)
        other.close()
    assert (store.get_json('a'), store.get_json('b')) == (1, 2)


def test_another_threads_write_is_not_lost_when_a_transaction_is_undone(store):
    """A price saved by one thread must not join, or vanish with, a trade of another."""
    started = threading.Event()

    def write():
        started.set()
        store.set_json('other', 1)

    thread = threading.Thread(target=write)
    with pytest.raises(sqlite3.OperationalError), store.transaction():
        store.set_json('mine', 1)
        thread.start()
        started.wait(5)
        raise DISK_FULL
    thread.join(5)
    assert (store.get_json('mine'), store.get_json('other')) == (None, 1)
