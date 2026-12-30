"""The style that always holds a core and follows the trend with the rest (paper only)."""

import datetime as dt

import pytest
from test_app_security import load_app  # noqa: F401  (fixture)

from tradingbot.autotest import apply_recommendation, settings_hash
from tradingbot.engine import decide
from tradingbot.paper import PaperPortfolio
from tradingbot.risk import Room, buy_room
from tradingbot.settings import SettingsFile, default_settings, validate_risk_settings
from tradingbot.storage import Store

CORE = {'strategy': 'core_trend', 'core_pct': 0.5, 'max_cash_per_stock': 0.5, 'stop_loss_pct': 0.1}
ROOM = Room(100_000, 'plenty')


def choice(signal, held, full, price=100, settings=CORE, cash=10_000, **more):
    d = decide(signal, price, held, 100, cash, settings, room=ROOM, full_shares=full, **more)
    return d.action, d.shares


def test_a_sell_signal_keeps_the_core():
    assert choice('SELL', 10, 10) == ('SELL', 5)
    assert choice('SELL', 5, 10) == (None, 0)  # the next day it does not halve the core again
    assert choice('SELL', 7, 7) == ('SELL', 4)  # whole shares, the core rounded down
    assert choice('SELL', 1, 1) == ('SELL', 1)  # one share is too few to split


def test_a_buy_signal_buys_back_only_what_was_sold():
    assert choice('BUY', 5, 10) == ('BUY', 5)
    assert choice('BUY', 10, 10) == (None, 0)
    assert choice('BUY', 5, 10, cash=600) == ('BUY', 3)  # still held to the share of cash per buy
    assert choice('BUY', 5, 10, allow_buy=False) == (None, 0)
    assert decide('BUY', 100, 5, 100, 10_000, CORE, room=Room(250, 'limit'), full_shares=10).shares == 2


def test_a_stop_loss_sells_the_core_too():
    assert choice('BUY', 5, 10, price=89) == ('SELL', 5)
    assert choice('SELL', 10, 10, price=89) == ('SELL', 10)


def test_other_styles_still_sell_everything_and_never_add():
    other = {**CORE, 'strategy': 'trend_hold'}
    assert choice('SELL', 5, 10, settings=other) == ('SELL', 5)
    assert choice('BUY', 5, 10, settings=other) == (None, 0)
    assert choice('SELL', 10, 10, settings={**CORE, 'core_pct': 0}) == ('SELL', 10)


def test_the_book_remembers_the_full_position_across_restarts(tmp_path):
    store = Store(str(tmp_path / 'bot.sqlite3'))
    book = PaperPortfolio(store)
    book.start(10_000)
    book.buy('X', 10, 100)
    assert book.full_shares('X') == 10
    book.sell('X', 5, 100)
    again = PaperPortfolio(store)
    assert (again.shares('X'), again.full_shares('X')) == (5, 10)
    again.buy('X', 3, 100)  # no room for more: from now on this is the full position
    assert again.full_shares('X') == 8
    again.sell('X', 8, 100)
    assert again.full_shares('X') == 0
    assert again.cash == pytest.approx(10_000)


def test_the_limits_count_the_shares_already_held():
    settings = {'max_invested_pct': 1.0, 'max_similar_pct': 0.5}
    assert buy_room('X', 10_000, {'X': 3_000}, {}, settings).dollars == 2_000


def test_the_style_is_refused_for_a_real_account(tmp_path, load_app):
    live = {**default_settings(), **CORE, 'trading_mode': 'live'}
    assert 'paper trading only' in validate_risk_settings(dict(live))
    assert validate_risk_settings({**live, 'trading_mode': 'paper'}) is None

    # A recommendation can't bring it in, and changes nothing
    file = SettingsFile(str(tmp_path / 's.json'))
    file.save({**default_settings(), 'trading_mode': 'live'})
    run = {'id': 1, 'verdict': 'switch', 'settings_hash': settings_hash(file.load())}
    run['recommendation'] = {'changes': {'strategy': 'core_trend'}}
    assert 'paper trading only' in apply_recommendation(file, None, run)
    assert file.load()['strategy'] == 'sma'

    # A settings file edited by hand does not start either
    m, _, _ = load_app()
    m.RUNNER.order_problem = lambda: None
    m.RUNNER.live.start(500, dt.datetime.now(dt.timezone.utc))
    assert 'paper trading only' in m.RUNNER.live_problem(live)
    assert m.RUNNER.live_problem({**live, 'strategy': 'sma'}) is None


@pytest.mark.parametrize('bad', [-0.1, 0.95, 'half', float('nan')])
def test_an_impossible_core_is_refused(bad):
    assert validate_risk_settings({**default_settings(), 'core_pct': bad})
