"""Strategies side by side: fixed setups on pretend money, calculated again every trading day."""

import copy
import datetime as dt

import pytest
from test_app_security import load_app  # noqa: F401  (fixture)
from test_backtest import related_prices
from test_swing import make_runner

from tradingbot.autotest import StrategyTester
from tradingbot.backtest import run_backtest
from tradingbot.comparison import MAX_SETUPS, NEEDED_DAYS, calculate, first_day, freeze, options
from tradingbot.comparison_keeper import ComparisonKeeper
from tradingbot.market_clock import ET, MarketClock
from tradingbot.optimizer import to_bars
from tradingbot.settings import SettingsFile, default_settings
from tradingbot.storage import Store

CLOCK = MarketClock()
CHOSEN = ['rsi', 'core_trend', 'sma']
SETTINGS = {**default_settings(), 'stocks': ['A', 'B', 'C'], 'timeframe': 'swing', 'strategy': 'bollinger'}


def prices(days=500, seed=5):
    steps = related_prices(seed, days)
    return {s: [(ts.date(), p[s]) for ts, p in steps] for s in 'ABC'}


CLOSES = prices()
DAYS = [day for day, _ in CLOSES['A']]


def started(day, settings=SETTINGS, chosen=CHOSEN, version=1):
    frozen, problem = freeze(settings, chosen, CLOCK, dt.datetime.combine(day, dt.time(10, 0), ET), version)
    assert problem is None
    assert frozen['start'] == day.isoformat()
    return frozen


def through(day, closes=CLOSES):
    return {s: [bar for bar in bars if bar[0] <= day] for s, bars in closes.items()}


# ---------------- the calculation ----------------
def test_each_line_is_the_backtest_of_the_days_since_the_start():
    frozen = started(DAYS[-120])
    report = calculate(frozen, CLOSES, CLOCK)
    assert report['days'] == 120 and report['through'] == DAYS[-1].isoformat() and report['waiting'] is None
    assert [row['key'] for row in report['rows']] == ['first', 'second', 'third', 'held']
    for setup, row in zip(frozen['setups'], report['rows']):
        replay = run_backtest(
            to_bars(CLOSES, ['A', 'B', 'C']),
            {**setup['settings'], 'max_daily_loss_pct': 0},
            10_000,
            trade_days=set(DAYS[-120:]),
        )
        assert row['total_return'] == pytest.approx(replay['total_return'], abs=1e-6)
        assert row['max_drawdown'] == pytest.approx(replay['max_drawdown'], abs=1e-6)
        assert (row['trades'], row['finished']) == (replay['trades'], replay['round_trips'])
        assert all(t['time'][:10] >= frozen['start'] for t in replay['trade_list'])
    assert any(row['trades'] for row in report['rows'][:3])
    held = sum(bars[-1][1] / bars[-120][1] - 1 for bars in CLOSES.values()) / 3
    assert report['rows'][3]['total_return'] == pytest.approx(held)
    assert report['points'][-1]['held'] == pytest.approx(1 + held, abs=1e-4)


def test_later_days_do_not_change_earlier_results():
    frozen = started(DAYS[-120])
    before = calculate(frozen, through(DAYS[-41]), CLOCK)
    after = calculate(frozen, CLOSES, CLOCK)
    assert before['days'] == 80
    assert before['points'] == after['points'][:80]


def test_the_first_day_is_one_whose_close_is_still_to_come():
    def at(*moment):
        return first_day(CLOCK, dt.datetime(*moment, tzinfo=ET))

    assert at(2026, 12, 1, 15, 59) == dt.date(2026, 12, 1)
    assert at(2026, 12, 1, 16, 0) == dt.date(2026, 12, 2)
    assert at(2026, 11, 27, 13, 0) == dt.date(2026, 11, 30)  # the market closed early, then a weekend
    assert at(2026, 12, 24, 14, 0) == dt.date(2026, 12, 28)  # early close, Christmas, weekend


def test_a_missing_close_holds_the_day_back():
    frozen = started(DAYS[-10])
    closes = {**CLOSES, 'B': [bar for bar in CLOSES['B'] if bar[0] != DAYS[-3]]}
    report = calculate(frozen, closes, CLOCK)
    assert report['through'] == DAYS[-4].isoformat() and report['days'] == 7
    assert report['waiting'] == {'day': DAYS[-3].isoformat(), 'stocks': ['B']}
    nothing = calculate(frozen, {**CLOSES, 'B': []}, CLOCK)
    assert nothing['days'] == 0 and nothing['rows'] == [] and nothing['waiting']['stocks'] == ['B']
    assert calculate(frozen, through(DAYS[-11]), CLOCK)['waiting'] is None  # the start is still to come


def test_it_says_too_early_until_there_is_enough():
    early = calculate(started(DAYS[-(NEEDED_DAYS - 1)]), CLOSES, CLOCK)
    assert early['status'] == 'early' and f'{NEEDED_DAYS - 1} so far' in early['message']
    assert all(row['ratio'] is None for row in early['rows'])
    slow = calculate(started(DAYS[-100], chosen=['rsi', 'long_term']), CLOSES, CLOCK)
    assert slow['status'] == 'early' and 'finished trades' in slow['message']


def test_a_lead_is_called_only_when_it_is_sure_enough():
    quick = {**SETTINGS, 'swing_sma_days': 5, 'swing_buffer': 0.01, 'bb_period': 10, 'bb_std': 1}
    frozen = started(DAYS[60], quick, ['current', 'sma'])
    report = calculate(frozen, CLOSES, CLOCK)
    bar = frozen['preferences']['confidence']
    assert report['status'] == ('clear' if report['chance'] >= bar else 'unsure')
    always = calculate({**frozen, 'preferences': {**frozen['preferences'], 'confidence': 0.0}}, CLOSES, CLOCK)
    never = calculate({**frozen, 'preferences': {**frozen['preferences'], 'confidence': 1.01}}, CLOSES, CLOCK)
    assert (always['status'], never['status']) == ('clear', 'unsure')
    assert always['chance'] == report['chance']


def test_what_can_be_compared():
    offered = options(SETTINGS)
    assert next(iter(offered)) == 'current' and 'buy_hold' not in offered and 'bollinger' not in offered
    assert {key for key, option in offered.items() if option['suggested']} == {'rsi', 'core_trend', 'long_term'}
    paper = {**SETTINGS, 'strategy': 'rsi', 'rsi_period': 21, 'rsi_buy_below': 35, 'rsi_sell_above': 65}
    assert options(paper)['current']['suggested'] and 'rsi' not in options(paper)
    assert 'current' not in options({**SETTINGS, 'timeframe': 'intraday'})
    now = dt.datetime(2026, 12, 1, 10, 0, tzinfo=ET)
    for bad in (
        None,
        'rsi',
        [],
        ['rsi'],
        ['rsi', 'rsi'],
        ['rsi', 'nope'],
        ['rsi', 7],
        ['rsi', ['sma']],
        list(offered)[: MAX_SETUPS + 1],
    ):
        assert freeze(SETTINGS, bad, CLOCK, now, 1)[1], bad


# ---------------- kept up to date ----------------
class World:
    """A keeper on a movable clock, with closes up to the last finished day."""

    def __init__(self, folder, settings=SETTINGS):
        self.file = SettingsFile(str(folder / 'bot_settings.json'))
        self.file.save(dict(settings))
        self.store = Store(str(folder / 'db.sqlite3'))
        self.at = dt.datetime.combine(DAYS[-30], dt.time(10, 0), ET)
        self.available = CLOSES
        self.asked = 0
        self.keeper = self.restart()

    def restart(self, version=1):
        self.keeper = ComparisonKeeper(self.store, self.file, self, now=lambda: self.at, version=version)
        return self.keeper

    def closes(self, symbol, extra_holidays=()):
        self.asked += 1
        return [bar for bar in self.available[symbol] if bar[0] <= self.at.date()]

    def evening(self, day):
        self.at = dt.datetime.combine(day, dt.time(17, 0), ET)
        self.keeper.update()
        return self.newest()

    def newest(self):
        return self.keeper.report()['newest']


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_nothing_starts_by_itself(world):
    world.keeper.update()
    assert world.newest() is None and world.asked == 0


def test_it_counts_every_day_also_those_it_was_switched_off(world):
    assert world.keeper.start(CHOSEN) is None
    world.keeper.update()
    assert world.newest()['result'] is None and world.asked == 0  # its first close is still to come
    assert world.evening(DAYS[-30])['result']['days'] == 1
    asked = world.asked
    world.keeper.update()
    assert world.asked == asked  # done for today
    world.restart()
    shown = world.evening(DAYS[-20])
    assert shown['result']['days'] == 11 and shown['running']
    assert shown['result'] == calculate(started(DAYS[-30]), through(DAYS[-20]), CLOCK)


def test_later_settings_do_not_change_a_running_comparison(world):
    world.keeper.start(CHOSEN)
    before = copy.deepcopy(world.store.comparisons()[0]['setup'])
    world.file.update(stocks=['A'], stop_loss_pct=0.5, max_cash_per_stock=0.9, rsi_period=3, trading_halted=True)
    result = world.evening(DAYS[-1])['result']
    assert world.store.comparisons()[0]['setup'] == before
    assert result == calculate(started(DAYS[-30]), CLOSES, CLOCK)


def test_missing_prices_never_shorten_a_result(world):
    world.keeper.start(CHOSEN)
    world.evening(DAYS[-10])
    world.available = {**CLOSES, 'B': []}
    assert world.evening(DAYS[-9])['result']['days'] == 21
    world.available = CLOSES
    assert world.evening(DAYS[-9])['result']['days'] == 22


def test_a_new_version_stops_the_old_one_without_rewriting_it(world):
    world.keeper.start(CHOSEN)
    before = world.evening(DAYS[-10])['result']
    world.restart(version=2)
    shown = world.evening(DAYS[-5])
    assert shown['outdated'] and not shown['running'] and shown['result'] == before
    assert world.keeper.start(CHOSEN) is None  # nothing to replace: it had stopped
    assert world.keeper.report()['earlier'][0]['result'] == before


def test_a_running_comparison_is_replaced_only_on_request(world):
    world.keeper.start(CHOSEN)
    assert 'already running' in world.keeper.start(['rsi', 'sma'])
    result = world.evening(DAYS[-10])['result']
    assert world.keeper.start(['rsi', 'sma'], replace=True) is None
    report = world.keeper.report()
    assert len(report['newest']['setups']) == 2 and report['newest']['result'] is None
    world.evening(DAYS[-5])
    assert world.keeper.report()['earlier'][0]['result'] == result


def test_a_failure_is_tried_again_and_does_not_stop_the_strategy_tests(world, monkeypatch):
    world.keeper.start(CHOSEN)
    world.at = dt.datetime.combine(DAYS[-20], dt.time(17, 0), ET)
    calls = []

    def broken():
        calls.append('broken')
        raise OSError('disk full')

    tester = StrategyTester(None, world.file, world.store, lambda: None, also=(broken, world.keeper.update))
    monkeypatch.setattr(tester, 'check', lambda: calls.append('check'))
    monkeypatch.setattr(tester._wake, 'wait', lambda seconds: len(calls) >= 4 and tester._stop.set())
    tester._loop()
    assert calls == ['check', 'broken'] * 2
    assert world.newest()['result']['days'] == 11


def test_the_bot_is_left_alone(tmp_path):
    """Its book, journal, paper days, settings and halt are the same after a comparison ran."""
    world = World(tmp_path, {**SETTINGS, 'trading_halted': True})
    runner = make_runner(tmp_path, None, {**SETTINGS, 'trading_halted': True})
    runner.paper.start(5_000, world.at)
    runner.paper.buy('A', 3, 100)
    world.store = runner.store
    world.restart()

    def everything():
        store = runner.store
        return store.trades(), store.paper_days(), store.get_json('paper_portfolio'), store.events(), world.file.load()

    before = copy.deepcopy(everything())
    world.keeper.start(CHOSEN)
    assert world.evening(DAYS[-1])['result']['days'] == 30
    assert everything() == before
    runner.paper.reset(5_000)  # and starting the paper portfolio over keeps the comparison
    assert world.newest()['result']['days'] == 30


# ---------------- the page ----------------
def test_the_page_starts_and_shows_it(load_app):
    m, c, _ = load_app()
    report = c.get('/api/comparisons').get_json()
    assert report['newest'] is None and report['earlier'] == []
    assert 'settings' not in report['options'][0]
    for bad in (None, [], {}, {'strategies': ['rsi']}, {'strategies': ['rsi', '<b>']}):
        r = c.post('/api/comparisons', json=bad)
        assert r.status_code == 400 and r.get_json()['message']
    assert c.post('/api/comparisons', json={'strategies': ['rsi', 'core_trend']}).get_json()['success']
    assert c.post('/api/comparisons', json={'strategies': ['rsi', 'sma'], 'replace': 'yes'}).status_code == 400
    shown = c.get('/api/comparisons').get_json()['newest']
    assert shown['running'] and [s['key'] for s in shown['setups']] == ['first', 'second']
    assert m.RUNNER.mode == 'PAPER' and not m.RUNNER.running


def test_an_older_database_gets_the_table(tmp_path):
    path = str(tmp_path / 'old.sqlite3')
    store = Store(path)
    store.record_trade(dt.datetime.now(ET), 'A', 'BUY', 1, 10)
    store._db.execute('DROP TABLE comparisons')
    store.close()
    again = Store(path)
    assert again.comparisons() == [] and len(again.trades()) == 1
