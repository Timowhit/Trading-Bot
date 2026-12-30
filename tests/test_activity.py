"""The activity record: what is written down when something changes, and the page that shows it."""

import json
import sqlite3

import pytest
from test_app_security import load_app, login  # noqa: F401  (fixture)
from test_automation import bot  # noqa: F401  (fixture)

from tradingbot.activity import KINDS, LABELS, NOT_DESCRIBED, PREFERENCE_LABELS, change_events, describe_settings_change
from tradingbot.autotest import apply_recommendation, settings_hash
from tradingbot.market_clock import MarketClock
from tradingbot.settings import default_settings


@pytest.fixture
def web(load_app):
    m, c, _ = load_app(password='correct-horse')
    login(c, 'correct-horse')
    return m, c


def recorded(module, *kinds):
    return [(e['kind'], e['detail']) for e in reversed(module.STORE.events(kinds=list(kinds) or None))]


def changed(**changes):
    return describe_settings_change(default_settings(), {**default_settings(), **changes})


# ---------------- describing a change ----------------
def test_changes_are_described_in_the_units_the_user_sees():
    assert changed(stop_loss_pct=0.03) == ['Stop-loss: 5% to 3%']
    assert changed(max_daily_loss_pct=0) == ['Daily loss limit: 5% to off']
    assert changed(limit_offset_pct=0.0025) == ['Limit order offset: 0.1% to 0.25%']
    assert changed(pdt_guard=False) == ['Day-trade guard: on to off']
    assert changed(stocks=['QQQ', 'SPY', 'VOO', 'V', 'AAPL']) == ['Stocks: added AAPL and removed HOOD']
    assert changed(strategy='rsi')[0].startswith('Strategy: ')
    assert changed(preferences={**default_settings()['preferences'], 'risk_tolerance': 'aggressive'}) == [
        'Risk preference: Balanced to Aggressive'
    ]
    assert changed(custom_presets={'a': {'name': 'Mine'}}) == ['Your presets: added Mine']


def test_every_setting_and_preference_has_a_readable_name():
    """A new setting without one would be recorded as a bare key, without its values."""
    special = {'stocks', 'extra_market_holidays', 'custom_presets', 'preferences'}
    assert not set(default_settings()) - set(LABELS) - set(NOT_DESCRIBED) - special
    assert set(default_settings()['preferences']) == set(PREFERENCE_LABELS)


def test_an_unknown_setting_is_recorded_without_its_value():
    assert changed(webhook='https://example.invalid/secret') == ['webhook changed']


@pytest.mark.parametrize(
    'odd',
    [
        {'stop_loss_pct': 'lots'},
        {'stocks': 7},
        {'preferences': 'x'},
        {'custom_presets': [1]},
        {'strategy': ['sma']},
        {'preferences': {'risk_tolerance': []}},
    ],
)
def test_odd_values_are_still_recorded(odd):
    assert changed(**odd)


def test_saving_without_a_change_records_nothing():
    assert change_events(default_settings(), {**default_settings(), 'strategy_applied_at': 'now'}) == []


# ---------------- everything that must be recorded ----------------
def test_a_settings_save_is_recorded_once_with_old_and_new_values(web):
    m, c = web
    for _ in range(2):  # the page sends every field each time, and an empty list of presets
        assert c.post('/api/settings', json={'stop_loss_pct': 0.03, 'sma_window': 12, 'custom_presets': {}}).get_json()[
            'success'
        ]
    assert recorded(m) == [('settings', 'Stop-loss: 5% to 3%')]


def test_a_refused_settings_save_is_not_recorded(web):
    m, c = web
    assert c.post('/api/settings', json={'stop_loss_pct': 9}).status_code == 400
    assert recorded(m) == []


def test_presets_start_stop_halt_resume_mode_and_reset_are_recorded(web, monkeypatch):
    m, c = web
    monkeypatch.setattr(m.RUNNER, 'run', lambda: None)  # "running" without a loop
    c.post('/api/apply-strategy', json={'strategy': 'volatile'})
    c.post('/api/bot/start')
    c.post('/api/bot/stop')
    c.post('/api/bot/start')
    c.post('/api/bot/halt')
    c.post('/api/bot/resume')
    m.RUNNER.set(running=False)
    c.post('/api/trading-mode', json={'mode': 'paper'})
    c.post('/api/paper/reset', json={'starting_cash': 5000})
    events = recorded(m)
    assert [kind for kind, _ in events] == [
        'settings', 'auto_on', 'auto_off', 'auto_on', 'halt', 'resume', 'mode', 'reset',
    ]  # fmt: skip
    assert 'Preset: none to volatile' in events[0][1] and events[-1][1] == 'Started over with $5,000.00'


def test_a_strategy_switched_by_a_backtest_says_so(web):
    m, _ = web
    run = {
        'settings_hash': settings_hash(m.SETTINGS.load()),
        'verdict': 'switch',
        'tested_through': '2026-12-24',
        'recommendation': {'changes': {'stop_loss_pct': 0.08}, 'description': 'x'},
    }
    run['id'] = m.STORE.record_backtest(MarketClock.now(), run)
    assert apply_recommendation(m.SETTINGS, m.STORE, run, automatic=True) is None
    assert recorded(m) == [('settings', 'Switched by the automatic backtest. Stop-loss: 5% to 8%')]


def test_the_browser_cannot_say_who_made_a_change(web):
    m, c = web
    c.post('/api/settings', json={'changed_by': 'The bank', 'self': 1, 'stop_loss_pct': 0.03})
    assert recorded(m) == [('settings', 'Stop-loss: 5% to 3%; changed_by changed; self changed')]


def test_a_stop_says_why(bot):
    b = bot()
    b.play(100, lambda: b.settings.update(sma_window=4), 100)
    assert [(e['kind'], e['detail']) for e in reversed(b.store.events()) if e['kind'] == 'stop'] == [
        ('stop', 'To start again with the changed settings'),
        ('stop', ''),
    ]


def test_a_failed_login_is_recorded_once(bot):
    b = bot()
    b.runner.login_check = lambda: 'Not authenticated'
    b.play(100)
    b.play(100)
    assert [(e['kind'], e['detail']) for e in b.store.events()] == [('problem', 'Not authenticated')]


# ---------------- a record that cannot be written ----------------
def broken(*args, **kwargs):
    raise sqlite3.OperationalError('disk full')


def test_a_halt_holds_and_is_announced_when_it_cannot_be_recorded(bot, monkeypatch):
    b = bot()
    monkeypatch.setattr(b.store, 'record_event', broken)
    b.runner.halt('Kill switch')
    assert b.settings.load()['trading_halted']['reason'] == 'Kill switch'
    assert [event for event, _ in b.sent] == ['halt']


def test_a_settings_change_is_kept_when_it_cannot_be_recorded(web, monkeypatch):
    m, c = web
    monkeypatch.setattr(m.STORE, 'record_event', broken)
    assert c.post('/api/settings', json={'stop_loss_pct': 0.03}).get_json()['success']
    m.SETTINGS.on_change = broken
    assert c.post('/api/settings', json={'stop_loss_pct': 0.02}).get_json()['success']
    assert m.SETTINGS.load()['stop_loss_pct'] == 0.02


# ---------------- reading it ----------------
def test_activity_pages_filters_and_names_events(web):
    m, c = web
    for i in range(5):
        m.RUNNER.record_event('settings', f'change {i}')
        m.RUNNER.record_event('halt', f'halt {i}')
    first = c.get('/api/activity?limit=3').get_json()
    assert [e['detail'] for e in first['events']] == ['halt 4', 'change 4', 'halt 3'] and first['more']
    assert first['events'][0]['title'] == 'Trading halted'
    rest = c.get(f'/api/activity?limit=7&before={first["events"][-1]["id"]}').get_json()
    assert len(rest['events']) == 7 and not rest['more']
    halts = c.get('/api/activity?group=bot').get_json()['events']
    assert {e['kind'] for e in halts} == {'halt'} and len(halts) == 5
    assert c.get('/api/activity?limit=x&before=y&group=z').status_code == 200


def test_no_password_or_token_reaches_the_record(web):
    m, c = web
    c.post('/api/settings', json={'dashboard_password': 'hunter22', 'stop_loss_pct': 0.03})
    assert 'hunter22' not in json.dumps(m.STORE.events())


def test_every_event_the_code_records_has_a_title():
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    sources = [*(root / 'tradingbot').rglob('*.py'), root / 'Trading_Bot_Dashboard.py']
    text = ''.join(p.read_text(encoding='utf-8') for p in sources)
    used = set(re.findall(r"(?:record_event|on_event|_record_or_fail)\(\s*'(\w+)'", text))
    assert len(used) > 8 and used <= set(KINDS)
