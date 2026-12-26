"""Suggested stocks and funds: honest ranking, what is left out, failures and the API."""

import datetime as dt
import math
import random
import threading

import pytest
from test_app_security import load_app  # noqa: F401  (fixture)
from test_optimizer import trading_days

from tradingbot.autotest import PricesUnavailable
from tradingbot.market_clock import ET
from tradingbot.settings import default_settings
from tradingbot.suggestions import CANDIDATES, CHECK_DAYS, SHOWN_PER_KIND, StockFinder, suggest

DAYS = trading_days(1100)
LONG = {**default_settings(), 'timeframe': 'swing', 'strategy': 'buy_hold', 'stop_loss_pct': 0}
FUNDS = [s for s, (_, kind) in CANDIDATES.items() if kind == 'fund']
STOCKS = [s for s, (_, kind) in CANDIDATES.items() if kind == 'stock']


def walk(seed, drift, days=DAYS, start=100.0):
    rng = random.Random(seed)
    price, closes = start, []
    for day in days:
        price *= 1 + drift + rng.gauss(0, 0.006)
        closes.append((day, price))
    return closes


def market(symbols=(*FUNDS[:8], *STOCKS[:8])):
    """Independent random walks; the first of each kind rises the most."""
    return {s: walk(i, 0.0012 - 0.0001 * (i % 8)) for i, s in enumerate(symbols)}


def symbols(result):
    return [pick['symbol'] for pick in result['picks']]


def test_candidates_are_valid_tickers():
    from tradingbot.settings import validate_risk_settings

    assert validate_risk_settings({**default_settings(), 'stocks': list(CANDIDATES)}) is None
    assert {kind for _, kind in CANDIDATES.values()} == {'fund', 'stock'}


def test_picks_are_ranked_and_limited_per_kind():
    result = suggest(market(), LONG)
    scores = [pick['ranked']['score'] for pick in result['picks']]
    assert scores == sorted(scores, reverse=True)
    kinds = [pick['kind'] for pick in result['picks']]
    assert kinds.count('fund') == kinds.count('stock') == SHOWN_PER_KIND
    assert result['compared'] == 16 and result['strategy'].startswith('Buy and hold')


def test_the_last_year_never_changes_the_ranking():
    history = market()
    changed = {
        s: closes[:-CHECK_DAYS] + [(d, c * 0.3) for d, c in closes[-CHECK_DAYS:]] for s, closes in history.items()
    }
    before, after = suggest(history, LONG), suggest(changed, LONG)
    assert [p['ranked'] for p in before['picks']] == [p['ranked'] for p in after['picks']]
    assert before['picks'][0]['check'] != after['picks'][0]['check']  # but it is shown
    assert after['group']['picks'] < 0 < before['group']['picks']


def test_the_strategy_decides_what_suits():
    """Up and down in waves suits buying dips; holding gains nothing there."""
    history = market()
    waves = [(day, 100 * (1 + 0.12 * math.sin(i / 8))) for i, day in enumerate(DAYS)]
    history['KO'] = waves
    dips = {**LONG, 'strategy': 'sma', 'swing_sma_days': 50, 'swing_buffer': 0.05}
    assert symbols(suggest(history, dips))[0] == 'KO'
    assert 'KO' not in symbols(suggest(history, LONG))


def test_stocks_that_move_together_are_not_both_suggested():
    history = market()
    history['QQQ'] = [(day, close * 3) for day, close in history['SPY']]
    result = suggest(history, LONG)
    assert len({'SPY', 'QQQ'} & set(symbols(result))) == 1
    assert {'SPY', 'QQQ'} & set(result['left_out']['similar'])


def test_a_share_that_costs_more_than_one_purchase_is_left_out():
    history = market()
    best = symbols(suggest(history, LONG))[0]
    price = history[best][-1][1]
    assert best in suggest(history, LONG, budget=price - 0.01)['left_out']['price']
    assert best in symbols(suggest(history, LONG, budget=price))


def test_short_or_old_histories_are_not_judged():
    history = market()
    history['SPY'] = history['SPY'][-600:]  # listed two years ago
    history['AAPL'] = history['AAPL'][:-3]  # no longer traded
    result = suggest(history, LONG)
    assert set(result['left_out']['history']) == {'SPY', 'AAPL'}


def test_nothing_is_suggested_when_cash_was_better():
    falling = {s: walk(i, -0.002) for i, s in enumerate(FUNDS[:12])}
    result = suggest(falling, LONG)
    assert result['picks'] == [] and result['group']['picks'] is None
    assert len(result['left_out']['result']) == 12


@pytest.mark.parametrize('history', [{}, {'SPY': []}, {'SPY': walk(1, 0.001)}])
def test_too_few_prices_is_said_not_guessed(history):
    with pytest.raises(PricesUnavailable):
        suggest(history, LONG)


# ---------------- the background search ----------------


class Prices:
    def __init__(self, history=None):
        self.history, self.asked, self.broken = history or market(), [], set()

    def daily_bars(self, symbol, days):
        self.asked.append(symbol)
        if symbol in self.broken:
            raise ConnectionError('secret url')
        return self.history.get(symbol, [])


def finder(broker, login=lambda: None):
    return StockFinder(broker, login, now=lambda: dt.datetime.combine(DAYS[-1], dt.time(18, 0), ET))


def search(f, settings=LONG):
    assert f.start(settings) is None
    f.thread.join(30)
    return f.status()


def test_search_and_prices_are_asked_for_once_a_day():
    broker = Prices()
    f = finder(broker)
    assert search(f)['result']['compared'] == 16
    broker.asked.clear()
    assert search(f, {**LONG, 'strategy': 'mid_term'})['result']['strategy'].startswith('Mid-term')
    assert not set(broker.asked) & set(broker.history)  # only the ones without an answer


def test_todays_unfinished_price_is_not_used():
    f = finder(Prices())
    f.now = lambda: dt.datetime.combine(DAYS[-1], dt.time(12, 0), ET)
    assert search(f)['result']['through'] == DAYS[-2].isoformat()


def test_one_failing_symbol_does_not_stop_the_search():
    broker = Prices()
    broker.broken = {'SPY'}
    assert search(finder(broker))['result']['compared'] == 15


def test_an_outage_is_not_waited_for_once_per_symbol_and_can_be_retried():
    broker = Prices()
    broker.broken = set(CANDIDATES)
    f = finder(broker)
    status = search(f)
    assert len(broker.asked) == 3 and status['result'] is None and not status['running']
    assert 'Try again later' in status['error'] and 'secret' not in status['error']
    broker.broken = set()
    assert search(f)['error'] is None


def test_lost_login_is_reported_without_asking_for_prices():
    broker = Prices()
    status = search(finder(broker, lambda: 'Not authenticated'))
    assert 'Not authenticated' in status['error'] and broker.asked == []


def test_an_unexpected_error_ends_the_search_without_its_text():
    def broken_login():
        raise RuntimeError('secret url')

    status = search(finder(Prices(), broken_login))
    assert not status['running'] and 'server log' in status['error'] and 'secret' not in status['error']


def test_one_search_at_a_time_and_none_for_intraday():
    broker, gate = Prices(), threading.Event()
    f = finder(broker, lambda: gate.wait(10) and None)
    assert f.start(LONG) is None
    assert 'Already' in f.start(LONG)
    gate.set()
    f.thread.join(30)
    assert 'once a day' in f.start(default_settings()) and not f.status()['running']


def test_api_uses_the_form_and_changes_nothing(load_app):
    m, c, _ = load_app()
    m.SERVICES.finder = finder(Prices())
    before = m.load_settings()
    form = {'strategy': 'long_term', 'timeframe': 'swing', 'trading_mode': 'live', 'trading_halted': None}
    assert c.post('/api/suggestions', json={'settings': form}).status_code == 202
    m.SERVICES.finder.thread.join(30)
    data = c.get('/api/suggestions').get_json()
    assert data['result']['strategy'].startswith('Long-term') and data['error'] is None
    assert m.load_settings() == before
    assert c.post('/api/suggestions', json={'settings': {'timeframe': 'intraday'}}).status_code == 409
    for bad in ({'settings': {'stop_loss_pct': 9}}, {'settings': []}, []):
        assert c.post('/api/suggestions', json=bad).status_code == 400
