"""
Bot settings: built-in defaults, overridden by bot_settings.json.

The Settings page saves to that file; the bot loop and the dashboard read it
on demand, so a saved change applies the next time the bot starts.
"""

import datetime as dt
import json

from .market_clock import MarketClock

# Symbols watched when none are configured
DEFAULT_STOCKS = ["QQQ", "SPY", "VOO", "V", "HOOD"]

# Settings the bot manages itself; the Settings page can't overwrite them
PROTECTED_SETTINGS = ('trading_halted', 'pdt_state')


def default_settings():
    """A fresh copy of the built-in defaults."""
    return {
        'stocks': list(DEFAULT_STOCKS),   # Symbols to monitor
        'trading_buffer': 0.02,           # Deviation from SMA that triggers a trade (0.02 = 2%)
        'sma_window': 12,                 # Price points in the SMA (12 x 30s = 6 minutes)
        'max_cash_per_stock': 0.25,       # Max share of cash per single buy
        'min_shares_to_buy': 1,           # Skip a buy that can't afford at least this many shares
        'check_interval': 30,             # Seconds between price checks
        'auto_refresh': True,             # Dashboard auto-refresh
        'refresh_interval': 30,           # Dashboard refresh interval (seconds)
        'market_open_hour': 9,            # Trading window, Eastern time
        'market_open_minute': 30,
        'market_close_hour': 15,          # 3:59 PM: stop just before the 4 PM close
        'market_close_minute': 59,
        'save_graphs': True,
        'verbose_logging': True,
        # Risk management
        'limit_offset_pct': 0.001,     # Limit orders 0.1% through the market (min 1 cent)
        'stop_loss_pct': 0.05,         # Sell if a position falls 5% below its avg cost (0 = off)
        'take_profit_pct': 0.0,        # Sell if a position rises this much above avg cost (0 = off)
        'max_daily_loss_pct': 0.05,    # Halt trading if equity drops 5% in a day (0 = off)
        'pdt_guard': True,             # Block the 4th day trade in 5 days on accounts under $25k
        'extra_market_holidays': [],   # Extra 'YYYY-MM-DD' dates the market is closed
        'paper_starting_cash': None,   # Paper portfolio start (None = your real cash at first run)
        # Trading style: 'intraday' (check every check_interval seconds, SMA over recent checks)
        # or 'swing' (one decision a day near the close, SMA over daily closes, multi-day holds)
        'timeframe': 'intraday',
        'swing_sma_days': 20,               # daily closes in the swing SMA
        'swing_buffer': 0.03,               # 3% from the daily SMA triggers a swing trade
        'swing_decision_lead_minutes': 15,  # decide this long before the close
        # Notifications (channels are set with NOTIFY_* environment variables, see tradingbot/notify.py)
        'notify_trades': True,
        'notify_halts': True,
        'notify_errors': True,
        'notify_daily_summary': True,
    }


class SettingsFile:
    """bot_settings.json, merged over the defaults on every load."""

    def __init__(self, path):
        self.path = path

    def load(self):
        settings = default_settings()
        try:
            with open(self.path, 'r') as f:
                settings.update(json.load(f))
        except FileNotFoundError:
            pass
        return settings

    def save(self, settings):
        with open(self.path, 'w') as f:
            json.dump(settings, f, indent=2)

    def update(self, **changes):
        """Load, apply changes (a value of None removes the key), save."""
        settings = self.load()
        for key, value in changes.items():
            if value is None:
                settings.pop(key, None)
            else:
                settings[key] = value
        self.save(settings)
        return settings


def stocks_from(settings):
    """Configured symbols, falling back to the defaults when the list is empty."""
    return list(settings.get('stocks') or DEFAULT_STOCKS)


TIMEFRAMES = ('intraday', 'swing')


def is_swing(settings):
    return settings.get('timeframe') == 'swing'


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


def validate_risk_settings(settings):
    """Return an error message if a risk setting is out of range, else None (normalizes in place)."""
    limits = {
        'limit_offset_pct': (0, 0.05),
        'stop_loss_pct': (0, 0.5),
        'take_profit_pct': (0, 5),
        'max_daily_loss_pct': (0, 0.5),
        'max_cash_per_stock': (0, 1),
    }
    for key, (low, high) in limits.items():
        try:
            value = float(settings.get(key, 0))
        except (TypeError, ValueError):
            return f'{key} must be a number'
        if not low <= value <= high:
            return f'{key} must be between {low} and {high}'
        settings[key] = value
    settings['pdt_guard'] = bool(settings.get('pdt_guard', True))

    if settings.get('timeframe', 'intraday') not in TIMEFRAMES:
        return f"timeframe must be one of: {', '.join(TIMEFRAMES)}"
    whole_numbers = {'swing_sma_days': (2, 200), 'swing_decision_lead_minutes': (1, 120)}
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
    return None
