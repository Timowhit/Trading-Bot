"""
Bot settings: built-in defaults, overridden by bot_settings.json.

The Settings page saves to that file; the bot loop and the dashboard read it
on demand, so a saved change applies the next time the bot starts.
"""

import datetime as dt
import json
import logging
import os
import re
import threading

from .engine import CORE_STYLE
from .market_clock import MarketClock
from .preferences import default_preferences, upgrade_preferences, validate_preferences
from .strategy import DAILY_STRATEGIES, STRATEGIES

log = logging.getLogger(__name__)

# Symbols watched when none are configured
DEFAULT_STOCKS = ['QQQ', 'SPY', 'VOO', 'V', 'HOOD']

# Settings the bot manages itself; the Settings page can't overwrite them
PROTECTED_SETTINGS = ('trading_halted', 'pdt_state', 'trading_mode', 'automation_enabled')

# Settings that don't change how the bot trades, so saving one doesn't restart its strategy
NOT_TRADING_SETTINGS = PROTECTED_SETTINGS[:2] + (
    'automation_enabled',
    'preferences',
    'suggest_stocks',
    'auto_backtest',
    'auto_apply_backtest',
    'password_skipped',
    'custom_presets',
    'auto_refresh',
    'refresh_interval',
    'save_graphs',
    'verbose_logging',
    'strategy_source',
    'strategy_applied_at',
    'preset_applied',
    'preset_applied_at',
)


def default_settings():
    """A fresh copy of the built-in defaults."""
    return {
        'stocks': list(DEFAULT_STOCKS),  # Symbols to monitor
        'trading_buffer': 0.02,  # Deviation from SMA that triggers a trade (0.02 = 2%)
        'sma_window': 12,  # Price points in the SMA (12 x 30s = 6 minutes)
        'max_cash_per_stock': 0.25,  # Max share of cash per single buy
        'min_shares_to_buy': 1,  # Skip a buy that can't afford at least this many shares
        'fractional_shares': False,  # Buy parts of a share, from $1; min_shares_to_buy is then not used. Paper only
        'check_interval': 30,  # Seconds between price checks
        'auto_refresh': True,  # Dashboard auto-refresh
        'refresh_interval': 30,  # Dashboard refresh interval (seconds)
        'market_open_hour': 9,  # Trading window, Eastern time
        'market_open_minute': 30,
        'market_close_hour': 15,  # 3:59 PM: stop just before the 4 PM close
        'market_close_minute': 59,
        'save_graphs': True,
        'verbose_logging': True,
        # Risk management
        'limit_offset_pct': 0.001,  # Limit orders 0.1% through the market (min 1 cent)
        'stop_loss_pct': 0.05,  # Sell if a position falls 5% below its avg cost (0 = off)
        'take_profit_pct': 0.0,  # Sell if a position rises this much above avg cost (0 = off)
        'max_invested_pct': 0.8,  # At most 80% of the portfolio in stocks, the rest stays cash
        'max_similar_pct': 0.8,  # At most 80% in stocks that move together (tradingbot/risk.py)
        'max_daily_loss_pct': 0.05,  # Halt trading if equity drops 5% in a day (0 = off)
        'pdt_guard': True,  # Block the 4th day trade in 5 days on accounts under $25k
        'extra_market_holidays': [],  # Extra 'YYYY-MM-DD' dates the market is closed
        'paper_starting_cash': None,  # Paper portfolio start (None = your real cash at first run)
        # Strategy (tradingbot/strategy.py): sma, rsi, bollinger, sma_cross, macd,
        # trend_hold, core_trend (paper only), mid_term, long_term, buy_hold (the last three always decide once a day).
        # 'sma' uses sma_window/trading_buffer (or the swing_* values in swing mode); the others
        # use their own settings below, counted in bars (checks intraday, days in swing mode).
        'strategy': 'sma',
        'rsi_period': 14,
        'rsi_buy_below': 30,
        'rsi_sell_above': 70,
        'bb_period': 20,
        'bb_std': 2.0,
        'cross_fast': 10,
        'cross_slow': 30,
        'macd_fast': 12,
        'macd_slow': 26,
        'macd_signal': 9,
        'trend_slow': 200,
        'trend_buffer': 0.05,  # sell 5% below the slow average
        'trend_rebound': 0.08,  # buy back 8% above the recent low (0 = wait for the slow average)
        'core_pct': 0.5,  # core_trend: the share of a position that a sell signal never sells
        'mid_term_days': 126,  # compare with the price this many trading days ago (about six months)
        'mid_term_buffer': 0.03,  # sell 3% below that price
        'long_term_days': 252,  # about a year
        'long_term_buffer': 0.05,
        # Trading style: 'intraday' (check every check_interval seconds, SMA over recent checks)
        # or 'swing' (one decision a day near the close, SMA over daily closes, multi-day holds)
        'timeframe': 'intraday',
        'swing_sma_days': 20,  # daily closes in the swing SMA
        'swing_buffer': 0.03,  # 3% from the daily SMA triggers a swing trade
        'swing_decision_lead_minutes': 15,  # decide this long before the close
        # Notifications (channels are set with NOTIFY_* environment variables, see tradingbot/notify.py)
        'notify_trades': True,
        'notify_halts': True,
        'notify_errors': True,
        'notify_daily_summary': True,
        'notify_strategy': True,
        # Continuous backtesting (tradingbot/autotest.py)
        'preferences': default_preferences(),  # risk, holding time, drawdown limit, strategies to consider
        'suggest_stocks': True,  # a card on Home with one stock or fund to add (tradingbot/stock_ideas.py)
        'auto_backtest': True,  # re-test after every trading day and whenever the setup changes
        'auto_apply_backtest': True,  # switch to a recommended strategy by itself; real money always asks
    }


class SettingsFile:
    """
    bot_settings.json, merged over the defaults on every load.

    The bot thread and web requests both write it, so change it with update(): it locks the
    whole load-change-save. load() raises ValueError when the file isn't valid JSON.
    """

    def __init__(self, path, on_change=None):
        """
        Args:
            path: the settings file
            on_change: called with (before, after, changed_by) once an update is saved
        """
        self.path = path
        self.on_change = on_change
        self._lock = threading.RLock()

    def load(self):
        settings = default_settings()
        try:
            with open(self.path) as f:
                settings.update(json.load(f))
        except FileNotFoundError:
            pass
        settings['preferences'] = upgrade_preferences(settings.get('preferences'))
        return settings

    def save(self, settings):
        """Replace the file in one step, so a crash part way leaves the old settings intact."""
        tmp = f'{self.path}.tmp'
        with self._lock:
            with open(tmp, 'w') as f:
                json.dump(settings, f, indent=2)
            os.replace(tmp, self.path)

    def update(self, changed_by='', /, **changes):
        """
        Load, apply changes (None removes the key, a function gets the value now saved), save.

        Args:
            changed_by: for the activity record, when it was not the user on the Settings page.
                Positional only, so a setting sent by the browser can't pose as it.
        """
        with self._lock:
            settings = self.load()
            before = dict(settings)
            for key, value in changes.items():
                if callable(value):
                    value = value(settings.get(key))
                if value is None:
                    settings.pop(key, None)
                else:
                    settings[key] = value
            self.save(settings)
        if self.on_change:  # outside the lock: it writes to the database, which has its own
            try:
                self.on_change(before, {**default_settings(), **settings}, changed_by)
            except Exception as e:
                log.warning(f'The settings were saved, but the change could not be recorded: {e}')
        return settings


def stocks_from(settings):
    """Configured symbols, falling back to the defaults when the list is empty."""
    return list(settings.get('stocks') or DEFAULT_STOCKS)


def trading_mode(settings):
    """'LIVE' only when the saved mode is exactly 'live'; anything else means paper."""
    return 'LIVE' if settings.get('trading_mode') == 'live' else 'PAPER'


def trading_settings(settings):
    """The settings that affect trading: when these change, a running bot reloads."""
    return {k: v for k, v in settings.items() if k not in NOT_TRADING_SETTINGS and not k.startswith('notify_')}


TIMEFRAMES = ('intraday', 'swing')


def is_swing(settings):
    """Whether the bot decides once a day from daily closes. A strategy that needs days always does."""
    return settings.get('timeframe') == 'swing' or settings.get('strategy') in DAILY_STRATEGIES


def style_name(settings):
    """What the owner calls the way the bot trades: 'Intraday', 'Daily swing', 'Long-term'..."""
    return DAILY_STRATEGIES.get(settings.get('strategy'), 'Daily swing' if is_swing(settings) else 'Intraday')


def strategy_params(settings):
    """(SMA window, buffer) for the selected trading style."""
    if is_swing(settings):
        return int(settings.get('swing_sma_days', 20)), float(settings.get('swing_buffer', 0.03))
    return int(settings.get('sma_window', 12)), float(settings.get('trading_buffer', 0.002))


def make_market_clock(settings):
    """Market clock in Eastern time, using the bot's configured trading window."""
    try:
        open_time = dt.time(int(settings.get('market_open_hour', 9)), int(settings.get('market_open_minute', 30)))
        close_time = dt.time(int(settings.get('market_close_hour', 16)), int(settings.get('market_close_minute', 0)))
    except (TypeError, ValueError):
        open_time, close_time = dt.time(9, 30), dt.time(16, 0)
    return MarketClock(open_time, close_time, settings.get('extra_market_holidays') or [])


# A ticker as Robinhood writes it: QQQ, BRK.B
SYMBOL = re.compile(r'[A-Z][A-Z0-9.-]{0,9}')


def validate_risk_settings(settings):
    """Return an error message if a risk setting is out of range, else None (normalizes in place)."""
    stocks = settings.get('stocks') or []
    if not isinstance(stocks, list) or not all(isinstance(s, str) for s in stocks):
        return 'stocks must be a list of ticker symbols'
    settings['stocks'] = [s.strip().upper() for s in stocks]
    for symbol in settings['stocks']:
        if not SYMBOL.fullmatch(symbol):
            return f"'{symbol}' is not a valid ticker symbol"

    limits = {
        'trading_buffer': (0.0001, 0.5),
        'limit_offset_pct': (0, 0.05),
        'stop_loss_pct': (0, 0.5),
        'take_profit_pct': (0, 5),
        'max_daily_loss_pct': (0, 0.5),
        'max_cash_per_stock': (0, 1),
        'max_invested_pct': (0.05, 1),
        'max_similar_pct': (0.05, 1),
    }
    defaults = default_settings()
    for key, (low, high) in limits.items():
        try:
            value = float(settings.get(key, defaults[key]))
        except (TypeError, ValueError):
            return f'{key} must be a number'
        if not low <= value <= high:
            return f'{key} must be between {low} and {high}'
        settings[key] = value
    settings['pdt_guard'] = bool(settings.get('pdt_guard', True))

    if settings.get('timeframe', 'intraday') not in TIMEFRAMES:
        return f'timeframe must be one of: {", ".join(TIMEFRAMES)}'
    whole_numbers = {
        'check_interval': (5, 3600),  # seconds; any faster would hammer Robinhood
        'sma_window': (2, 500),
        'min_shares_to_buy': (1, 1_000_000),
        'swing_sma_days': (2, 200),
        'swing_decision_lead_minutes': (1, 120),
    }
    for key, (low, high) in whole_numbers.items():
        try:
            value = int(settings.get(key, low))
        except (TypeError, ValueError):
            return f'{key} must be a whole number'
        if not low <= value <= high:
            return f'{key} must be between {low} and {high}'
        settings[key] = value
    try:
        buffer = float(settings.get('swing_buffer', 0.03))
    except (TypeError, ValueError):
        return 'swing_buffer must be a number'
    if not 0.001 <= buffer <= 0.5:
        return 'swing_buffer must be between 0.001 and 0.5'
    settings['swing_buffer'] = buffer
    settings['preferences'], error = validate_preferences(settings.get('preferences'))
    if error:
        return error
    for key, default in (
        ('fractional_shares', False),
        ('suggest_stocks', True),
        ('auto_backtest', True),
        ('auto_apply_backtest', True),
    ):
        settings[key] = settings.get(key, default)
        if not isinstance(settings[key], bool):
            return f'{key} must be true or false'
    return validate_strategy_settings(settings)


STRATEGY_NUMBERS = {
    # key: (type, low, high)
    'rsi_period': (int, 2, 100),
    'rsi_buy_below': (float, 1, 99),
    'rsi_sell_above': (float, 1, 99),
    'bb_period': (int, 3, 200),
    'bb_std': (float, 0.5, 5),
    'cross_fast': (int, 2, 200),
    'cross_slow': (int, 3, 400),
    'macd_fast': (int, 2, 100),
    'macd_slow': (int, 3, 200),
    'macd_signal': (int, 2, 100),
    'trend_slow': (int, 20, 400),
    'trend_buffer': (float, 0, 0.3),
    'trend_rebound': (float, 0, 0.5),
    'core_pct': (float, 0, 0.9),
    'mid_term_days': (int, 40, 189),
    'mid_term_buffer': (float, 0, 0.3),
    'long_term_days': (int, 190, 600),
    'long_term_buffer': (float, 0, 0.3),
}


def paper_only_problem(settings):
    """Why these settings can't trade a real account, or None. The owner approved these choices for paper only."""
    if settings.get('strategy') == CORE_STYLE and settings.get('trading_mode') == 'live':
        return f'"{STRATEGIES[CORE_STYLE]}" is for paper trading only. Pick another strategy for your real account.'
    if settings.get('fractional_shares') and settings.get('trading_mode') == 'live':
        return 'Fractional shares are for paper trading only. Turn them off in Settings before using your real account.'
    return None


def validate_strategy_settings(settings):
    """Error message for a bad strategy choice or parameter, else None (normalizes in place)."""
    name = settings.get('strategy', 'sma')
    if name not in STRATEGIES:
        return f'strategy must be one of: {", ".join(STRATEGIES)}'
    if name in DAILY_STRATEGIES and settings.get('timeframe') != 'swing':
        return f'{STRATEGIES[name]} decides once a day, so it needs the timeframe "swing"'
    problem = paper_only_problem(settings)
    if problem:
        return problem
    defaults = default_settings()
    for key, (kind, low, high) in STRATEGY_NUMBERS.items():
        try:
            value = kind(float(settings.get(key, defaults[key])))
        except (TypeError, ValueError):
            return f'{key} must be a number'
        if not low <= value <= high:
            return f'{key} must be between {low} and {high}'
        settings[key] = value
    if settings['rsi_buy_below'] >= settings['rsi_sell_above']:
        return 'rsi_buy_below must be lower than rsi_sell_above'
    if settings['cross_fast'] >= settings['cross_slow']:
        return 'cross_fast must be shorter than cross_slow'
    if settings['macd_fast'] >= settings['macd_slow']:
        return 'macd_fast must be shorter than macd_slow'
    # The band includes the current price, which can be at most (n-1)/sqrt(n) standard
    # deviations from the mean, so a wider band could never be crossed
    reach = (settings['bb_period'] - 1) / settings['bb_period'] ** 0.5
    if settings['bb_std'] >= reach:
        return (
            f'bb_std {settings["bb_std"]:g} can never trigger with a {settings["bb_period"]}-bar band '
            f'(the most a price can reach is {reach:.2f}); use a smaller bb_std or a longer bb_period'
        )
    return None
