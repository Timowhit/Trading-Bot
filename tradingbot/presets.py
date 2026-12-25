"""
Market presets and market-regime detection.

A preset is a ready-made set of symbols and strategy knobs for one kind of
market. detect() reads SPY (and VIXY as a volatility proxy) through the broker
and recommends a preset; classify() holds the rules and is pure, so it can be
tested and backtested on its own.
"""

import datetime as dt
import logging

from .settings import is_swing, stocks_from

log = logging.getLogger(__name__)

MARKET_PRESETS = {
    'bullish': {
        'name': 'Bullish Growth',
        'description': 'Aggressive growth strategy for rising markets',
        'icon': '🚀',
        'color': '#00c853',
        'stocks': ['QQQ', 'VGT', 'SMH', 'XLK', 'SOXX'],
        'trading_buffer': 0.025,  # 2.5% - Less sensitive, ride the trend
        'sma_window': 15,  # Longer window for trend following
        'max_cash_per_stock': 0.30,  # Larger positions in bull market
        'min_shares_to_buy': 1,
        'check_interval': 45,  # Less frequent checks
        'rationale': 'Focus on high-growth tech ETFs with larger positions to maximize gains in uptrending markets.',
    },
    'bearish': {
        'name': 'Bearish Defense',
        'description': 'Defensive strategy for declining markets',
        'icon': '🛡️',
        'color': '#ff5252',
        'stocks': ['SH', 'GLD', 'TLT', 'XLU', 'VPU'],
        'trading_buffer': 0.015,  # 1.5% - More responsive to catch reversals
        'sma_window': 8,  # Shorter window for quicker signals
        'max_cash_per_stock': 0.15,  # Smaller positions, preserve capital
        'min_shares_to_buy': 1,
        'check_interval': 20,  # More frequent monitoring
        'rationale': 'Inverse and defensive ETFs (gold, bonds, utilities) with smaller positions to preserve capital.',
    },
    'volatile': {
        'name': 'High Volatility',
        'description': 'Cautious strategy for turbulent markets',
        'icon': '⚡',
        'color': '#ff9800',
        'stocks': ['SPLV', 'USMV', 'VYM', 'SCHD', 'XLP'],
        'trading_buffer': 0.035,  # 3.5% - Avoid whipsaws
        'sma_window': 10,
        'max_cash_per_stock': 0.12,  # Very small positions
        'min_shares_to_buy': 1,
        'check_interval': 25,
        'rationale': 'Low-volatility and dividend ETFs with tight position sizing to reduce risk in choppy markets.',
    },
    'stagnant': {
        'name': 'Sideways Income',
        'description': 'Income-focused strategy for flat markets',
        'icon': '📊',
        'color': '#9c27b0',
        'stocks': ['VYM', 'SCHD', 'HDV', 'DVY', 'JEPI'],
        'trading_buffer': 0.02,  # 2% - Standard buffer
        'sma_window': 12,
        'max_cash_per_stock': 0.25,
        'min_shares_to_buy': 1,
        'check_interval': 60,  # Less frequent in sideways market
        'rationale': 'High-dividend ETFs for income generation when capital appreciation is limited.',
    },
    'recovery': {
        'name': 'Market Recovery',
        'description': 'Balanced strategy for recovering markets',
        'icon': '📈',
        'color': '#2196f3',
        'stocks': ['VTI', 'SPY', 'IWM', 'XLF', 'VB'],
        'trading_buffer': 0.02,
        'sma_window': 12,
        'max_cash_per_stock': 0.22,
        'min_shares_to_buy': 1,
        'check_interval': 30,
        'rationale': 'Broad market and small-cap ETFs to capture recovery gains across all sectors.',
    },
    'correction': {
        'name': 'Correction Mode',
        'description': 'Opportunistic buying during pullbacks',
        'icon': '🎯',
        'color': '#00bcd4',
        'stocks': ['VOO', 'QQQ', 'VTI', 'SCHG', 'VUG'],
        'trading_buffer': 0.018,  # Slightly more sensitive for dip buying
        'sma_window': 10,
        'max_cash_per_stock': 0.20,
        'min_shares_to_buy': 1,
        'check_interval': 25,
        'rationale': 'Quality broad-market ETFs positioned for dip-buying opportunities during market corrections.',
    },
}

# Settings a preset controls; everything else (risk limits, halt state, paper
# portfolio, PDT history) is kept when a preset is applied
PRESET_KEYS = ('stocks', 'trading_buffer', 'sma_window', 'max_cash_per_stock', 'min_shares_to_buy', 'check_interval')

DEFAULT_PRESET = 'stagnant'


def preset_changes(name, now=None):
    """The settings changes that applying preset `name` makes (unknown names fall back to the default)."""
    if name not in MARKET_PRESETS:
        name = DEFAULT_PRESET
    preset = MARKET_PRESETS[name]
    changes = {key: (list(preset[key]) if key == 'stocks' else preset[key]) for key in PRESET_KEYS}
    changes['preset_applied'] = name
    changes['preset_applied_at'] = (now or dt.datetime.now()).strftime('%Y-%m-%d %H:%M:%S')
    return changes


def preview_notes(before, after, held):
    """
    What the owner should know before the settings `before` become `after`, one sentence each.

    Args:
        held: symbols the bot holds in the account it trades
    """
    notes = []
    leaving = sorted(symbol for symbol in held if symbol not in stocks_from(after))
    if leaving:
        notes.append(
            f"The bot still holds {', '.join(leaving)}. It keeps watching and sells by your rules, but won't buy more."
        )
    unused = after.get('strategy', 'sma') != 'sma' or is_swing(after)
    if unused and any(before.get(key) != after.get(key) for key in ('trading_buffer', 'sma_window')):
        notes.append('The trading buffer and SMA window are used only by the SMA strategy in the intraday style.')
    return notes


def classify(spy_change_pct, weekly_change, vix_level):
    """(condition, confidence %) from SPY's daily and 5-day change and an estimated VIX level."""
    if vix_level > 28 or abs(spy_change_pct) > 2.5:
        return 'volatile', min(90, 60 + vix_level)
    if weekly_change > 2 and spy_change_pct > 0:
        return 'bullish', min(90, 50 + weekly_change * 10)
    if weekly_change < -2 and spy_change_pct < 0:
        return 'bearish', min(90, 50 + abs(weekly_change) * 10)
    if weekly_change < -3 and spy_change_pct > 0:
        return 'correction', 65  # down on the week but stabilizing
    if 0 < weekly_change < 2 and spy_change_pct > 0.5:
        return 'recovery', 60
    if abs(weekly_change) < 1 and abs(spy_change_pct) < 0.5:
        return 'stagnant', 70
    return 'stagnant', 50


def vix_from_vixy(vixy_change_pct):
    """Rough VIX level from VIXY's daily move (VIX itself isn't quoted by Robinhood)."""
    if vixy_change_pct > 10:
        return 35
    if vixy_change_pct > 5:
        return 28
    if vixy_change_pct < -5:
        return 15
    return 20


def _pct(now, before):
    return (now - before) / before * 100 if before > 0 else 0


class MarketRegimeDetector:
    """
    Args:
        broker: needs quote(symbol) -> dict and daily_closes(symbol, span) -> [float]
        login_check: callable returning None when the broker is ready, else an error message
        cache_seconds: reuse a successful result this long
    """

    def __init__(self, broker, login_check, cache_seconds=300):
        self.broker = broker
        self.login_check = login_check
        self.cache_seconds = cache_seconds
        self.last = None  # last successful result

    @staticmethod
    def _fallback(error, **extra):
        return {
            'condition': DEFAULT_PRESET,
            'confidence': 50,
            'spy_change': 0,
            'weekly_change': 0,
            'vix_level': 20,
            'spy_price': 0,
            'error': error,
            **extra,
            'detected_at': dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        }

    def detect(self, use_cache=True):
        if use_cache and self.last:
            try:
                cached = dt.datetime.strptime(self.last['detected_at'], '%Y-%m-%d %H:%M:%S')
                age = (dt.datetime.now() - cached).total_seconds()
                if age < self.cache_seconds:
                    log.debug(f'Using cached market condition (age: {int(age)}s)')
                    return self.last
            except (KeyError, ValueError):
                pass

        error = self.login_check()
        if error:
            return self._fallback(error, **({'needs_auth': True} if 'auth' in error.lower() else {}))

        try:
            log.debug('Fetching market data from Robinhood...')
            spy = self.broker.quote('SPY')
            spy_price = float(spy.get('last_trade_price', 0))
            spy_change = _pct(spy_price, float(spy.get('previous_close', spy_price)))

            closes = self.broker.daily_closes('SPY', 'week')
            weekly_change = _pct(spy_price, closes[0]) if len(closes) >= 5 else spy_change

            vix_level = 20
            try:
                vixy = self.broker.quote('VIXY')
                if vixy:
                    vixy_price = float(vixy.get('last_trade_price', 0))
                    vix_level = vix_from_vixy(_pct(vixy_price, float(vixy.get('previous_close', vixy_price))))
            except Exception:
                pass

            condition, confidence = classify(spy_change, weekly_change, vix_level)
            result = {
                'condition': condition,
                'confidence': confidence,
                'spy_change': round(spy_change, 2),
                'weekly_change': round(weekly_change, 2),
                'vix_level': vix_level,
                'spy_price': round(spy_price, 2),
                'detected_at': dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            }
            self.last = result
            log.info(f'Market condition detected: {condition} (confidence: {confidence}%)')
            return result
        except Exception as e:
            log.warning(f'Error detecting market condition: {e}')
            return self._fallback('Could not detect market conditions. See the server log for details.')
