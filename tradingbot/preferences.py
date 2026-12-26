"""
What the user wants from a strategy: how much risk, how long to hold, which strategies.

Stored under settings['preferences']. The optimizer turns them into the candidate
strategies it tests (candidates()) and the way it ranks them (score()), so two people
watching the same symbols can get different recommendations.
"""

from .strategy import DAILY_STRATEGIES, STRATEGIES

# drawdown_weight: how many points of yearly return one point of drawdown costs in the score.
# stop_losses / max_cash_per_stock: the only risk settings the optimizer may choose from.
RISK_PROFILES = {
    'conservative': {
        'label': 'Conservative',
        'max_drawdown_pct': 0.10,
        'drawdown_weight': 1.0,
        'max_cash_per_stock': 0.15,
        'stop_losses': (0.05, 0.08),
    },
    'balanced': {
        'label': 'Balanced',
        'max_drawdown_pct': 0.20,
        'drawdown_weight': 0.5,
        'max_cash_per_stock': 0.25,
        'stop_losses': (0.08, 0.12),
    },
    'aggressive': {
        'label': 'Aggressive',
        'max_drawdown_pct': 0.35,
        'drawdown_weight': 0.2,
        'max_cash_per_stock': 0.35,
        'stop_losses': (0.10, 0.0),  # 0 = no stop-loss
    },
}

# A drawdown past the user's limit costs this much per point on top of the profile's weight
OVER_LIMIT_WEIGHT = 2.0

# What the automatic test may choose from. Holding for months or for good is the user's own choice.
TESTED_STRATEGIES = {name: label for name, label in STRATEGIES.items() if name not in DAILY_STRATEGIES}

MIN_DRAWDOWN_LIMIT = 0.02
MAX_DRAWDOWN_LIMIT = 0.9


def _sma(days, buffer):
    return {'strategy': 'sma', 'swing_sma_days': days, 'swing_buffer': buffer}


def _rsi(period, buy_below, sell_above):
    return {'strategy': 'rsi', 'rsi_period': period, 'rsi_buy_below': buy_below, 'rsi_sell_above': sell_above}


def _bollinger(period, num_std):
    return {'strategy': 'bollinger', 'bb_period': period, 'bb_std': num_std}


def _cross(fast, slow):
    return {'strategy': 'sma_cross', 'cross_fast': fast, 'cross_slow': slow}


def _macd(fast, slow, signal):
    return {'strategy': 'macd', 'macd_fast': fast, 'macd_slow': slow, 'macd_signal': signal}


def _trend_hold(slow, buffer, rebound):
    return {'strategy': 'trend_hold', 'trend_slow': slow, 'trend_buffer': buffer, 'trend_rebound': rebound}


# Short on purpose: every extra variation is another chance for one to look good by luck.
HORIZONS = {
    'days': {
        'label': 'Days',
        'variations': (
            _sma(10, 0.02),
            _sma(10, 0.03),
            _rsi(7, 30, 70),
            _rsi(14, 30, 70),
            _bollinger(10, 1.5),
            _bollinger(20, 2.0),
            _cross(5, 20),
            _macd(6, 13, 5),
        ),
    },
    'weeks': {
        'label': 'Weeks',
        'variations': (
            _sma(20, 0.03),
            _sma(50, 0.05),
            _rsi(14, 35, 65),
            _rsi(21, 35, 65),
            _bollinger(20, 2.0),
            _bollinger(50, 2.0),
            _cross(10, 30),
            _cross(20, 50),
            _macd(12, 26, 9),
            _trend_hold(200, 0.05, 0.08),
            _trend_hold(200, 0.03, 0.08),
            _trend_hold(150, 0.05, 0.08),
        ),
    },
    'months': {
        'label': 'Months',
        'variations': (
            _sma(100, 0.05),
            _sma(100, 0.10),
            _rsi(28, 40, 60),
            _bollinger(100, 2.0),
            _cross(20, 100),
            _cross(50, 200),
            _macd(24, 52, 18),
            _trend_hold(200, 0.05, 0.08),
            _trend_hold(200, 0.03, 0.08),
            _trend_hold(150, 0.05, 0.08),
        ),
    },
}


def default_preferences():
    """A fresh copy of the preferences used until the user picks their own."""
    return {
        'risk_tolerance': 'balanced',
        'horizon': 'weeks',
        'max_drawdown_pct': None,  # None = the risk profile's own limit
        'strategies': list(TESTED_STRATEGIES),
    }


def validate_preferences(value):
    """
    Returns:
        (preferences, None) with missing keys filled in, or (None, error message)
    """
    if value is None:
        return default_preferences(), None
    if not isinstance(value, dict):
        return None, 'preferences must be an object'
    prefs = default_preferences()
    unknown = set(value) - set(prefs)
    if unknown:
        return None, f'unknown preference: {", ".join(sorted(map(str, unknown)))}'
    prefs.update(value)

    for key, choices in (('risk_tolerance', RISK_PROFILES), ('horizon', HORIZONS)):
        if not isinstance(prefs[key], str) or prefs[key] not in choices:
            return None, f'{key} must be one of: {", ".join(choices)}'

    if prefs['max_drawdown_pct'] is not None:
        try:
            limit = float(prefs['max_drawdown_pct'])
        except (TypeError, ValueError):
            return None, 'max_drawdown_pct must be a number'
        if not MIN_DRAWDOWN_LIMIT <= limit <= MAX_DRAWDOWN_LIMIT:  # also refuses NaN
            return None, f'max_drawdown_pct must be between {MIN_DRAWDOWN_LIMIT} and {MAX_DRAWDOWN_LIMIT}'
        prefs['max_drawdown_pct'] = limit

    chosen = prefs['strategies']
    if not isinstance(chosen, list) or not chosen:
        return None, 'strategies must list at least one strategy'
    if any(not isinstance(name, str) or name not in TESTED_STRATEGIES for name in chosen):
        return None, f'strategies may only contain: {", ".join(TESTED_STRATEGIES)}'
    prefs['strategies'] = [name for name in TESTED_STRATEGIES if name in chosen]
    return prefs, None


def preferences_from(settings):
    """The saved preferences, or the defaults if they are missing or unusable."""
    prefs, error = validate_preferences(settings.get('preferences'))
    return default_preferences() if error else prefs


def drawdown_limit(prefs):
    """Largest peak-to-trough fall the user accepts, as a fraction."""
    return prefs['max_drawdown_pct'] or RISK_PROFILES[prefs['risk_tolerance']]['max_drawdown_pct']


def candidates(prefs):
    """
    The settings changes to test for these preferences. Each is a flat dict that can be
    merged into bot_settings.json as it is.
    """
    risk = RISK_PROFILES[prefs['risk_tolerance']]
    return [
        {
            'timeframe': 'swing',
            **variation,
            'stop_loss_pct': stop_loss,
            'max_cash_per_stock': risk['max_cash_per_stock'],
        }
        for variation in HORIZONS[prefs['horizon']]['variations']
        if variation['strategy'] in prefs['strategies']
        for stop_loss in risk['stop_losses']
    ]


def score(annual_return, max_drawdown, prefs):
    """Yearly return minus what its drawdown costs this user. Higher is better; 0 = staying in cash."""
    over_limit = max(0.0, max_drawdown - drawdown_limit(prefs))
    weight = RISK_PROFILES[prefs['risk_tolerance']]['drawdown_weight']
    return annual_return - weight * max_drawdown - OVER_LIMIT_WEIGHT * over_limit
