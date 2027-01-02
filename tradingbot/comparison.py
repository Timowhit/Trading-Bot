"""
Strategies side by side: up to three setups fixed on day one, each on its own pretend money, next
to buying and holding. Nobody, the bot included, could have picked them knowing what came next.

Every setup is replayed by run_backtest over the days since the start, so it follows the same rules
and costs as the bot. Earlier closes only warm up the signals. Nothing here talks to the broker, the
database or the bot: it takes closes and returns figures.
"""

import copy
import datetime as dt

from .backtest import DEFAULT_SPREAD_PCT, run_backtest
from .optimizer import (
    STARTING_CASH,
    STRATEGY_KEYS,
    buy_and_hold_returns,
    chance_better,
    describe,
    growth,
    measure,
    thin,
    to_bars,
)
from .preferences import preferences_from
from .settings import default_settings, is_swing, stocks_from, validate_risk_settings
from .strategy import STRATEGIES

MIN_SETUPS, MAX_SETUPS = 2, 3
NEEDED_DAYS = 60  # trading days before a comparison says anything about who leads
NEEDED_TRADES = 5  # finished trades in every setup before that

CURRENT = 'current'
HELD = 'held'
HELD_LABEL = 'Buy and hold'
KEYS = ('first', 'second', 'third')  # names of the lines on the page
SUGGESTED_RSI = {'strategy': 'rsi', 'rsi_period': 21, 'rsi_buy_below': 35, 'rsi_sell_above': 65}
SUGGESTED = ('rsi', 'core_trend', 'long_term')


def _setup(settings, changes):
    """Everything that decides how one setup trades. Always daily, and on paper whatever the bot does."""
    full = {**default_settings(), **copy.deepcopy(settings), **changes, 'timeframe': 'swing', 'trading_mode': 'paper'}
    return {key: full[key] for key in STRATEGY_KEYS}


def options(settings):
    """
    The setups the owner can choose from: {id: {'label', 'description', 'settings', 'suggested'}}.

    The one the bot trades with now comes first if it trades on daily prices. The others use the numbers
    from the settings, except RSI, where it is the setup of the paper run. Buying and holding is always shown.
    """
    found = {}
    if is_swing(settings) and settings.get('strategy') != 'buy_hold':
        found[CURRENT] = _setup(settings, {})
    for name in STRATEGIES:
        if name == 'buy_hold':
            continue
        setup = _setup(settings, SUGGESTED_RSI if name == 'rsi' else {'strategy': name})
        if setup != found.get(CURRENT):
            found[name] = setup
    suggested = {name if name in found else CURRENT for name in SUGGESTED}
    return {
        key: {
            'label': STRATEGIES[setup['strategy']],
            'description': describe(setup).removeprefix(f'{STRATEGIES[setup["strategy"]]}, '),
            'settings': setup,
            'suggested': key in suggested,
        }
        for key, setup in found.items()
    }


def first_day(clock, now):
    """The first trading day whose close is still to come: a comparison never includes a day already known."""
    day = now.date()
    session = clock.session(day)
    while not session or now >= session[1]:
        day += dt.timedelta(days=1)
        session = clock.session(day)
    return day


def freeze(settings, chosen, clock, now, version):
    """
    Everything a comparison depends on, saved once and never changed.

    Args:
        settings: the bot's settings; stocks, limits and preferences are copied from them
        chosen: ids from options()
        version: of the calculation (autotest.METHOD_VERSION)

    Returns:
        (frozen dict, None), or (None, why not) written for the owner
    """
    offered = options(settings)
    if not isinstance(chosen, list) or not all(isinstance(key, str) and key in offered for key in chosen):
        return None, 'Choose from the strategies in the list.'
    chosen = list(dict.fromkeys(chosen))
    if not MIN_SETUPS <= len(chosen) <= MAX_SETUPS:
        return None, f'Choose {MIN_SETUPS} or {MAX_SETUPS} strategies.'
    setups = []
    for key, choice in zip(KEYS, chosen):
        setup = offered[choice]
        problem = validate_risk_settings({**default_settings(), **copy.deepcopy(setup['settings'])})
        if problem:
            return None, f'{setup["label"]}: {problem}'
        setups.append({'key': key, **{field: setup[field] for field in ('label', 'description', 'settings')}})
    return {
        'version': version,
        'start': first_day(clock, now).isoformat(),
        'cash': STARTING_CASH,
        'spread_pct': DEFAULT_SPREAD_PCT,
        'stocks': stocks_from(settings),
        'preferences': preferences_from(settings),
        'setups': setups,
    }, None


def _counted_days(frozen, closes, clock):
    """
    (days, waiting): the trading days since the start up to the first one without a close for every
    stock, and {'day', 'stocks'} for that one. None when simply no newer day is in yet.
    """
    known = {symbol: {day for day, _ in closes.get(symbol, [])} for symbol in frozen['stocks']}
    newest = max((max(days) for days in known.values() if days), default=None)
    day, days = dt.date.fromisoformat(frozen['start']), []
    while newest and day <= newest:
        if clock.is_trading_day(day):
            without = [symbol for symbol in frozen['stocks'] if day not in known[symbol]]
            if without:
                return days, {'day': day.isoformat(), 'stocks': without}
            days.append(day)
        day += dt.timedelta(days=1)
    return days, None


def calculate(frozen, closes, clock):
    """
    How every setup has done since the start.

    Args:
        frozen: from freeze()
        closes: {symbol: [(date, close)]}, oldest first
        clock: MarketClock

    Returns:
        JSON-ready dict: `days` counted, the last one (`through`), the day it is `waiting` for, one row per
        setup and for buying and holding, `points` for the chart (1.05 = up 5%) and the verdict
    """
    days, waiting = _counted_days(frozen, closes, clock)
    if not days:
        return {'through': None, 'days': 0, 'waiting': waiting, 'rows': [], 'points': [], **_early(0, [])}
    history = {symbol: [bar for bar in closes[symbol] if bar[0] <= days[-1]] for symbol in frozen['stocks']}
    bars = to_bars(history, frozen['stocks'])
    prefs = frozen['preferences']

    returns, rows = {}, []
    for setup in frozen['setups']:
        # The daily loss limit can't trip with one decision a day (see optimizer.replay)
        replayed = {**setup['settings'], 'max_daily_loss_pct': 0.0, 'spread_pct': frozen['spread_pct']}
        result = run_backtest(bars, replayed, frozen['cash'], trade_days=set(days))
        values = [frozen['cash'], *(equity for _, equity in result['equity_curve'])]
        returns[setup['key']] = [now / before - 1 for before, now in zip(values, values[1:])]
        rows.append({**_row(setup['key'], setup['label'], returns[setup['key']], prefs), 'trades': result['trades']})
        rows[-1]['finished'] = result['round_trips']
    returns[HELD] = buy_and_hold_returns(history, frozen['stocks'], days)
    rows.append({**_row(HELD, HELD_LABEL, returns[HELD], prefs), 'trades': len(frozen['stocks']), 'finished': 0})

    lines = {key: growth(values) for key, values in returns.items()}
    points = [
        {'day': day.isoformat(), **{key: round(line[i], 5) for key, line in lines.items()}}
        for i, day in enumerate(days)
    ]
    return {
        'through': days[-1].isoformat(),
        'days': len(days),
        'waiting': waiting,
        'rows': rows,
        'points': thin(points),
        **_verdict(len(days), rows, returns, prefs),
    }


def _row(key, label, returns, prefs):
    stats = measure(returns, prefs)
    return {
        'key': key,
        'label': label,
        'total_return': stats['total_return'],
        'max_drawdown': stats['max_drawdown'],
        # A yearly figure made from a few weeks would be wildly off
        'ratio': stats['ratio'] if len(returns) >= NEEDED_DAYS else None,
    }


def _early(days, rows):
    missing = []
    if days < NEEDED_DAYS:
        missing.append(f'{NEEDED_DAYS} trading days ({days} so far)')
    fewest = min((row['finished'] for row in rows if row['key'] != HELD), default=0)
    if fewest < NEEDED_TRADES:
        missing.append(f'{NEEDED_TRADES} finished trades in every strategy (the fewest so far is {fewest})')
    if not missing:
        return None
    return {'status': 'early', 'message': f'Too early to tell. It takes {" and ".join(missing)}.'}


def _verdict(days, rows, returns, prefs):
    """Who leads for the owner's goal, and whether the lead is surer than the bar they set for the backtests."""
    early = _early(days, rows)
    if early:
        return early
    scores = {row['key']: measure(returns[row['key']], prefs)['score'] for row in rows}
    leader = max(rows, key=lambda row: scores[row['key']])
    others = [key for key in returns if key != leader['key']]
    chance = min(chance_better(returns[leader['key']], returns[key], prefs) for key in others)
    bar = prefs['confidence']
    if chance >= bar:
        message = f'{leader["label"]} leads, and that is {chance:.0%} sure. Past results do not promise future ones.'
    else:
        message = f'{leader["label"]} is ahead, but only {chance:.0%} sure. It takes {bar:.0%} to call it a lead.'
    return {
        'status': 'clear' if chance >= bar else 'unsure',
        'leader': leader['key'],
        'chance': chance,
        'message': message,
    }
