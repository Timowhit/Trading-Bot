"""The paper run against a backtest of the same days (condition 2 for real orders)."""

import datetime as dt

import pytest
from test_app_security import load_app  # noqa: F401  (fixture)
from test_backtest import play_bot, related_prices
from test_swing import make_runner

from tradingbot.market_clock import MarketClock
from tradingbot.paper_check import NEEDED_DAYS, compare, day_record, latest_run
from tradingbot.settings import default_settings
from tradingbot.storage import Store

CLOCK = MarketClock()
SETTINGS = {
    'timeframe': 'swing',
    'strategy': 'rsi',
    'rsi_period': 5,
    'rsi_buy_below': 35,
    'rsi_sell_above': 60,
    'stop_loss_pct': 0.08,
    'preferences': {'max_drawdown_pct': 0.9},
}


@pytest.fixture
def run(tmp_path, monkeypatch):
    """A paper run by the real bot loop: (saved days, journal, closes by symbol)."""
    before_close = dt.timedelta(minutes=10)
    steps = [(CLOCK.session(ts.date())[1] - before_close, prices) for ts, prices in related_prices(1, days=200)]
    journal, _ = play_bot(tmp_path, monkeypatch, steps, SETTINGS, 10_000.0, daily=True, waits=True)
    store = Store.next_to(str(tmp_path / 'bot_settings.json'))
    closes = {s: [(ts.date(), prices[s]) for ts, prices in steps[:-1]] for s in 'ABC'}
    return store.paper_days(), journal, closes


def test_the_real_loop_matches_the_backtest_from_any_day(run):
    """Also when the count starts in the middle, with stocks already held and earlier prices to learn from."""
    days, journal, closes = run
    held_at_start = set()
    for first in (0, 60, 90, 120, 150):
        report = compare(days[first:], journal, closes, CLOCK)
        assert report['status'] == 'matched', report['message']
        assert report['days'] == len(days) - first and report['missed_days'] == 0
        assert report['paper_trades'] == report['backtest_trades'] == report['matched'] > 0
        for row in report['rows']:
            assert row['paper'] == pytest.approx(row['backtest'])
        held_at_start.add(bool(days[first][1]['positions']))
    assert held_at_start == {True, False}


def test_a_trade_on_one_side_only_is_a_mismatch(run):
    days, journal, closes = run
    missing = compare(days, journal[1:], closes, CLOCK)
    assert missing['status'] == 'mismatch' and missing['rows'][-1]['result'] == 'backtest_only'
    day = dt.datetime.combine(days[30][0], dt.time(15, 45)).astimezone().isoformat()
    extra = {'ts': day, 'symbol': 'ZZZ', 'side': 'BUY', 'shares': 1, 'price': 5, 'reason': 'x'}
    report = compare(days, [*journal, extra], closes, CLOCK)
    assert report['status'] == 'mismatch'
    assert [r['symbol'] for r in report['rows'] if r['result'] == 'paper_only'] == ['ZZZ']


def test_a_trade_of_another_size_is_a_mismatch(run):
    days, journal, closes = run
    changed = [{**journal[0], 'shares': journal[0]['shares'] * 2}, *journal[1:]]
    report = compare(days, changed, closes, CLOCK)
    assert report['status'] == 'mismatch' and report['rows'][-1]['result'] == 'size'
    nearly = [{**journal[0], 'shares': journal[0]['shares'] + 1}, *journal[1:]]
    assert compare(days, nearly, closes, CLOCK)['status'] == 'matched'


def test_closing_prices_unlike_those_the_bot_saw_are_not_hidden(run):
    """A price that jumps between the decision and the close can make the backtest trade differently."""
    days, journal, closes = run
    bought = next(t for t in reversed(journal) if t['side'] == 'BUY')
    day = dt.datetime.fromisoformat(bought['ts']).date()
    jumped = [(d, close * 1.2 if d == day else close) for d, close in closes[bought['symbol']]]
    report = compare(days, journal, {**closes, bought['symbol']: jumped}, CLOCK)
    assert report['status'] == 'mismatch'
    row = next(r for r in report['rows'] if r['result'] == 'paper_only')
    assert row['price_seen'] and row['bot_said']


def test_too_early_to_call_it_a_match(run):
    days, journal, closes = run
    short = compare(days[-(NEEDED_DAYS - 1) :], journal, closes, CLOCK)
    assert short['status'] == 'running' and '1 more trading day' in short['message']
    quiet = compare(days[:NEEDED_DAYS], [], {s: [(d, 100.0) for d, _ in c] for s, c in closes.items()}, CLOCK)
    assert quiet['status'] == 'running' and 'one buy with its sale' in quiet['message']  # no trade proves nothing


def test_days_the_bot_missed_are_counted_and_not_traded(run):
    days, journal, closes = run
    traded = {dt.datetime.fromisoformat(t['ts']).date() for t in journal}
    quiet = [d for d in days if d[0] not in traded][40:42]
    report = compare([d for d in days if d not in quiet], journal, closes, CLOCK)
    assert report['status'] == 'matched' and report['missed_days'] == 2 and report['days'] == len(days) - 2


def test_changed_settings_or_stocks_start_a_new_count(run):
    days, _, _ = run
    for change in ({'settings': {'strategy': 'sma'}}, {'stocks': ['A']}):
        changed = [*days[:-3], *((day, {**record, **change}) for day, record in days[-3:])]
        assert len(latest_run(changed)) == 3
    assert latest_run([]) == [] and latest_run(days)[0][0] == days[0][0]


def test_nothing_is_claimed_without_a_run_or_prices(run):
    days, journal, closes = run
    empty = compare([], journal, closes, CLOCK)
    assert empty['status'] == 'not_started' and empty['days'] == empty['paper_trades'] == 0
    assert compare(days, journal, {**closes, 'B': []}, CLOCK)['status'] == 'unavailable'
    gap = [bar for bar in closes['B'] if bar[0] != days[50][0]]
    assert compare(days, journal, {**closes, 'B': gap}, CLOCK)['status'] == 'unavailable'
    today = {s: bars[:-1] for s, bars in closes.items()}  # the last day's close is not in yet
    assert compare(days[-1:], journal, today, CLOCK)['status'] == 'running'
    sold_off = [(day, {**record, 'stocks': ['A', 'B']}) for day, record in days]
    held = [d for d in sold_off if 'C' in d[1]['positions']]
    assert compare(held[:1], journal, closes, CLOCK)['status'] == 'unavailable'


def test_only_settings_a_replay_needs_are_saved():
    settings = {**default_settings(), 'pdt_state': {'secret': 1}, 'custom_presets': {}}
    saved = day_record(settings, ['A'], {'cash': 1.0, 'positions': {}}, {}, {})['settings']
    assert 'stop_loss_pct' in saved and not {'pdt_state', 'custom_presets', 'trading_mode'} & saved.keys()


def test_a_day_is_saved_once_and_a_paper_reset_clears_them(tmp_path):
    store = Store(str(tmp_path / 'db.sqlite3'))
    day = dt.date(2027, 1, 4)
    store.record_paper_day(day, {'cash': 1})
    store.record_paper_day(day, {'cash': 2})
    assert store.paper_days() == [(day, {'cash': 1})]
    store.reset_paper_history()
    assert store.paper_days() == []


def test_a_day_that_cannot_be_saved_does_not_repeat_the_decision(tmp_path, monkeypatch):
    """The journal must hold the same trades as in a run where saving works."""
    before_close = dt.timedelta(minutes=10)
    steps = [(CLOCK.session(ts.date())[1] - before_close, prices) for ts, prices in related_prices(1, days=60)]
    journals = []
    for name in ('works', 'fails'):
        folder = tmp_path / name
        folder.mkdir()
        if name == 'fails':

            def broken(self, day, record):
                raise OSError('disk full')

            monkeypatch.setattr(Store, 'record_paper_day', broken)
        journal, _ = play_bot(folder, monkeypatch, steps, SETTINGS, 10_000.0, daily=True, waits=True)
        journals.append([(t['ts'], t['symbol'], t['side'], t['shares']) for t in journal])
    assert journals[0] == journals[1] and journals[0]


def test_a_real_account_is_not_saved_as_a_paper_day(tmp_path):
    runner = make_runner(tmp_path, None)
    runner._record_paper_day(None, None, dt.date(2027, 1, 4))  # what _paper_book gives for a real account
    assert runner.store.paper_days() == []


def test_the_page_asks_only_for_the_stocks_of_the_run(load_app, monkeypatch, run):
    m, c, _ = load_app()
    assert c.get('/api/performance/paper-check').get_json()['status'] == 'not_started'
    days, journal, closes = run
    for day, record in days:
        m.STORE.record_paper_day(day, record)
    for t in reversed(journal):
        moment = dt.datetime.fromisoformat(t['ts'])
        m.STORE.record_trade(moment, t['symbol'], t['side'], t['shares'], t['price'], t['reason'])
    asked = []
    monkeypatch.setattr(m.SERVICES.price_history, 'closes', lambda s, holidays: asked.append(s) or closes[s])
    report = c.get('/api/performance/paper-check').get_json()
    assert report['status'] == 'matched' and asked == ['A', 'B', 'C']
    assert 'paperCheck' in c.get('/performance').get_data(as_text=True)
