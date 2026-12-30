"""Continuous backtesting: when it runs, what it saves, and applying a recommendation."""

import datetime as dt
import json

import pytest
from test_app_security import load_app, login  # noqa: F401  (fixture)
from test_optimizer import swing_settings, waves

from tradingbot.autotest import DECIDED_KEY, StrategyTester, apply_recommendation, last_finished_day
from tradingbot.market_clock import ET, MarketClock
from tradingbot.settings import SettingsFile, default_settings
from tradingbot.storage import KEEP_BACKTESTS, Store
from tradingbot.strategy import STRATEGIES

HISTORY = waves()
LAST_DAY = HISTORY[-1][0]
SWITCHES = {
    'auto_apply_backtest': False,
    'swing_buffer': 0.5,
    'preferences': {'risk_tolerance': 'aggressive'},
    'stocks': ['X'],
}


class FakeBroker:
    def __init__(self, history=HISTORY):
        self.history, self.calls, self.error = history, 0, None

    def daily_bars(self, symbol, days):
        self.calls += 1
        if self.error:
            raise self.error
        return self.history if symbol == 'X' else []


class Recorder:
    def __init__(self):
        self.sent = []

    def notify(self, event, title, message, priority='default'):
        self.sent.append((event, title, message))


class Bench:
    def __init__(self, tmp_path, **settings):
        self.settings = SettingsFile(str(tmp_path / 'bot_settings.json'))
        self.settings.save(swing_settings(**{**SWITCHES, **settings}))
        self.store = Store(str(tmp_path / 'data.sqlite3'))
        self.broker, self.notifier = FakeBroker(), Recorder()
        self.now = dt.datetime.combine(LAST_DAY, dt.time(17, 0), ET)
        self.login_error = None
        self.tester = StrategyTester(
            self.broker,
            self.settings,
            self.store,
            lambda: self.login_error,
            self.notifier,
            now=lambda: self.now,
        )


@pytest.fixture
def bench(tmp_path):
    return lambda **settings: Bench(tmp_path, **settings)


def test_last_finished_day():
    clock = MarketClock()
    wed = dt.date(2026, 12, 23)
    at = lambda day, *time: dt.datetime.combine(day, dt.time(*time), ET)  # noqa: E731
    assert last_finished_day(clock, at(wed, 12, 0)) == dt.date(2026, 12, 22)
    assert last_finished_day(clock, at(wed, 16, 10)) == dt.date(2026, 12, 22)
    assert last_finished_day(clock, at(wed, 16, 30)) == wed
    christmas_eve = dt.date(2026, 12, 24)  # closes at 1 PM
    assert last_finished_day(clock, at(christmas_eve, 13, 31)) == christmas_eve
    assert last_finished_day(clock, at(dt.date(2026, 12, 27), 12, 0)) == christmas_eve  # Sunday after a holiday


def test_runs_once_per_trading_day_and_again_when_the_setup_changes(bench):
    b = bench()
    first = b.tester.check()
    assert first['verdict'] == 'switch' and first['tested_through'] == LAST_DAY.isoformat()
    assert b.store.latest_backtest()['id'] == first['id']
    assert b.tester.check() is None  # nothing new

    b.settings.update(check_interval=60)  # not part of the strategy
    assert b.tester.check() is None
    b.settings.update(preferences={'risk_tolerance': 'conservative'})
    assert b.tester.check() is not None

    b.now += dt.timedelta(days=4)
    assert b.tester.check() is not None
    assert len(b.store.backtest_history()) == 3


def test_todays_unfinished_price_is_not_used(bench):
    b = bench()
    b.now = dt.datetime.combine(LAST_DAY, dt.time(12, 0), ET)
    run = b.tester.check()
    assert run['end'] < LAST_DAY.isoformat()


def test_automatic_tests_can_be_turned_off(bench):
    b = bench(auto_backtest=False)
    assert b.tester.check() is None
    b.tester._requested = True  # "Test now" still works
    assert b.tester.check() is not None


def test_failure_is_reported_and_retried_later(bench):
    b = bench()
    b.login_error = 'Not authenticated'
    assert b.tester.check() is None
    assert 'Not authenticated' in b.tester.status()['error'] and b.broker.calls == 0
    b.login_error = None
    b.broker.error = RuntimeError('timeout')
    assert b.tester.check() is None and b.broker.calls == 0  # too soon
    b.now += dt.timedelta(minutes=31)
    assert b.tester.check() is None and b.broker.calls == 1
    assert 'timeout' not in b.tester.status()['error']  # details stay in the server log
    b.broker.error = None
    b.now += dt.timedelta(minutes=31)
    assert b.tester.check() is not None
    assert b.tester.status() == {'running': False, 'error': None}


def test_symbols_without_prices_are_listed(bench):
    run = bench(stocks=['X', 'GONE']).tester.check()
    assert run['symbols'] == ['X'] and run['missing_symbols'] == ['GONE']


@pytest.mark.parametrize('strategy', ['mid_term', 'long_term', 'buy_hold'])
def test_a_style_for_holding_longer_is_never_ended_automatically(bench, strategy):
    b = bench(auto_apply_backtest=True, strategy=strategy, stop_loss_pct=0.0)
    run = {
        'settings_hash': 'x',
        'verdict': 'switch',
        'counts': True,
        'current': {'comparable': True},
        'tested': {'stats': {'annual_return': 0.1, 'max_drawdown': 0.1}},
        'recommendation': {'description': 'Something else', 'changes': {'strategy': 'rsi'}},
    }
    b.tester._follow_up(run)
    assert b.settings.load()['strategy'] == strategy
    assert 'Review it' in b.notifier.sent[0][2]


@pytest.mark.parametrize('strategy', ['mid_term', 'long_term', 'buy_hold'])
def test_long_styles_are_tested_as_the_current_strategy(bench, strategy):
    run = bench(strategy=strategy).tester.check()
    assert run['current']['comparable'] and run['current']['description'].startswith(STRATEGIES[strategy])


def test_recommendation_waits_when_automatic_switching_is_off_and_is_notified_once(bench):
    b = bench()
    before = b.settings.load()
    b.tester.check()
    assert b.settings.load() == before
    b.tester._requested = True
    b.tester.check()
    assert [event for event, *_ in b.notifier.sent] == ['strategy']


def test_auto_apply_changes_only_the_strategy_on_paper(bench):
    b = bench(auto_apply_backtest=True, preset_applied='bullish')
    run = b.tester.check()
    after = b.settings.load()
    assert all(after[k] == v for k, v in run['recommendation']['changes'].items())
    assert b.store.backtest(run['id'])['applied']['automatic'] is True
    assert after['stocks'] == ['X'] and 'preset_applied' not in after
    assert b.tester.check()['verdict'] == 'keep'  # the new setup is tested, and stays


def test_a_switch_is_considered_once_a_quarter(bench):
    b = bench(auto_apply_backtest=True)
    b.store.set_json(DECIDED_KEY, (LAST_DAY - dt.timedelta(days=90)).isoformat())
    before = b.settings.load()
    run = b.tester.check()
    assert run['verdict'] == 'switch' and run['counts'] is False  # the test still runs and is shown
    assert b.settings.load() == before and b.notifier.sent == []

    b.store.set_json(DECIDED_KEY, (LAST_DAY - dt.timedelta(days=91)).isoformat())
    b.tester._requested = True
    run = b.tester.check()
    assert run['counts'] is True and b.settings.load()['strategy'] == run['recommendation']['changes']['strategy']
    assert b.store.get_json(DECIDED_KEY) == LAST_DAY.isoformat()


def test_deciding_to_stay_also_waits_a_quarter_but_an_open_recommendation_does_not(bench):
    b = bench()
    assert b.tester.check()['verdict'] == 'switch'
    assert b.store.get_json(DECIDED_KEY) is None  # still waiting for the owner, so the next test counts too
    b.settings.update(preferences={'strategies': ['buy_hold']})
    assert b.tester.check()['verdict'] == 'keep'
    assert b.store.get_json(DECIDED_KEY) == LAST_DAY.isoformat()


def test_the_owner_may_decide_after_every_test(bench):
    b = bench(auto_apply_backtest=True, preferences={'risk_tolerance': 'aggressive', 'decide_every': 'day'})
    b.store.set_json(DECIDED_KEY, LAST_DAY.isoformat())
    assert b.tester.check()['counts'] is True


def test_the_owner_may_apply_a_recommendation_before_the_quarter_is_over(bench):
    b = bench()
    b.store.set_json(DECIDED_KEY, (LAST_DAY - dt.timedelta(days=5)).isoformat())
    run = b.tester.check()
    assert run['counts'] is False
    assert apply_recommendation(b.settings, b.store, run) is None


def test_automatic_switching_is_on_by_default_for_paper():
    settings = default_settings()
    assert settings['auto_apply_backtest'] is True and settings.get('trading_mode', 'paper') == 'paper'


def test_auto_apply_does_not_end_intraday_trading(bench):
    b = bench(auto_apply_backtest=True, timeframe='intraday')
    before = b.settings.load()
    assert b.tester.check()['verdict'] == 'switch'
    assert b.settings.load() == before
    assert 'Review it' in b.notifier.sent[0][2]


def test_auto_apply_never_touches_a_live_account(bench):
    b = bench(auto_apply_backtest=True, trading_mode='live')
    before = b.settings.load()
    assert b.tester.check()['verdict'] == 'switch'
    assert b.settings.load() == before


def test_apply_refuses_stale_and_empty_recommendations(bench):
    b = bench()
    run = b.tester.check()
    assert 'did not recommend' in apply_recommendation(b.settings, b.store, {**run, 'verdict': 'keep'})
    b.settings.update(stop_loss_pct=0.2)
    before = b.settings.load()
    assert 'changed after this test' in apply_recommendation(b.settings, b.store, run)
    assert b.settings.load() == before


def test_old_runs_are_dropped(tmp_path):
    store = Store(str(tmp_path / 'data.sqlite3'))
    now = MarketClock.now()
    for i in range(KEEP_BACKTESTS + 5):
        store.record_backtest(now, {'verdict': 'keep', 'summary': str(i)})
    history = store.backtest_history(1000)
    assert len(history) == KEEP_BACKTESTS and history[0]['summary'] == str(KEEP_BACKTESTS + 4)


def test_background_thread_runs_and_stops(bench):
    b = bench()
    assert b.tester.request() is True
    for _ in range(200):
        if b.store.latest_backtest() and not b.tester.status()['running']:
            break
        b.tester.thread.join(0.05)
    b.tester.stop()
    b.tester.thread.join(5)
    assert not b.tester.thread.is_alive() and b.store.latest_backtest()['verdict'] == 'switch'


# ---------------- web ----------------


def saved_run(module, tmp_path, settings_file):
    b = Bench(tmp_path)
    settings_file.write_text(json.dumps(b.settings.load()))
    run = b.tester.check()
    run.pop('id')
    return module.STORE.record_backtest(b.now, run)


def test_api_shows_and_applies_the_latest_run(load_app, tmp_path):
    m, c, settings_file = load_app()
    empty = c.get('/api/backtests').get_json()
    assert empty['latest'] is None and empty['history'] == [] and empty['preferences']['horizon'] == 'any'
    run_id = saved_run(m, tmp_path, settings_file)
    data = c.get('/api/backtests').get_json()
    assert data['latest']['id'] == run_id and data['latest_is_current'] is True
    # Settings sent by the browser are ignored; only the saved run counts
    r = c.post('/api/backtests/apply', json={'run_id': run_id, 'changes': {'stop_loss_pct': 0.5}})
    assert r.status_code == 200, r.get_json()
    saved = json.loads(settings_file.read_text())
    assert saved['strategy'] == data['latest']['recommendation']['changes']['strategy']
    assert saved['stop_loss_pct'] != 0.5
    assert c.get('/api/backtests').get_json()['history'][0]['applied']['automatic'] is False
    assert c.post('/api/backtests/apply', json={'run_id': run_id}).status_code == 409  # already changed


@pytest.mark.parametrize('body', [None, [], {}, {'run_id': '1'}, {'run_id': True}])
def test_api_apply_refuses_bad_input(load_app, body):
    m, c, _ = load_app()
    assert c.post('/api/backtests/apply', json=body).status_code == 400


def test_api_apply_unknown_run(load_app):
    m, c, _ = load_app()
    assert c.post('/api/backtests/apply', json={'run_id': 99}).status_code == 404


def test_api_run_now_starts_one_test(load_app, monkeypatch):
    m, c, _ = load_app()
    monkeypatch.setattr(m.TESTER, 'start', lambda: None)
    assert c.post('/api/backtests/run').status_code == 202
    assert c.post('/api/backtests/run').status_code == 409


def test_backtest_routes_need_a_login(load_app):
    m, c, _ = load_app(password='correct horse')
    assert c.get('/backtests').status_code == 302
    assert c.get('/api/backtests').status_code in (302, 401)
    for path in ('/api/backtests/run', '/api/backtests/apply'):
        assert c.post(path, json={'run_id': 1}).status_code in (302, 401)


def test_preferences_are_saved_through_settings(load_app):
    m, c, _ = load_app()
    assert c.post('/api/settings', json={'preferences': {'risk_tolerance': 'conservative'}}).status_code == 200
    assert c.get('/api/backtests').get_json()['preferences']['risk_tolerance'] == 'conservative'
    assert c.post('/api/settings', json={'preferences': {'risk_tolerance': 'x'}}).status_code == 400
    assert c.post('/api/settings', json={'auto_apply_backtest': 'false'}).status_code == 400
