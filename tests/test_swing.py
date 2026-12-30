"""Daily swing mode: settings, daily bars, live decisions, and parity with the backtester."""

import datetime as dt
import math
import threading

import pytest
from test_app_security import load_app  # noqa: F401  (fixture)

from tradingbot import backtest
from tradingbot.bot import BotRunner
from tradingbot.broker import RobinhoodBroker
from tradingbot.market_clock import MarketClock
from tradingbot.paper import PaperPortfolio
from tradingbot.settings import SettingsFile, default_settings, is_swing, strategy_params, validate_risk_settings
from tradingbot.storage import Store
from tradingbot.strategy import TradingStrategy


def test_strategy_params_and_validation():
    s = default_settings()
    assert not is_swing(s) and strategy_params(s) == (12, 0.02)
    s.update(timeframe='swing', swing_sma_days='30', swing_buffer=0.05)
    assert validate_risk_settings(s) is None
    assert strategy_params(s) == (30, 0.05)
    for bad in (
        {'timeframe': 'hourly'},
        {'swing_sma_days': 1},
        {'swing_buffer': 0.9},
        {'swing_decision_lead_minutes': 0},
        {'swing_sma_days': 'x'},
    ):
        assert validate_risk_settings({**default_settings(), **bad}) is not None


class FakeRH:
    class stocks:
        @staticmethod
        def get_stock_historicals(symbol, interval, span):
            FakeRH.last = (interval, span)
            return [
                {'begins_at': '2026-11-27T00:00:00Z', 'close_price': '101.5'},
                {'begins_at': '2026-11-28T00:00:00Z', 'close_price': None},
                {'begins_at': 'garbage', 'close_price': '1'},
                {'begins_at': '2026-11-30T00:00:00Z', 'close_price': '99'},
            ]


def test_daily_bars_parse_and_span():
    b = RobinhoodBroker(FakeRH)
    assert b.daily_bars('QQQ', 20) == [(dt.date(2026, 11, 27), 101.5), (dt.date(2026, 11, 30), 99.0)]
    assert FakeRH.last == ('day', '3month')
    b.daily_bars('QQQ', 100)
    assert FakeRH.last[1] == 'year'
    b.daily_bars('QQQ', 200)
    assert FakeRH.last[1] == 'year'


def daily_series(n=120):
    start = dt.date(2026, 1, 5)
    days = [start + dt.timedelta(days=i) for i in range(n)]
    closes = [100 + 8 * math.sin(i / 6) + (i % 7) * 0.4 for i in range(n)]
    return days, closes


class SeriesBroker:
    def __init__(self, days, closes):
        self.bars = list(zip(days, closes))

    def daily_bars(self, symbol, days):
        return self.bars


def make_runner(tmp_path, broker, settings=None, notifier=None):
    sf = SettingsFile(str(tmp_path / 'bot_settings.json'))
    sf.save({**(settings or {})})
    store = Store.next_to(sf.path)
    return BotRunner(broker, sf, store, PaperPortfolio(store), threading.Lock(), lambda: None, notifier=notifier)


@pytest.mark.parametrize('sma_days,buffer', [(20, 0.03), (10, 0.02), (5, 0.01)])
def test_live_swing_signals_match_backtester(tmp_path, sma_days, buffer):
    """Day by day, the live swing strategy gives the same signal the backtest replay does."""
    days, closes = daily_series()
    runner = make_runner(tmp_path, SeriesBroker(days, closes))
    settings = {'timeframe': 'swing', 'swing_sma_days': sma_days, 'swing_buffer': buffer}
    replay = TradingStrategy(['X'], sma_days, buffer)
    signals = set()
    for day, close in zip(days, closes):
        expected = replay.get_trade_signal('X', close)
        live = runner._swing_strategy(settings, ['X'], day).get_trade_signal('X', close)
        assert live == expected, day
        signals.add(live)
    assert {'BUY', 'SELL', 'WAIT'} <= signals  # the series exercises every branch


@pytest.mark.parametrize('strategy', ['rsi', 'bollinger', 'sma_cross', 'macd', 'trend_hold', 'core_trend'])
def test_live_swing_matches_backtester_for_every_strategy(tmp_path, strategy):
    """Same parity check through make_strategy, for the other strategies."""
    from tradingbot.strategy import make_strategy

    days, closes = daily_series(250)
    runner = make_runner(tmp_path, SeriesBroker(days, closes))
    settings = {**default_settings(), 'timeframe': 'swing', 'strategy': strategy}
    replay = make_strategy(settings, ['X'])
    signals = set()
    for day, close in zip(days, closes):
        expected = replay.get_trade_signal('X', close)
        live = runner._swing_strategy(settings, ['X'], day).get_trade_signal('X', close)
        assert live == expected, (strategy, day)
        signals.add(live)
    assert {'BUY', 'SELL', 'WAIT'} <= signals, (strategy, signals)


@pytest.mark.parametrize('strategy', ['mid_term', 'long_term', 'buy_hold'])
def test_live_long_styles_match_backtester(tmp_path, strategy):
    """Over two years, as a year of prices passes before the long-term style has an opinion."""
    from tradingbot.strategy import make_strategy

    days = [dt.date(2024, 1, 2) + dt.timedelta(days=i) for i in range(560)]
    closes = [100 + 25 * math.sin(i / 60) + (i % 7) * 0.4 for i in range(560)]
    runner = make_runner(tmp_path, SeriesBroker(days, closes))
    settings = {**default_settings(), 'strategy': strategy}
    replay = make_strategy(settings, ['X'])
    signals = set()
    for day, close in zip(days, closes):
        expected = replay.get_trade_signal('X', close)
        assert runner._swing_strategy(settings, ['X'], day).get_trade_signal('X', close) == expected, day
        signals.add(expected)
    assert signals == ({'BUY'} if strategy == 'buy_hold' else {'BUY', 'SELL', 'HOLD', 'WAIT'})


def test_backtest_swing_settings_mapping():
    mapped = backtest.swing_to_strategy({'swing_sma_days': 50, 'swing_buffer': 0.05, 'stop_loss_pct': 0.1})
    assert mapped == {'sma_window': 50, 'trading_buffer': 0.05, 'stop_loss_pct': 0.1}


def test_backtest_cli_swing(tmp_path, capsys):
    days, closes = daily_series(80)
    path = tmp_path / 'daily.csv'
    path.write_text(
        'timestamp,symbol,close\n' + ''.join(f'{d.isoformat()}T16:00:00-05:00,QQQ,{c}\n' for d, c in zip(days, closes))
    )
    backtest.main(['--csv', str(path), '--swing', '--set', 'swing_sma_days=10', '--json'])
    out = capsys.readouterr().out
    assert '"round_trips"' in out
    with pytest.raises(SystemExit):
        backtest.main(['--csv', str(path), '--swing', '--set', 'sma_days=10'])


class OpenClock:
    """Market open, closing `minutes_to_close` from now."""

    def __init__(self, minutes_to_close):
        self.minutes = minutes_to_close

    def status(self):
        closes = MarketClock.now() + dt.timedelta(minutes=self.minutes)
        return {
            'open': True,
            'reason': 'Open',
            'closes_at': closes.isoformat(),
            'next_open': None,
            'early_close': False,
        }

    def trading_days_back(self, day, count):
        return [day - dt.timedelta(days=i) for i in range(count)]


class SwingBroker:
    """19 flat closes at $100 before today; today's price is $90 (10% below the SMA)."""

    def __init__(self):
        self.account_calls = 0

    def daily_bars(self, symbol, days):
        today = MarketClock.now().date()
        return [(today - dt.timedelta(days=i), 100.0) for i in range(25, 0, -1)] + [(today, 90.0)]

    def account(self):
        self.account_calls += 1
        return {'cash': 50_000.0, 'equity': 50_000.0}

    def latest_prices(self, symbols):
        return dict.fromkeys(symbols, 90.0)

    def holdings(self, symbols):
        return dict.fromkeys(symbols, 0)


SWING_SETTINGS = {
    'timeframe': 'swing',
    'stocks': ['SWG'],
    'swing_sma_days': 20,
    'swing_buffer': 0.03,
    'swing_decision_lead_minutes': 15,
    'paper_starting_cash': 1_000,
    'max_cash_per_stock': 0.5,
    'pdt_guard': False,
    'max_daily_loss_pct': 0,
    'stop_loss_pct': 0,
}


def run_loop(runner, loops):
    ticks = {'n': 0}

    def fake_sleep(seconds):
        ticks['n'] += 1
        if ticks['n'] >= loops:
            runner.stop_event.set()

    runner.sleep = fake_sleep
    runner.set(running=True)
    runner.stop_event.clear()
    runner.run()


def test_swing_loop_decides_once_near_close(tmp_path):
    broker = SwingBroker()
    runner = make_runner(tmp_path, broker, SWING_SETTINGS)
    runner.clock_factory = lambda settings: OpenClock(minutes_to_close=10)  # inside the 15-minute window
    run_loop(runner, loops=12)
    trades = runner.store.trades()
    assert [(t['side'], t['symbol'], t['shares']) for t in trades] == [('BUY', 'SWG', 5)]
    assert broker.account_calls == 1  # one decision for the day, not one per loop
    assert runner.snapshot()['swing']['decided_today'] is True
    assert runner.snapshot()['triggers']['SWG']['needed'] == 20


def test_swing_loop_waits_until_decision_time(tmp_path):
    broker = SwingBroker()
    runner = make_runner(tmp_path, broker, SWING_SETTINGS)
    runner.clock_factory = lambda settings: OpenClock(minutes_to_close=60)  # 45 minutes too early
    run_loop(runner, loops=5)
    assert broker.account_calls == 0 and runner.store.trades() == []
    state = runner.snapshot()['swing']
    assert state['decided_today'] is False
    decides = dt.datetime.fromisoformat(state['decides_at'])
    assert dt.timedelta(minutes=40) < decides - MarketClock.now() <= dt.timedelta(minutes=46)


def test_swing_needs_enough_daily_history(tmp_path):
    class ShortHistory(SwingBroker):
        def daily_bars(self, symbol, days):
            return super().daily_bars(symbol, days)[-6:]  # 5 past closes only

    runner = make_runner(tmp_path, ShortHistory(), SWING_SETTINGS)
    runner.clock_factory = lambda settings: OpenClock(minutes_to_close=10)
    run_loop(runner, loops=3)
    assert runner.store.trades() == []
    assert runner.snapshot()['signals']['SWG'] == 'WAIT'


@pytest.mark.parametrize('strategy', ['mid_term', 'long_term'])
def test_long_styles_wait_for_enough_history(tmp_path, strategy):
    runner = make_runner(tmp_path, SwingBroker(), {**SWING_SETTINGS, 'strategy': strategy})
    runner.clock_factory = lambda settings: OpenClock(minutes_to_close=10)
    run_loop(runner, loops=3)
    assert runner.store.trades() == [] and runner.snapshot()['signals']['SWG'] == 'WAIT'


def test_buy_hold_buys_once_a_day_at_most_and_never_without_a_price(tmp_path):
    class NoQuote(SwingBroker):
        price = 0.0

        def latest_prices(self, symbols):
            return dict.fromkeys(symbols, self.price)

    broker = NoQuote()
    # As if the file was edited by hand: the style must still decide near the close only
    runner = make_runner(tmp_path, broker, {**SWING_SETTINGS, 'strategy': 'buy_hold', 'timeframe': 'intraday'})
    runner.clock_factory = lambda settings: OpenClock(minutes_to_close=60)
    broker.price = 90.0
    run_loop(runner, loops=5)
    assert broker.account_calls == 0
    runner.clock_factory = lambda settings: OpenClock(minutes_to_close=10)
    broker.price = 0.0
    run_loop(runner, loops=5)
    assert runner.store.trades() == []


def test_status_and_settings_api(load_app):
    m, c, _ = load_app()
    assert c.get('/api/status').get_json()['timeframe'] == 'intraday'
    assert c.post('/api/settings', json={'timeframe': 'swing', 'swing_sma_days': 30}).get_json()['success']
    data = c.get('/api/status').get_json()
    assert data['timeframe'] == 'swing' and data['swing_lead_minutes'] == 15
    assert c.post('/api/settings', json={'timeframe': 'weekly'}).status_code == 400
