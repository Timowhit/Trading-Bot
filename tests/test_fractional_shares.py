"""Buying parts of a share: off by default, and for paper only."""

import datetime as dt
import json

import pytest
from test_app_security import load_app, login  # noqa: F401  (fixture)
from test_automation import REAL, FakeRobinhood
from test_backtest import play_bot, related_prices
from test_execution import NOW, live, rh, store  # noqa: F401  (fixtures)
from test_pages import signed_in

from tradingbot.autotest import settings_hash
from tradingbot.backtest import run_backtest
from tradingbot.engine import MIN_FRACTIONAL_DOLLARS, decide
from tradingbot.execution import OrderNotPlaced
from tradingbot.market_clock import MarketClock
from tradingbot.paper_check import compare, latest_run
from tradingbot.risk import Room
from tradingbot.settings import default_settings, validate_risk_settings
from tradingbot.storage import Store

ON = {**default_settings(), 'fractional_shares': True, 'max_cash_per_stock': 0.25}
OFF = {**ON, 'fractional_shares': False}


def buy(price, cash, settings=ON, room=1e9, **more):
    return decide('BUY', price, 0, 0, cash, settings, room=Room(room, 'Limit reached'), **more)


# ---------------- size ----------------
def test_it_is_off_by_default_and_off_buys_whole_shares():
    assert default_settings()['fractional_shares'] is False
    missing = {k: v for k, v in OFF.items() if k != 'fractional_shares'}
    for settings in (OFF, missing):
        assert buy(300, 10_000, settings).shares == 8
        assert buy(300, 1_000, settings).action is None


def test_a_dear_stock_is_bought_in_part():
    assert buy(300, 1_000).shares == pytest.approx(250 / 300, abs=1e-6)
    d = buy(300, 10_000)
    assert d.shares == 8.333333  # rounded down, so never more than the 25%
    assert d.shares * 300 <= 2_500
    assert buy(300, 10_000, {**ON, 'min_shares_to_buy': 50}).shares == d.shares


def test_an_order_below_one_dollar_is_not_placed():
    assert buy(300, 4 * MIN_FRACTIONAL_DOLLARS + 0.01).action == 'BUY'
    small = buy(300, 3.9)
    assert small.action is None and 'at least $1' in small.reason
    limited = buy(300, 10_000, room=0.5)
    assert limited.action is None and 'Limit reached' in limited.reason
    assert buy(300, 10_000, room=0).action is None
    assert buy(300, 0).action is None


def test_the_limits_still_hold():
    assert buy(300, 10_000, room=100).shares * 300 <= 100
    assert buy(300, 10_000, allow_buy=False).action is None
    for price in (0, -1):
        assert buy(price, 10_000).action is None


@pytest.mark.parametrize('price', [0.37, 9.99, 612.4])
def test_all_the_cash_still_pays_for_the_order(price):
    settings = {**ON, 'max_cash_per_stock': 1.0}
    d = buy(price, 1_000, settings)
    assert 990 < d.shares * d.limit * 1.00025 <= 1_000


def test_the_core_style_splits_and_buys_back_fractions():
    core = {**ON, 'strategy': 'core_trend', 'core_pct': 0.5}

    def choice(signal, held, full):
        d = decide(signal, 100, held, 100, 10_000, core, room=Room(1e9, 'x'), full_shares=full)
        return d.action, d.shares

    assert choice('SELL', 1.5, 1.5) == ('SELL', 0.75)
    assert choice('SELL', 0.75, 1.5) == (None, 0)
    assert choice('SELL', 0.75 + 1e-12, 1.5) == (None, 0)  # a rounding remainder is not a position
    assert choice('BUY', 0.75, 1.5) == ('BUY', 0.75)
    assert choice('BUY', 1.5 - 1e-12, 1.5) == (None, 0)


def test_switching_it_off_still_sells_the_whole_fraction():
    d = decide('SELL', 300, 0.833333, 300, 0, OFF, full_shares=0.833333)
    assert (d.action, d.shares) == ('SELL', 0.833333)
    stop = decide('BUY', 200, 0.833333, 300, 0, {**OFF, 'stop_loss_pct': 0.1}, full_shares=0.833333)
    assert (stop.action, stop.shares) == ('SELL', 0.833333)


# ---------------- paper only ----------------
def test_settings_are_checked():
    assert validate_risk_settings(dict(ON)) is None
    assert validate_risk_settings({**ON, 'fractional_shares': 'yes'})
    assert 'paper trading' in validate_risk_settings({**ON, 'trading_mode': 'live'})
    old = {k: v for k, v in default_settings().items() if k != 'fractional_shares'}
    assert validate_risk_settings(old) is None and old['fractional_shares'] is False


def test_a_real_account_refuses_it(load_app):
    m, c, _ = load_app(password='correct-horse')
    login(c, 'correct-horse')
    m.RUNNER.order_connection = FakeRobinhood()
    m.SETTINGS.update(strategy='core_trend')  # the other choice that is for paper only
    assert c.post('/api/trading-mode', json=REAL).status_code == 400
    m.SETTINGS.update(strategy='sma', fractional_shares=True)
    r = c.post('/api/trading-mode', json=REAL)
    assert r.status_code == 400 and 'Fractional shares' in r.get_json()['message']
    assert m.RUNNER.mode == 'PAPER'
    # A settings file edited by hand does not start either
    m.RUNNER.order_problem = lambda: None
    m.RUNNER.live.start(500, dt.datetime.now(dt.timezone.utc))
    assert 'Fractional shares' in m.RUNNER.live_problem({**ON, 'trading_mode': 'live'})
    m.SETTINGS.update(fractional_shares=False)
    assert c.post('/api/trading-mode', json=REAL).get_json()['success']


def test_a_real_buy_of_a_fraction_is_never_sent(live, rh):
    with pytest.raises(OrderNotPlaced, match='paper trading only'):
        live.buy('AAA', 1.5, 100.0, 'dip', NOW)
    assert live.book.orders == [] and rh.placed == []
    live.buy('AAA', 2.0, 100.0, 'dip', NOW)
    assert len(live.book.orders) == 1


# ---------------- the bot, the backtest and the paper check ----------------
SWING = {
    'timeframe': 'swing',
    'strategy': 'rsi',
    'rsi_period': 5,
    'rsi_buy_below': 35,
    'rsi_sell_above': 60,
    'stop_loss_pct': 0.08,
    'max_cash_per_stock': 0.3,
    'fractional_shares': True,
    'preferences': {'max_drawdown_pct': 0.9},
}


@pytest.fixture
def run(tmp_path, monkeypatch):
    """A small paper run by the real bot loop: (saved days, journal, closes by symbol)."""
    before_close = dt.timedelta(minutes=10)
    clock = MarketClock()
    steps = [(clock.session(ts.date())[1] - before_close, prices) for ts, prices in related_prices(1, days=200)]
    journal, _ = play_bot(tmp_path, monkeypatch, steps, SWING, 300.0, daily=True, waits=True)
    saved = Store.next_to(str(tmp_path / 'bot_settings.json'))
    closes = {s: [(ts.date(), prices[s]) for ts, prices in steps[:-1]] for s in 'ABC'}
    return saved.paper_days(), journal, closes


def test_the_bot_and_the_backtest_buy_the_same_fractions(run):
    days, journal, closes = run
    assert any(t['shares'] != int(t['shares']) for t in journal)
    report = compare(days, journal, closes, MarketClock())
    assert report['status'] == 'matched' and report['matched'] == len(journal) > 4
    for row in report['rows']:
        assert row['paper'] == pytest.approx(row['backtest'])


def test_a_fraction_of_another_size_is_a_mismatch(run):
    """Here one share would be most of the trade, so the whole-share tolerance must not apply."""
    days, journal, closes = run
    first = min(journal, key=lambda t: t['shares'])
    assert first['shares'] < 2
    changed = [{**t, 'shares': t['shares'] * 1.3} if t is first else t for t in journal]
    assert compare(days, changed, closes, MarketClock())['status'] == 'mismatch'


def test_cash_and_positions_add_up_with_fractions():
    bars = [(ts, s, p) for ts, prices in related_prices(2) for s, p in prices.items()]
    result = run_backtest(bars, {**SWING, 'sma_window': 5}, 300.0)
    cash = 300.0
    held = {}
    for t in result['trade_list']:
        sign = 1 if t['side'] == 'BUY' else -1
        cash -= sign * t['shares'] * t['price']
        held[t['symbol']] = held.get(t['symbol'], 0) + sign * t['shares']
        assert cash >= 0 and held[t['symbol']] >= 0
    last = {s: p for _, s, p in bars}
    assert result['final_equity'] == pytest.approx(cash + sum(q * last[s] for s, q in held.items()), abs=0.01)


def test_the_paper_count_goes_on_after_the_upgrade_and_restarts_when_switched_on():
    def day(number, **settings):
        record = {'settings': {'strategy': 'rsi', **settings}, 'stocks': ['A'], 'positions': {}}
        return dt.date(2026, 12, number), record

    before = [day(1), day(2)]
    upgraded = [*before, day(3, fractional_shares=False)]
    assert len(latest_run(upgraded)) == 3
    assert len(latest_run([*upgraded, day(4, fractional_shares=True)])) == 1


def test_earlier_backtests_stay_valid_while_it_is_off():
    old = {k: v for k, v in default_settings().items() if k != 'fractional_shares'}
    assert settings_hash(old) == settings_hash({**old, 'fractional_shares': False}) != settings_hash(ON)


def test_a_dear_stock_is_suggested_only_with_fractions(load_app):
    from tradingbot.web import suggestions

    m, _, _ = load_app()
    m.RUNNER.paper.start(1_000, dt.datetime.now(dt.timezone.utc))
    with m.app.app_context():
        assert suggestions._budget(OFF) == pytest.approx(250)
        assert suggestions._budget(ON) is None


def test_it_can_be_saved_from_the_page_and_is_recorded(load_app, monkeypatch):
    m, c = signed_in(load_app, monkeypatch)
    assert b'id="fractionalShares"' in c.get('/settings').data
    assert c.post('/api/settings', json={'fractional_shares': True}).get_json()['success']
    assert m.SETTINGS.load()['fractional_shares'] is True
    assert 'Fractional shares' in json.dumps(c.get('/api/activity').get_json())
    assert not c.post('/api/settings', json={'fractional_shares': 'maybe'}).get_json()['success']
