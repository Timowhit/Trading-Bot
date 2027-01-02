"""
Walk-forward testing: which strategy fits this user's preferences, judged only on
days it had not seen.

1. Every candidate (preferences.candidates) and the user's own strategy are replayed over
   the whole history by run_backtest, the same engine and risk rules the bot trades with.
2. The history is cut into quarters. For each one, the best candidate over the two years
   BEFORE it is picked, and only the quarter itself counts towards the result.
3. Those quarters joined together are the "unseen" result. A switch is recommended only if
   it passes every check in _checks(), so "keep what you have" is the normal answer.

Nothing here talks to the broker or the database; it takes daily closes and settings.
"""

import datetime as dt
import hashlib
import math
import random
import time
from dataclasses import dataclass

from .backtest import DEFAULT_SPREAD_PCT, run_backtest
from .engine import CORE_STYLE
from .market_clock import ET
from .performance import max_drawdown
from .preferences import candidates, drawdown_limit, preferences_from, return_per_fall, score
from .settings import default_settings, is_swing, stocks_from, style_name
from .strategy import STRATEGIES

TRADING_DAYS_PER_YEAR = 252
TRAIN_DAYS = 2 * TRADING_DAYS_PER_YEAR
TEST_DAYS = 63  # one quarter
MIN_FOLDS = 4  # fewer unseen quarters than this says too little: no verdict

STARTING_CASH = 10_000.0

MIN_ROUND_TRIPS = 8  # closed trades in the unseen quarters
CONFIDENCE_SIMULATIONS = 400
MIN_WINNING_FOLDS = 0.5

OUTCOME_SIMULATIONS = 400
OUTCOME_BLOCK_DAYS = 21  # resample whole months, so losing streaks survive the shuffle
OUTCOME_SEED = 7  # same data in, same numbers out

CHART_POINTS = 200

# Settings that define a strategy and its risk rules (what a run is about)
STRATEGY_KEYS = (
    'timeframe',
    'strategy',
    'swing_sma_days',
    'swing_buffer',
    'rsi_period',
    'rsi_buy_below',
    'rsi_sell_above',
    'bb_period',
    'bb_std',
    'cross_fast',
    'cross_slow',
    'macd_fast',
    'macd_slow',
    'macd_signal',
    'trend_slow',
    'trend_buffer',
    'trend_rebound',
    'core_pct',
    'mid_term_days',
    'mid_term_buffer',
    'long_term_days',
    'long_term_buffer',
    'stop_loss_pct',
    'take_profit_pct',
    'max_cash_per_stock',
    'max_invested_pct',
    'max_similar_pct',
    'min_shares_to_buy',
    'fractional_shares',
    'limit_offset_pct',
)

# Settings each strategy reads in swing mode, to describe it and to compare two setups
PARAMETER_KEYS = {
    'sma': ('swing_sma_days', 'swing_buffer'),
    'rsi': ('rsi_period', 'rsi_buy_below', 'rsi_sell_above'),
    'bollinger': ('bb_period', 'bb_std'),
    'sma_cross': ('cross_fast', 'cross_slow'),
    'macd': ('macd_fast', 'macd_slow', 'macd_signal'),
    'trend_hold': ('trend_slow', 'trend_buffer', 'trend_rebound'),
    'core_trend': ('core_pct', 'trend_slow', 'trend_buffer', 'trend_rebound'),
    'mid_term': ('mid_term_days', 'mid_term_buffer'),
    'long_term': ('long_term_days', 'long_term_buffer'),
    'buy_hold': (),
}
RISK_KEYS = ('stop_loss_pct', 'max_cash_per_stock')


class Cancelled(Exception):
    """The caller asked for the run to stop."""


@dataclass
class Track:
    """One setup replayed over the whole history: a return per day, and the days trades closed."""

    settings: dict
    returns: list
    closed_days: list


def _parameters(settings):
    name = settings.get('strategy', 'sma')
    return (name, *(settings.get(k) for k in PARAMETER_KEYS[name] + RISK_KEYS))


def describe(settings):
    """Short text for a setup, e.g. 'Moving-average crossover (trend), 20 / 50, 8% stop-loss'."""
    name = settings.get('strategy', 'sma')
    p = settings.get
    trend = (
        f'{p("trend_slow")} days, sell {p("trend_buffer"):.0%} below, buy back {p("trend_rebound"):.0%} above the low'
    )
    details = {
        'sma': lambda: f'{p("swing_sma_days")} days, {p("swing_buffer"):.1%} buffer',
        'rsi': lambda: f'{p("rsi_period")} days, buy below {p("rsi_buy_below"):g}, sell above {p("rsi_sell_above"):g}',
        'bollinger': lambda: f'{p("bb_period")} days, {p("bb_std"):g} deviations',
        'sma_cross': lambda: f'{p("cross_fast")} / {p("cross_slow")} days',
        'macd': lambda: f'{p("macd_fast")} / {p("macd_slow")} / {p("macd_signal")} days',
        'trend_hold': lambda: trend,
        'core_trend': lambda: f'keep {p("core_pct"):.0%}, {trend}',
        'mid_term': lambda: f'{p("mid_term_days")} days, sell {p("mid_term_buffer"):.0%} below',
        'long_term': lambda: f'{p("long_term_days")} days, sell {p("long_term_buffer"):.0%} below',
        'buy_hold': lambda: 'no sell signal',
    }[name]()
    stop = p('stop_loss_pct') or 0
    stop_text = f'{stop:.0%} stop-loss' if stop else 'no stop-loss'
    return f'{STRATEGIES[name]}, {details}, {stop_text}'


def in_use(settings):
    """
    The setup the bot trades with now, for the Strategy pages: {'name', 'details'}.

    Intraday has no numbers here: describe() gives the daily ones, which that style does not use.
    """
    stocks = len(stocks_from(settings))
    watched = f'{stocks} {"stock" if stocks == 1 else "stocks"}'
    if is_swing(settings):
        return {'name': style_name(settings), 'details': f'{describe(settings)} · {watched}'}
    stop = settings.get('stop_loss_pct') or 0
    stop_text = f'{stop:.0%} stop-loss' if stop else 'no stop-loss'
    return {
        'name': style_name(settings),
        'details': f'{STRATEGIES[settings.get("strategy", "sma")]}, {stop_text} · {watched}',
    }


def to_bars(history, symbols):
    """
    {symbol: [(date, close)]} -> bars for run_backtest, one per symbol per day at the close,
    in the configured symbol order (the order the bot spends its cash in).
    """
    bars = [
        (dt.datetime.combine(day, dt.time(16, 0), ET), symbol, close)
        for symbol in symbols
        for day, close in history[symbol]
    ]
    bars.sort(key=lambda bar: bar[0])
    return bars


def replay(bars, settings):
    """
    Run one setup over all bars as the bot would in swing mode.

    The daily loss limit is off: the bot looks once a day in swing mode, so the live limit
    has no earlier value that day to compare with and can never trip either.
    """
    setup = {**settings, 'timeframe': 'swing', 'max_daily_loss_pct': 0.0}
    result = run_backtest(bars, setup, STARTING_CASH)
    closing = {}  # date -> equity after the day's last symbol
    for stamp, equity in result['equity_curve']:
        closing[stamp[:10]] = equity
    returns, previous = [], STARTING_CASH
    for equity in closing.values():
        returns.append(equity / previous - 1)
        previous = equity
    closed = [t['time'][:10] for t in result['trade_list'] if t['side'] == 'SELL']
    return Track(setup, returns, closed)


def buy_and_hold_returns(history, symbols, days):
    """Daily returns of equal money in every symbol, held throughout (cash until a symbol starts trading)."""
    closes = {s: dict(history[s]) for s in symbols}
    first, last = {}, {}
    returns, previous = [], 1.0
    for day in days:
        for symbol in symbols:
            price = closes[symbol].get(day)
            if price:
                first.setdefault(symbol, price)
                last[symbol] = price
        value = sum(last[s] / first[s] if s in first else 1.0 for s in symbols) / len(symbols)
        returns.append(value / previous - 1)
        previous = value
    return returns


def growth(returns):
    """Value of 1.0 after each day."""
    out, value = [], 1.0
    for r in returns:
        value *= 1 + r
        out.append(value)
    return out


def measure(returns, prefs):
    """Return, risk and preference score of a list of daily returns."""
    curve = growth(returns)
    total = curve[-1]
    annual = total ** (TRADING_DAYS_PER_YEAR / len(returns)) - 1 if total > 0 else -1.0
    worst = max_drawdown([1.0, *curve])
    mean = sum(returns) / len(returns)
    deviation = math.sqrt(sum((r - mean) ** 2 for r in returns) / len(returns))
    return {
        'total_return': total - 1,
        'annual_return': annual,
        'max_drawdown': worst,
        'ratio': return_per_fall(annual, worst),
        'sharpe': mean / deviation * math.sqrt(TRADING_DAYS_PER_YEAR) if deviation else None,
        'score': score(annual, worst, prefs),
    }


def outcome_range(returns, prefs):
    """
    What a year could look like: many made-up years built from random months of `returns`.

    Returns:
        dict with the low / middle / high yearly return (5th, 50th, 95th percentile) and the
        share of those years that broke the user's drawdown limit or lost money
    """
    rng = random.Random(OUTCOME_SEED)
    limit = drawdown_limit(prefs)
    totals, broke_limit = [], 0
    for _ in range(OUTCOME_SIMULATIONS):
        year = []
        while len(year) < TRADING_DAYS_PER_YEAR:
            start = rng.randrange(len(returns) - OUTCOME_BLOCK_DAYS + 1)
            year.extend(returns[start : start + OUTCOME_BLOCK_DAYS])
        curve = growth(year[:TRADING_DAYS_PER_YEAR])
        totals.append(curve[-1] - 1)
        broke_limit += max_drawdown([1.0, *curve]) > limit
    totals.sort()

    def percentile(p):
        return totals[min(len(totals) - 1, int(p * len(totals)))]

    return {
        'low': percentile(0.05),
        'middle': percentile(0.50),
        'high': percentile(0.95),
        'chance_of_loss': sum(t < 0 for t in totals) / len(totals),
        'chance_over_limit': broke_limit / len(totals),
    }


def chance_better(returns, other, prefs):
    """
    How likely `returns` really suit the user better than `other`, 0.9 = 90%. Both are cut into the
    same random months again and again; this is the share of those shuffles in which `returns` scored
    higher. It says how much the result hangs on a few lucky months, not that the future is alike.
    """
    rng = random.Random(OUTCOME_SEED)
    days, wins = len(returns), 0
    for _ in range(CONFIDENCE_SIMULATIONS):
        ours, theirs = [], []
        while len(ours) < days:
            start = rng.randrange(days - OUTCOME_BLOCK_DAYS + 1)
            ours.extend(returns[start : start + OUTCOME_BLOCK_DAYS])
            theirs.extend(other[start : start + OUTCOME_BLOCK_DAYS])
        wins += _fit(ours[:days], prefs) > _fit(theirs[:days], prefs)
    return wins / CONFIDENCE_SIMULATIONS


def _fit(returns, prefs):
    """measure()['score'] alone, in one pass."""
    value = peak = 1.0
    worst = 0.0
    for r in returns:
        value *= 1 + r
        if value > peak:
            peak = value
        elif 1 - value / peak > worst:
            worst = 1 - value / peak
    annual = value ** (TRADING_DAYS_PER_YEAR / len(returns)) - 1 if value > 0 else -1.0
    return score(annual, worst, prefs)


def fold_starts(day_count):
    """Index of each unseen quarter's first day, lined up so the last one ends on the newest day."""
    count = (day_count - TRAIN_DAYS) // TEST_DAYS
    return [day_count - TEST_DAYS * i for i in range(count, 0, -1)]


def _best(tracks, start, end, prefs):
    """The track with the best score over days [start, end). Ties go to the earlier one (the user's own)."""
    return max(tracks, key=lambda t: measure(t.returns[start:end], prefs)['score'])


def walk_forward(tracks, starts, days, prefs):
    """
    Pick on the past, measure on the quarter that follows, for every quarter.

    Returns:
        (unseen daily returns, folds, closed trades in the unseen quarters)
    """
    unseen, folds, round_trips, previous = [], [], 0, None
    for start in starts:
        end = start + TEST_DAYS
        pick = _best(tracks, start - TRAIN_DAYS, start, prefs)
        quarter = list(pick.returns[start:end])
        if previous is not None and pick is not previous:
            # The replay of `pick` already holds its positions; really switching sells and rebuys
            quarter[0] -= 2 * pick.settings.get('limit_offset_pct', 0.001) + DEFAULT_SPREAD_PCT
        previous = pick
        first_day, last_day = days[start].isoformat(), days[end - 1].isoformat()
        round_trips += sum(first_day <= day <= last_day for day in pick.closed_days)
        unseen.extend(quarter)
        folds.append(
            {
                'start': first_day,
                'end': last_day,
                'picked': describe(pick.settings),
                'expected_annual': measure(pick.returns[start - TRAIN_DAYS : start], prefs)['annual_return'],
                'return': growth(quarter)[-1] - 1,
            }
        )
    return unseen, folds, round_trips


def _checks(tested, held, current, folds, round_trips, prefs, chance):
    """Every test a recommendation must pass, as {key, label, passed} for the page."""
    limit = drawdown_limit(prefs)
    # The plain ratio, so a fall past the limit doesn't make buying and holding easier to beat
    beats = 'ratio' if prefs['goal'] == 'ratio' else 'score'
    held_label = {
        'ratio': f'More return per fall than buying and holding ({tested["ratio"]:.2f} against {held["ratio"]:.2f})',
        'score': 'Suits your risk level better than buying and holding',
    }[beats]
    checks = [
        (
            'trades',
            f'Enough trades to judge ({round_trips} closed, at least {MIN_ROUND_TRIPS})',
            round_trips >= MIN_ROUND_TRIPS,
        ),
        ('profit', 'Made money on unseen prices', tested['total_return'] > 0),
        (
            'drawdown',
            f'Largest fall {tested["max_drawdown"]:.1%} stays within your {limit:.0%} limit',
            tested['max_drawdown'] <= limit,
        ),
        ('buy_and_hold', held_label, tested[beats] > held[beats]),
    ]
    if current:
        checks.append(
            (
                'current',
                f'{chance:.0%} sure to suit you better than your current strategy (at least {prefs["confidence"]:.0%})',
                chance >= prefs['confidence'],
            )
        )
        wins = sum(f['return'] >= f['current_return'] for f in folds)
        label = f'Did at least as well as your current strategy in {wins} of {len(folds)} quarters'
    else:
        wins = sum(f['return'] > 0 for f in folds)
        label = f'Made money in {wins} of {len(folds)} quarters'
    checks.append(('consistent', label, wins >= MIN_WINNING_FOLDS * len(folds)))
    return [{'key': key, 'label': label, 'passed': bool(passed)} for key, label, passed in checks]


def thin(points):
    """At most ~CHART_POINTS of them, always keeping the last."""
    step = max(1, math.ceil(len(points) / CHART_POINTS))
    return points[::-1][::step][::-1]


def _insufficient(days, symbols):
    needed = TRAIN_DAYS + MIN_FOLDS * TEST_DAYS
    return {
        'verdict': 'insufficient_data',
        'summary': f'Only {len(days)} days of prices for {", ".join(symbols) or "these symbols"}; a fair test needs {needed}.',
        'symbols': symbols,
        'days': len(days),
        'recommendation': None,
    }


def evaluate(history, settings, should_stop=lambda: False):
    """
    Test the user's strategy and the alternatives that fit their preferences.

    Args:
        history: {symbol: [(date, close), ...]} oldest first
        settings: the bot's settings (stocks, strategy, risk rules, preferences)
        should_stop: polled between replays; True raises Cancelled

    Returns:
        JSON-ready dict; `verdict` is 'switch', 'keep' or 'insufficient_data', and
        `recommendation.changes` holds the settings to merge when it is 'switch'
    """
    settings = {**default_settings(), **settings}
    prefs = preferences_from(settings)
    symbols = [s for s in history if history[s]]
    days = sorted({day for s in symbols for day, _ in history[s]})
    starts = fold_starts(len(days))
    if len(starts) < MIN_FOLDS:
        return _insufficient(days, symbols)

    bars = to_bars(history, symbols)
    base = {k: settings[k] for k in STRATEGY_KEYS if k in settings}

    # An intraday strategy reads prices seconds apart, so daily closes can't judge it
    current_comparable = is_swing(settings)
    setups = [base] if current_comparable else []
    seen = {_parameters(s) for s in setups}
    for changes in candidates(prefs):
        if changes['strategy'] == CORE_STYLE and settings.get('trading_mode') == 'live':
            continue  # that style is for paper only, so it could not be applied
        setup = {**base, **changes}
        if _parameters(setup) not in seen:
            seen.add(_parameters(setup))
            setups.append(setup)

    tracks = []
    for setup in setups:
        if should_stop():
            raise Cancelled
        tracks.append(replay(bars, setup))
        time.sleep(0)  # let the trading loop and web requests in

    unseen, folds, round_trips = walk_forward(tracks, starts, days, prefs)
    first = starts[0]
    held_returns = buy_and_hold_returns(history, symbols, days)[first:]
    tested, held = measure(unseen, prefs), measure(held_returns, prefs)
    current_returns = tracks[0].returns[first:] if current_comparable else None
    current = measure(current_returns, prefs) if current_comparable else None
    for i, fold in enumerate(folds):
        window = slice(i * TEST_DAYS, (i + 1) * TEST_DAYS)
        fold['buy_and_hold_return'] = growth(held_returns[window])[-1] - 1
        fold['current_return'] = growth(current_returns[window])[-1] - 1 if current_comparable else None

    pick = _best(tracks, len(days) - TRAIN_DAYS, len(days), prefs)
    chance = chance_better(unseen, current_returns, prefs) if current_comparable else None
    checks = _checks(tested, held, current, folds, round_trips, prefs, chance)
    already_best = current_comparable and pick is tracks[0]
    if already_best:
        verdict, summary = 'keep', 'Your current strategy is already the best fit for your preferences.'
    elif all(c['passed'] for c in checks):
        verdict, summary = 'switch', f'{describe(pick.settings)} fits your preferences better.'
    else:
        failed = sum(not c['passed'] for c in checks)
        verdict = 'keep'
        summary = f'No alternative is good enough to recommend: {failed} of {len(checks)} checks failed.'

    curves = [growth(r) for r in (unseen, held_returns)]
    current_curve = growth(current_returns) if current_comparable else [None] * len(unseen)
    chart = [
        {'day': day.isoformat(), 'tested': round(a, 5), 'buy_and_hold': round(b, 5), 'current': c and round(c, 5)}
        for day, a, b, c in zip(days[first:], *curves, current_curve)
    ]
    return {
        'verdict': verdict,
        'summary': summary,
        'symbols': symbols,
        'days': len(days),
        'start': days[first].isoformat(),
        'end': days[-1].isoformat(),
        # Everything needed to repeat this run: the setup, the price range and which prices they were
        'settings': base,
        'history_start': days[0].isoformat(),
        'prices_hash': _prices_hash(history, symbols),
        'preferences': prefs,
        'drawdown_limit': drawdown_limit(prefs),
        'setups_tested': len(setups),
        'current': {
            'description': describe(base) if current_comparable else None,
            'comparable': current_comparable,
            'stats': current,
            'outcomes': outcome_range(current_returns, prefs) if current_comparable else None,
        },
        'tested': {
            'stats': tested,
            'round_trips': round_trips,
            'chance_better': chance,  # than the current strategy; None when that can't be tested
            'outcomes': outcome_range(unseen, prefs),
            # What the picks promised on the days they were chosen on. A big gap to
            # stats.annual_return means the past looked better than it was worth.
            'expected_annual': sum(f['expected_annual'] for f in folds) / len(folds),
        },
        'buy_and_hold': {'stats': held, 'outcomes': outcome_range(held_returns, prefs)},
        'checks': checks,
        'folds': folds,
        'chart': thin(chart),
        'recommendation': {
            'description': describe(pick.settings),
            'changes': {k: pick.settings[k] for k in _setup_keys(pick.settings)},
        }
        if verdict == 'switch'
        else None,
    }


def _prices_hash(history, symbols):
    text = ';'.join(f'{s},{day},{close}' for s in symbols for day, close in history[s])
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _setup_keys(settings):
    return ('timeframe', 'strategy', *PARAMETER_KEYS[settings['strategy']], *RISK_KEYS)
