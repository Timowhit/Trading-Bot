import datetime as dt

from tradingbot.engine import decide
from tradingbot.market_clock import MarketClock
from tradingbot.risk import DailyLossGuard, PDTGuard, exit_reason, limit_price

SETTINGS = {
    'max_cash_per_stock': 0.25,
    'min_shares_to_buy': 1,
    'limit_offset_pct': 0.001,
    'stop_loss_pct': 0.05,
    'take_profit_pct': 0.10,
}


def test_limit_price_is_percentage_with_one_cent_floor():
    assert limit_price(500.0, 'BUY', 0.001) == 500.5
    assert limit_price(500.0, 'SELL', 0.001) == 499.5
    assert limit_price(5.0, 'BUY', 0.001) == 5.01  # 0.5 cents -> 1 cent floor
    assert limit_price(0.5, 'SELL', 0.001) == 0.49


def test_exit_reason():
    assert exit_reason(94, 100, 0.05, 0.10) == 'STOP_LOSS'
    assert exit_reason(111, 100, 0.05, 0.10) == 'TAKE_PROFIT'
    assert exit_reason(101, 100, 0.05, 0.10) is None
    assert exit_reason(50, 100, 0, 0) is None  # rules off


def test_decide_buy_sizes_from_cash():
    d = decide('BUY', 100.0, 0, 0, 10_000, SETTINGS)
    assert d.action == 'BUY' and d.shares == 25 and d.limit == 100.1


def test_decide_skips_buy_below_minimum_shares():
    d = decide('BUY', 1000.0, 0, 0, 1_000, {**SETTINGS, 'min_shares_to_buy': 1})
    assert d.action is None


def test_decide_stop_loss_overrides_hold():
    d = decide('HOLD', 90.0, 10, 100.0, 0, SETTINGS)
    assert d.action == 'SELL' and d.shares == 10 and 'Stop-loss' in d.reason


def test_decide_does_not_buy_when_holding():
    assert decide('BUY', 100.0, 5, 100.0, 10_000, SETTINGS).action is None


def test_pdt_guard_blocks_fourth_day_trade():
    clock = MarketClock()
    today = dt.date(2026, 11, 30)
    guard = PDTGuard(clock, {'day_trades': ['2026-11-25', '2026-11-27', '2026-11-30']})
    guard.record_buy('QQQ', today)
    allowed, msg = guard.sell_allowed('QQQ', equity=5_000, today=today)
    assert not allowed and 'PDT guard' in msg
    # Big accounts and positions from earlier days are not restricted
    assert guard.sell_allowed('QQQ', equity=30_000, today=today)[0]
    assert guard.sell_allowed('SPY', equity=5_000, today=today)[0]


def test_pdt_guard_counts_and_expires():
    clock = MarketClock()
    guard = PDTGuard(clock)
    day = dt.date(2026, 11, 23)
    guard.record_buy('QQQ', day)
    guard.record_sell('QQQ', day)
    assert guard.day_trades == ['2026-11-23']
    later = dt.date(2026, 12, 7)  # well outside 5 trading days
    guard.record_sell('SPY', later)
    assert guard.day_trades == []


def test_daily_loss_guard():
    guard = DailyLossGuard(0.05)
    day = dt.date(2026, 11, 30)
    assert not guard.check(10_000, day)[0]
    assert not guard.check(9_600, day)[0]
    tripped, msg = guard.check(9_400, day)
    assert tripped and 'Daily loss limit' in msg
    # New day resets the baseline
    assert not guard.check(9_400, dt.date(2026, 12, 1))[0]


def test_decide_blocks_reentry_when_not_allowed():
    assert decide('BUY', 100.0, 0, 0, 10_000, SETTINGS, allow_buy=False).action is None


def test_reason_names_the_strategy_that_signalled():
    """QA-009: every strategy used to be journaled as an SMA band trade."""
    settings = {'strategy': 'rsi', 'max_cash_per_stock': 0.5}
    assert decide('BUY', 10, 0, 0, 1000, settings).reason == 'RSI oversold / overbought: buy signal'
    assert decide('SELL', 10, 5, 10, 0, settings).reason == 'RSI oversold / overbought: sell signal'
