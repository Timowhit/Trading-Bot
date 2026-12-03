import datetime as dt
import math

from tradingbot.backtest import format_report, load_csv, run_backtest
from tradingbot.market_clock import ET


def wave_bars(symbol='TEST', n=400, base=100.0, amp=3.0):
    start = dt.datetime(2026, 11, 30, 9, 30, tzinfo=ET)
    return [(start + dt.timedelta(minutes=i), symbol, base + amp * math.sin(i / 6)) for i in range(n)]


def test_backtest_trades_a_mean_reverting_series():
    result = run_backtest(wave_bars(), {'trading_buffer': 0.01, 'sma_window': 12})
    assert result['round_trips'] > 0
    assert result['trades'] >= result['round_trips']
    assert 0 <= result['max_drawdown'] < 1
    assert result['final_equity'] > 0
    assert 'Strategy return' in format_report(result)


def test_backtest_flat_series_makes_no_trades():
    start = dt.datetime(2026, 11, 30, 9, 30, tzinfo=ET)
    bars = [(start + dt.timedelta(minutes=i), 'FLAT', 50.0) for i in range(100)]
    result = run_backtest(bars)
    assert result['trades'] == 0
    assert result['final_equity'] == 10_000


def test_stop_loss_limits_damage_on_a_crash():
    start = dt.datetime(2026, 11, 30, 9, 30, tzinfo=ET)
    prices = [100.0] * 12 + [97.0] + [97.0 - i for i in range(1, 40)]
    bars = [(start + dt.timedelta(minutes=i), 'CRASH', p) for i, p in enumerate(prices)]
    no_stop = run_backtest(bars, {'trading_buffer': 0.02})
    with_stop = run_backtest(bars, {'trading_buffer': 0.02, 'stop_loss_pct': 0.05})
    assert with_stop['final_equity'] > no_stop['final_equity']


def test_load_csv(tmp_path):
    path = tmp_path / 'p.csv'
    path.write_text('timestamp,symbol,close\n2026-11-30T09:30:00-05:00,qqq,500\n')
    assert load_csv(path) == [
        (dt.datetime(2026, 11, 30, 9, 30, tzinfo=dt.timezone(dt.timedelta(hours=-5))), 'QQQ', 500.0)
    ]
