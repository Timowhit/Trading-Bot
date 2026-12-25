"""The page for one stock: trigger prices, chart marks and what it may look up."""

import datetime as dt

import pytest
from test_app_security import load_app  # noqa: F401  (pytest fixture)

from tradingbot.engine import decide, next_levels
from tradingbot.market_clock import ET
from tradingbot.performance import trades_by_day
from tradingbot.settings import default_settings

READY = {'prices_collected': 12, 'needed': 12, 'buy_below': 98.0, 'sell_above': 102.0}
RULES = {**default_settings(), 'stop_loss_pct': 0.05, 'take_profit_pct': 0.10}


# ---------------- distance to the next trade ----------------
def test_without_a_position_only_the_buy_level_counts():
    (level,) = next_levels(100, 0, READY, RULES)
    assert level['side'] == 'BUY' and level['price'] == 98 and level['change'] == pytest.approx(-0.02)
    assert next_levels(97, None, READY, RULES)[0]['change'] == 0  # reached


def test_with_a_position_every_way_out_is_listed_nearest_first():
    levels = next_levels(101, 100, READY, RULES)
    assert [row['rule'] for row in levels] == ['SMA mean reversion', 'Stop-loss', 'Take-profit']
    assert [row['price'] for row in levels] == pytest.approx([102, 95, 110])
    assert all(row['side'] == 'SELL' for row in levels)
    off = {**RULES, 'stop_loss_pct': 0, 'take_profit_pct': 0}
    assert len(next_levels(101, 100, READY, off)) == 1


def test_nothing_is_made_up_without_a_price_or_enough_history():
    assert next_levels(None, 100, READY, RULES) == [] == next_levels(0, 0, READY, RULES)
    collecting = {**READY, 'prices_collected': 3}
    assert next_levels(100, 0, collecting, RULES) == [] == next_levels(100, 0, None, RULES)
    assert [row['rule'] for row in next_levels(100, 100, collecting, RULES)] == ['Stop-loss', 'Take-profit']
    rsi = {**READY, 'buy_below': None, 'sell_above': None}
    assert next_levels(100, 0, rsi, RULES) == []


@pytest.mark.parametrize('avg_cost', [3.33, 100, 871.27])
def test_shown_exit_levels_are_where_the_bot_really_sells(avg_cost):
    for level in next_levels(avg_cost, avg_cost, None, RULES):
        outward = -1 if level['rule'] == 'Stop-loss' else 1
        past, short = (level['price'] * (1 + outward * step) for step in (1e-6, -1e-6))
        assert decide('HOLD', past, 1, avg_cost, 0, RULES).action == 'SELL'
        assert decide('HOLD', short, 1, avg_cost, 0, RULES).action is None


# ---------------- chart marks ----------------
def test_trades_of_a_day_become_one_mark_per_side_in_eastern_time():
    def row(ts, side, shares, price):
        return {'ts': ts, 'side': side, 'shares': shares, 'price': price}

    marks = trades_by_day(
        [
            row('2026-12-08T15:00:00+00:00', 'BUY', 1, 100.0),
            row('2026-12-08T16:00:00+00:00', 'BUY', 3, 104.0),
            row('2026-12-08T20:00:00+00:00', 'SELL', 4, 110.0),
            row('2026-12-09T03:00:00+00:00', 'BUY', 1, 90.0),  # still the 8th in New York
        ]
    )
    assert [(m['day'], m['side'], m['shares'], m['trades']) for m in marks] == [
        ('2026-12-08', 'BUY', 5, 3),
        ('2026-12-08', 'SELL', 4, 1),
    ]
    assert marks[0]['price'] == pytest.approx((100 + 312 + 90) / 5)


# ---------------- the endpoints ----------------
@pytest.fixture
def web(load_app, monkeypatch):
    m, c, _ = load_app(settings={'stocks': ['QQQ']})
    asked = []

    def daily_bars(symbol, days):
        asked.append(symbol)
        return [(dt.date(2026, 1, 5), 100.0), (dt.date(2026, 1, 6), 101.0)]

    monkeypatch.setattr(m.SERVICES.price_history, 'login_check', lambda: None)
    monkeypatch.setattr(m.BROKER, 'daily_bars', daily_bars)
    return m, c, asked


def test_page_data_for_a_held_stock(web):
    m, c, _ = web
    now = m.MarketClock.now()
    m.PAPER.start(1_000, now)
    m.PAPER.buy('QQQ', 2, 100)
    m.STORE.record_trade(now, 'QQQ', 'BUY', 2, 100)
    m.STORE.record_trade(now, 'SPY', 'BUY', 1, 500)
    m.STORE.record_price(now, 'QQQ', 103)
    m.RUNNER.set(triggers={'QQQ': {**READY, 'sell_above': 104.0}}, decisions={'QQQ': 'Holding'})

    data = c.get('/api/symbol/qqq').get_json()
    assert data['symbol'] == 'QQQ' and data['watched'] and not data['running']
    assert data['position']['pnl'] == 6 and data['position']['value'] == 206
    assert [row['price'] for row in data['levels']] == pytest.approx([104, 95])
    assert len(data['trades']) == 1 and data['decision'] == 'Holding'

    prices = c.get('/api/symbol/QQQ/prices').get_json()
    assert [p['price'] for p in prices['points']] == [100, 101, 103]  # today's, seen by the bot
    assert prices['points'][-1]['day'] == now.astimezone(ET).date().isoformat() == prices['marks'][0]['day']


def test_unknown_symbols_are_not_looked_up(web):
    m, c, asked = web
    for path in ('/api/symbol/TSLA', '/api/symbol/TSLA/prices'):
        r = c.get(path)
        assert r.status_code == 404 and 'TSLA' in r.get_json()['message']
    assert asked == []
    assert c.get('/symbol/%3Cscript%3E').status_code == 404
    m.STORE.record_trade(m.MarketClock.now(), 'TSLA', 'BUY', 1, 100)
    assert c.get('/api/symbol/TSLA/prices').status_code == 200 and asked == ['TSLA']


def test_page_works_without_robinhood(web, monkeypatch):
    m, c, _ = web
    monkeypatch.setattr(m.SERVICES.price_history, 'login_check', lambda: 'Not authenticated')
    data = c.get('/api/symbol/QQQ').get_json()
    assert data['price'] is None and data['position'] is None and data['levels'] == [] and data['trades'] == []
    prices = c.get('/api/symbol/QQQ/prices').get_json()
    assert prices['points'] == [] and 'Robinhood' in prices['message']


def test_each_symbol_has_its_own_saved_prices_and_waiting_time(web):
    m, c, asked = web
    m.SETTINGS.update(stocks=['QQQ', 'SPY'])
    for symbol in ('QQQ', 'SPY', 'QQQ'):
        assert len(c.get(f'/api/symbol/{symbol}/prices').get_json()['points']) == 2
    assert asked == ['QQQ', 'SPY']
