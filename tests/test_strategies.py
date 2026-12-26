"""The strategies: indicator math, signals, the factory and settings validation."""

import statistics

import pytest
from test_app_security import load_app  # noqa: F401  (fixture)

from tradingbot import backtest
from tradingbot.settings import default_settings, validate_risk_settings
from tradingbot.strategy import (
    STRATEGIES,
    BollingerStrategy,
    MacdStrategy,
    RsiStrategy,
    SmaCrossStrategy,
    TradingStrategy,
    TrendHoldStrategy,
    ema_series,
    make_strategy,
    rsi,
)

# StockCharts' worked RSI(14) example: closes and the published RSI for the last 6 of them
RSI_CLOSES = [
    44.3389,
    44.0902,
    44.1497,
    43.6124,
    44.3278,
    44.8264,
    45.0955,
    45.4245,
    45.8433,
    46.0826,
    45.8931,
    46.0328,
    45.6140,
    46.2820,
    46.2820,
    46.0028,
    46.0328,
    46.4116,
    46.2222,
    45.6439,
]
RSI_PUBLISHED = [70.53, 66.32, 66.55, 69.41, 66.36, 57.97]


def test_rsi_matches_published_example():
    for i, expected in enumerate(RSI_PUBLISHED):
        assert rsi(RSI_CLOSES[: 15 + i], 14) == pytest.approx(expected, abs=0.05)


def test_rsi_edge_cases():
    assert rsi([1, 2, 3, 4], 3) == 100.0
    assert rsi([5, 5, 5, 5], 3) == 50.0
    assert rsi([4, 3, 2, 1], 3) == 0.0


def test_ema_series_seed_and_step():
    assert ema_series([1, 2, 3, 4], 3) == [2.0, 3.0]  # SMA seed 2, then 4*0.5 + 2*0.5


def feed(strategy, prices, symbol='X'):
    return [strategy.get_trade_signal(symbol, p) for p in prices]


def test_rsi_strategy_signals():
    s = RsiStrategy(['X'], period=3, buy_below=30, sell_above=70)
    sig = feed(s, [10, 9, 8, 7, 6])
    assert sig[:3] == ['WAIT'] * 3 and sig[-1] == 'BUY'
    s = RsiStrategy(['X'], period=3)
    assert feed(s, [1, 2, 3, 4, 5])[-1] == 'SELL'
    st = s.get_status('X')
    assert st['indicator'].startswith('RSI') and 'RSI > 70' in st['hint_sell'] and st['needed'] == 4


def test_bollinger_bands_and_signals():
    s = BollingerStrategy(['X'], period=20, num_std=2)
    prices = [10, 11] * 10
    feed(s, prices)
    lower, mid, upper = s.bands(prices)
    assert mid == pytest.approx(10.5)
    assert upper - mid == pytest.approx(2 * statistics.pstdev(prices))
    assert s.get_trade_signal('X', 7) == 'BUY'  # far below the lower band
    s2 = BollingerStrategy(['X'], period=20, num_std=2)
    assert feed(s2, prices + [14])[-1] == 'SELL'
    st = s2.get_status('X')
    assert st['buy_below'] < st['sma'] < st['sell_above'] and st['hint_buy'].startswith('Buys below $')


def test_bollinger_band_reach_limit():
    """With the current price in the window, |z| can't exceed (n-1)/sqrt(n): 1.79 for n=5."""
    s = BollingerStrategy(['X'], period=5, num_std=2)
    assert set(feed(s, [10, 11, 10, 11, 10, 1, 100, 0.01, 1000])) <= {'WAIT', 'HOLD'}


def test_sma_cross_follows_the_trend():
    s = SmaCrossStrategy(['X'], fast=2, slow=4)
    assert feed(s, [1, 2, 3, 4, 5]) == ['WAIT', 'WAIT', 'WAIT', 'BUY', 'BUY']
    assert feed(s, [3, 1, 0.5])[-1] == 'SELL'
    assert s.get_status('X')['indicator'].startswith('Fast $')


def test_macd_follows_the_trend():
    up = [100 + i * 0.5 + (i**1.5) * 0.05 for i in range(60)]
    s = MacdStrategy(['X'])
    sig = feed(s, up)
    assert sig[:34] == ['WAIT'] * 34 and sig[-1] == 'BUY'
    s = MacdStrategy(['X'])
    assert feed(s, up + [up[-1] - 3 * i for i in range(1, 8)])[-1] == 'SELL'
    assert s.get_status('X')['indicator'].startswith('MACD')


def trend_hold(**kwargs):
    # 63 flat prices fill the slow average and the recent low
    s = TrendHoldStrategy(['X'], **{'slow': 63, 'buffer': 0.05, 'rebound': 0.08, **kwargs})
    assert feed(s, [100] * 63) == ['WAIT'] * 62 + ['HOLD']  # exactly on the average: no opinion
    return s


def test_trend_hold_owns_the_stock_above_its_average():
    s = trend_hold()
    assert feed(s, [101, 102, 103]) == ['BUY'] * 3


def test_trend_hold_sells_only_past_the_buffer():
    s = trend_hold()
    assert feed(s, [96]) == ['HOLD']  # average 99.94: 4% below it
    assert feed(s, [94]) == ['SELL']  # average 99.84: 5.8% below it


def test_trend_hold_comes_back_after_a_rebound():
    """Low 60, then 65 is 8.3% above it and above the 20-price average, far below the slow one."""
    fall = [60] * 25
    assert feed(trend_hold(), [*fall, 64.7, 65])[-2:] == ['SELL', 'BUY']
    assert feed(trend_hold(rebound=0), [*fall, 65])[-1] == 'SELL'  # off: waits for the slow average
    # The same rise in the middle of a fall, still under the 20-price average, is not a rebound
    assert feed(trend_hold(), [60, 65])[-1] == 'SELL'


def test_trend_hold_explains_itself():
    s = trend_hold()
    status = s.get_status('X')
    assert status['hint_buy'] == 'Buys above $100.00, or once 8% above the recent low'
    assert status['hint_sell'] == 'Sells below $95.00 unless rebounding'
    assert status['buy_below'] is None and status['sell_above'] is None


def test_history_is_bounded():
    for strategy in (RsiStrategy(['X']), MacdStrategy(['X']), TradingStrategy(['X'], 12, 0.01)):
        feed(strategy, range(1, 1000))
        assert len(strategy.price_history['X']) == strategy.history_cap


def test_sma_strategy_unchanged():
    s = TradingStrategy(['X'], sma_window=3, trading_buffer=0.01)
    assert feed(s, [100, 100, 100, 98, 100, 103]) == ['WAIT', 'WAIT', 'HOLD', 'BUY', 'HOLD', 'SELL']
    st = s.get_status('X')
    assert st['buy_below'] == pytest.approx(st['sma'] * 0.99) and st['hint_sell'].startswith('Sells above')


@pytest.mark.parametrize(
    'name,cls',
    [
        ('sma', TradingStrategy),
        ('rsi', RsiStrategy),
        ('bollinger', BollingerStrategy),
        ('sma_cross', SmaCrossStrategy),
        ('macd', MacdStrategy),
        ('trend_hold', TrendHoldStrategy),
    ],
)
def test_factory(name, cls):
    s = make_strategy({**default_settings(), 'strategy': name}, ['A', 'B'])
    assert isinstance(s, cls) and s.name == name and name in STRATEGIES


def test_factory_sma_follows_swing_settings():
    s = make_strategy({**default_settings(), 'timeframe': 'swing', 'swing_sma_days': 30, 'swing_buffer': 0.05}, ['A'])
    assert (s.sma_window, s.trading_buffer) == (30, 0.05)


@pytest.mark.parametrize(
    'bad',
    [
        {'strategy': 'momentum'},
        {'rsi_buy_below': 80},
        {'cross_fast': 40},
        {'macd_fast': 30},
        {'bb_std': 9},
        {'rsi_period': 'x'},
        {'bb_period': 5, 'bb_std': 2},
        {'trend_slow': 5},
        {'trend_buffer': -0.01},
        {'trend_rebound': 'soon'},
    ],
)  # a 5-bar 2σ band can never be crossed
def test_validation_rejects(bad):
    assert validate_risk_settings({**default_settings(), **bad}) is not None


def test_validation_normalizes_types():
    s = {**default_settings(), 'strategy': 'rsi', 'rsi_period': '21', 'bb_std': '2.5'}
    assert validate_risk_settings(s) is None and s['rsi_period'] == 21 and s['bb_std'] == 2.5


@pytest.mark.parametrize('name', list(STRATEGIES))
def test_backtest_runs_every_strategy(name):
    import datetime as dt
    import math

    start = dt.datetime(2026, 1, 5, 16, tzinfo=dt.timezone.utc)
    bars = [(start + dt.timedelta(days=i), 'X', 100 + 10 * math.sin(i / 8)) for i in range(400)]
    result = backtest.run_backtest(bars, {'strategy': name})
    assert result['trades'] > 0, name


def test_backtest_cli_rejects_unknown_strategy(tmp_path):
    path = tmp_path / 'p.csv'
    path.write_text('timestamp,symbol,price\n2026-01-05T16:00:00+00:00,X,1\n')
    with pytest.raises(SystemExit):
        backtest.main(['--csv', str(path), '--set', 'strategy=moon'])


def test_settings_api_accepts_strategy(load_app):
    m, c, _ = load_app()
    assert c.post('/api/settings', json={'strategy': 'macd'}).get_json()['success']
    assert c.get('/api/settings').get_json()['strategy'] == 'macd'
    assert c.post('/api/settings', json={'strategy': 'astrology'}).status_code == 400
