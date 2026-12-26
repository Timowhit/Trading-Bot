"""The suggested next steps on Home: what is suggested, when, and that they only point somewhere."""

import pytest
from test_app_security import load_app  # noqa: F401  (pytest fixture)

from tradingbot.autotest import settings_hash
from tradingbot.next_steps import MAX_STEPS, next_steps
from tradingbot.optimizer import in_use
from tradingbot.settings import default_settings

CHANNELS = ['ntfy']


def settings(**changes):
    return {**default_settings(), 'stocks': ['QQQ', 'SPY', 'AAPL'], 'max_daily_loss_pct': 0.05, **changes}


def part(annual_return):
    return {'stats': {'annual_return': annual_return}}


def run(verdict='switch', **parts):
    return {'verdict': verdict, 'tested': part(0.071), 'current': part(0.037), 'buy_and_hold': part(0.178), **parts}


def titles(*args):
    return [step['title'] for step in next_steps(*args)]


def test_nothing_to_suggest():
    assert next_steps(settings(), None, False, CHANNELS) == []


def test_a_recommendation_is_shown_next_to_buy_and_hold():
    """The market did better here, and the owner must see that before switching."""
    (step,) = next_steps(settings(), run(), True, CHANNELS)
    assert step['href'] == '/backtests'
    assert (
        step['text']
        == 'On prices it had not seen it made 7.1% a year, against 3.7% for yours and 17.8% for buy and hold.'
    )


def test_a_recommendation_without_a_comparable_current_strategy():
    (step,) = next_steps(settings(), run(current={'stats': None}), True, CHANNELS)
    assert step['text'].endswith('7.1% a year, against 17.8% for buy and hold.')


@pytest.mark.parametrize('verdict,current', [('keep', True), ('insufficient_data', True), ('switch', False)])
def test_no_recommendation_that_cannot_be_used(verdict, current):
    assert next_steps(settings(), run(verdict), current, CHANNELS) == []


def test_missing_protection_is_suggested():
    assert titles(settings(max_daily_loss_pct=0), None, False, []) == ['The daily loss limit is off', 'Alerts are off']


def test_few_stocks_only_matter_for_the_shorter_styles():
    assert titles(settings(stocks=['QQQ']), None, False, CHANNELS) == ['The bot watches only 1 stock']
    one_fund = settings(stocks=['VTI'], strategy='buy_hold', timeframe='swing')
    assert next_steps(one_fund, None, False, CHANNELS) == []


def test_at_most_three_and_the_most_useful_first():
    everything = settings(stocks=['QQQ'], max_daily_loss_pct=0, auto_backtest=False)
    steps = next_steps(everything, run(), True, [])
    assert len(steps) == MAX_STEPS and steps[0]['href'] == '/backtests'


def test_the_route_reads_the_saved_test_and_changes_nothing(load_app, monkeypatch):
    m, c, _ = load_app()
    before = m.SETTINGS.load()
    saved = {**run(), 'settings_hash': settings_hash(before)}
    monkeypatch.setattr(m.STORE, 'latest_backtest', lambda: saved)
    first = c.get('/api/next-steps').get_json()['steps'][0]
    assert first['href'] == '/backtests'
    assert m.SETTINGS.load() == before
    saved['settings_hash'] = 'from other settings'
    assert '/backtests' not in [step['href'] for step in c.get('/api/next-steps').get_json()['steps']]


def test_in_use_names_the_style_and_never_shows_daily_numbers_for_intraday():
    daily = in_use(settings(timeframe='swing', strategy='rsi', rsi_period=21, stop_loss_pct=0.08))
    assert daily['name'] == 'Daily swing'
    assert '21 days' in daily['details'] and '8% stop-loss · 3 stocks' in daily['details']
    intraday = in_use(settings(timeframe='intraday', strategy='sma', stop_loss_pct=0))
    assert intraday['name'] == 'Intraday'
    assert 'days' not in intraday['details'] and 'no stop-loss' in intraday['details']
