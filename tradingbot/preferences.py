"""
What the user wants from a strategy: how much risk, how long to hold, which strategies.

Stored under settings['preferences']. The optimizer turns them into the candidate
strategies it tests (candidates()) and the way it ranks them (score()), so two people
watching the same symbols can get different recommendations.
"""

from .strategy import STRATEGIES

# drawdown_weight: how many points of yearly return one point of drawdown costs in the score.
# core_pct: the share always held by the core style; 0 leaves that style out, as it would equal trend_hold.
# stop_losses / max_cash_per_stock: the only risk settings the optimizer may choose from.
RISK_PROFILES = {
    'conservative': {
        'label': 'Conservative',
        'max_drawdown_pct': 0.10,
        'drawdown_weight': 1.0,
        'max_cash_per_stock': 0.15,
        'core_pct': 0.0,
        'stop_losses': (0.05, 0.08),
    },
    'balanced': {
        'label': 'Balanced',
        'max_drawdown_pct': 0.20,
        'drawdown_weight': 0.5,
        'max_cash_per_stock': 0.25,
        'core_pct': 0.0,
        'stop_losses': (0.08, 0.12),
    },
    'aggressive': {
        'label': 'Aggressive',
        'max_drawdown_pct': 0.35,
        'drawdown_weight': 0.2,
        'max_cash_per_stock': 0.35,
        'core_pct': 0.5,
        'stop_losses': (0.10, 0.0),  # 0 = no stop-loss
    },
}

# A drawdown past the user's limit costs this much per point on top of the profile's weight
OVER_LIMIT_WEIGHT = 2.0

# What the user wants most. It decides how score() ranks results.
GOALS = {
    'ratio': 'Most profit for its largest fall',
    'balance': 'Most profit after a penalty for falls',
}
# A fall smaller than this counts as this much, or a setup that hardly traded would have a huge ratio
SMALLEST_FALL = 0.02

# How often the automatic test may change the strategy: {key: (label, calendar days between decisions)}.
# Every extra decision is another chance for luck to pass.
DECISION_PERIODS = {
    'quarter': ('Every quarter', 91),
    'month': ('Every month', 30),
    'day': ('After every test', 0),
}

# How sure a test must be that the new setup suits the user better than the current one. 0.9 = 90%.
# Measured in notes/future/2026-12-30-strategy-approaches.md.
DEFAULT_CONFIDENCE = 0.9
MIN_CONFIDENCE = 0.5
MAX_CONFIDENCE = 0.99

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


MID_TERM = {'strategy': 'mid_term', 'mid_term_days': 126, 'mid_term_buffer': 0.03}
LONG_TERM = {'strategy': 'long_term', 'long_term_days': 252, 'long_term_buffer': 0.05}
BUY_HOLD = {'strategy': 'buy_hold'}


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
            MID_TERM,
            LONG_TERM,
        ),
    },
}


def _every_variation():
    """The variations of all holding times together, each once, and buying for good."""
    out = []
    for horizon in HORIZONS.values():
        out += [variation for variation in horizon['variations'] if variation not in out]
    return (*out, BUY_HOLD)


HORIZONS['any'] = {'label': 'Any', 'variations': _every_variation()}


def default_preferences():
    """A fresh copy of the preferences used until the user picks their own."""
    return {
        'goal': 'ratio',
        'risk_tolerance': 'balanced',
        'horizon': 'any',
        'max_drawdown_pct': None,  # None = the risk profile's own limit
        'strategies': None,  # None = all of them, also ones added later
        'confidence': DEFAULT_CONFIDENCE,
        'decide_every': 'quarter',
    }


# What horizon and strategies defaulted to before there was a goal to pick
_OLD_HORIZON = 'weeks'
_OLD_STRATEGIES = {'sma', 'rsi', 'bollinger', 'sma_cross', 'macd', 'trend_hold'}


def upgrade_preferences(saved):
    """
    Preferences saved before goals existed, with the holding time and strategies that were still at
    their old defaults moved to the new ones, so every holding style is compared. The settings file
    always holds the defaults too, so they would otherwise look like the user's own choice.
    """
    if not isinstance(saved, dict) or 'goal' in saved:
        return saved
    prefs = {**saved, 'goal': default_preferences()['goal']}
    if prefs.get('horizon') == _OLD_HORIZON:
        del prefs['horizon']
    chosen = prefs.get('strategies')
    if isinstance(chosen, list) and len(chosen) == len(_OLD_STRATEGIES) and all(s in _OLD_STRATEGIES for s in chosen):
        del prefs['strategies']
    return prefs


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

    choices_of = {
        'goal': GOALS,
        'risk_tolerance': RISK_PROFILES,
        'horizon': HORIZONS,
        'decide_every': DECISION_PERIODS,
    }
    for key, choices in choices_of.items():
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

    try:
        prefs['confidence'] = float(prefs['confidence'])
    except (TypeError, ValueError):
        return None, 'confidence must be a number'
    if not MIN_CONFIDENCE <= prefs['confidence'] <= MAX_CONFIDENCE:  # also refuses NaN
        return None, f'confidence must be between {MIN_CONFIDENCE} and {MAX_CONFIDENCE}'

    chosen = prefs['strategies']
    if chosen is None:
        return prefs, None
    if not isinstance(chosen, list) or not chosen:
        return None, 'strategies must list at least one strategy'
    if any(not isinstance(name, str) or name not in STRATEGIES for name in chosen):
        return None, f'strategies may only contain: {", ".join(STRATEGIES)}'
    prefs['strategies'] = [name for name in STRATEGIES if name in chosen] if set(chosen) != set(STRATEGIES) else None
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
    variations = [*HORIZONS[prefs['horizon']]['variations']]
    if risk['core_pct']:
        core = {'strategy': 'core_trend', 'core_pct': risk['core_pct']}
        variations += [{**v, **core} for v in variations if v['strategy'] == 'trend_hold']
    return [
        {
            'timeframe': 'swing',
            **variation,
            'stop_loss_pct': stop_loss,
            'max_cash_per_stock': risk['max_cash_per_stock'],
        }
        for variation in variations
        if prefs['strategies'] is None or variation['strategy'] in prefs['strategies']
        for stop_loss in risk['stop_losses']
    ]


def return_per_fall(annual_return, max_drawdown):
    """Yearly return divided by the largest fall. 0.5 = a fall twice as large as a year's return."""
    return annual_return / max(max_drawdown, SMALLEST_FALL)


def score(annual_return, max_drawdown, prefs):
    """
    How well a result fits this user. Higher is better; 0 = staying in cash.

    For the goal 'ratio': yearly return divided by the largest fall, cut down steeply once that fall is
    past the user's limit. For 'balance': yearly return minus what its fall costs at this risk level.
    """
    if prefs['goal'] == 'ratio':
        if annual_return <= 0:
            return annual_return
        within_limit = min(1.0, drawdown_limit(prefs) / max(max_drawdown, SMALLEST_FALL))
        return return_per_fall(annual_return, max_drawdown) * within_limit**2
    over_limit = max(0.0, max_drawdown - drawdown_limit(prefs))
    weight = RISK_PROFILES[prefs['risk_tolerance']]['drawdown_weight']
    return annual_return - weight * max_drawdown - OVER_LIMIT_WEIGHT * over_limit
