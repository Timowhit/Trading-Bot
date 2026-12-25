"""
Run by test_trade_atomicity.py in a process of its own: trades until a chosen moment, then
dies there without any cleanup, as a power cut or a killed server would.

Usage: python crash_child.py DB SIDE MODE MOMENT
    MOMENT: 'before the journal' or 'after the journal' (written, but not committed yet)
"""

import datetime as dt
import os
import threading

from fake_rh import FakeRobinhood

from tradingbot.broker import RobinhoodBroker
from tradingbot.execution import LIVE_BOOK_KEY, LiveExecutor, PaperExecutor
from tradingbot.market_clock import ET
from tradingbot.paper import PaperPortfolio
from tradingbot.storage import Store

CRASHED = 42  # exit code: died at the chosen moment, not by accident


def die_at(store, moment):
    """Make the next journal write end the process."""
    record = store.record_trade

    def dying_record(*args, **kwargs):
        if moment == 'after the journal':
            record(*args, **kwargs)
        os._exit(CRASHED)

    store.record_trade = dying_record


def main(path, side, mode, moment):
    now = dt.datetime.now(ET)
    store = Store(path)
    book = PaperPortfolio(store, key=LIVE_BOOK_KEY if mode == 'LIVE' else PaperPortfolio.KEY)
    book.start(1_000, now)
    book.buy('AAA', 2, 100.0)  # something to sell
    if mode == 'PAPER':
        die_at(store, moment)
        executor = PaperExecutor(book, threading.Lock())
        getattr(executor, side.lower())('AAA', 1, 110.0, 'test', now)
        return
    rh = FakeRobinhood()
    rh.outside = {'AAA': 2}  # the account holds what the book says
    executor = LiveExecutor(RobinhoodBroker(rh), rh, lambda: True, book, threading.Lock(), log=lambda *a: None)
    executor.begin(50_000)
    getattr(executor, side.lower())('AAA', 1, 110.0, 'test', now)
    rh.fill()
    die_at(store, moment)
    executor.settle(now)


if __name__ == '__main__':
    import sys

    main(*sys.argv[1:])
