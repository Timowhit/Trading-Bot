"""
Performance statistics from the trade journal and equity snapshots.
Pure functions, shared by the performance page and the backtester.
"""

import datetime as dt
from collections import OrderedDict, defaultdict

from .market_clock import ET

SHARE_TOLERANCE = 1e-6  # fewer shares than this left over is rounding, not a position


def max_drawdown(values):
    """Largest peak-to-trough fall as a fraction (0.12 = 12%)."""
    peak, worst = None, 0.0
    for v in values:
        peak = v if peak is None else max(peak, v)
        if peak:
            worst = max(worst, 1 - v / peak)
    return worst


def daily_pnl(equity_rows):
    """
    {ET date: P/L} from equity snapshots, using each day's last value
    versus the previous day's last value (the first day versus its first value).
    """
    last_by_day = OrderedDict()
    first_value = None
    for row in equity_rows:
        day = dt.datetime.fromisoformat(row['ts']).astimezone(ET).date().isoformat()
        if first_value is None:
            first_value = row['equity']
        last_by_day[day] = row['equity']
    out, prev = OrderedDict(), first_value
    for day, value in last_by_day.items():
        out[day] = round(value - prev, 2)
        prev = value
    return out


def round_trips(trades):
    """
    Pair the buys and sells of each symbol into positions, from buying the first share to selling the last.

    Args:
        trades: journal rows of one account, oldest first. Pass the whole journal: a position
            may have been opened before the period of interest.

    Returns:
        (closed, still_open): closed is [{symbol, opened, closed, held_seconds, shares, pnl}], in the
        order they closed. `opened` and `held_seconds` are None for shares whose buy isn't in the
        journal. still_open is {symbol: time of the first buy}.
    """
    positions, closed = {}, []
    for trade in trades:
        symbol, shares = trade['symbol'], trade['shares']
        if trade['side'] == 'BUY':
            position = positions.setdefault(symbol, {'opened': trade['ts'], 'held': 0.0, 'sold': 0.0, 'pnl': 0.0})
            position['held'] += shares
            continue
        position = positions.setdefault(symbol, {'opened': None, 'held': shares, 'sold': 0.0, 'pnl': 0.0})
        position['held'] -= shares
        position['sold'] += shares
        position['pnl'] += trade.get('pnl') or 0
        if position['held'] > SHARE_TOLERANCE:
            continue
        del positions[symbol]
        opened, held_seconds = position['opened'], None
        if opened:
            held = dt.datetime.fromisoformat(trade['ts']) - dt.datetime.fromisoformat(opened)
            held_seconds = held.total_seconds()
        closed.append(
            {
                'symbol': symbol,
                'opened': opened,
                'closed': trade['ts'],
                'held_seconds': held_seconds,
                'shares': position['sold'],
                'pnl': round(position['pnl'], 2),
            }
        )
    return closed, {symbol: position['opened'] for symbol, position in positions.items()}


def trades_by_day(trades):
    """
    One stock's journal rows as chart marks: [{day, side, shares, price, trades}] per Eastern-time day
    and side, oldest first, with the average price of the shares.
    """
    marks = {}
    for trade in trades:
        day = dt.datetime.fromisoformat(trade['ts']).astimezone(ET).date().isoformat()
        mark = marks.setdefault((day, trade['side']), {'shares': 0.0, 'paid': 0.0, 'trades': 0})
        mark['shares'] += trade['shares']
        mark['paid'] += trade['shares'] * trade['price']
        mark['trades'] += 1
    return [
        {'day': day, 'side': side, 'shares': m['shares'], 'price': m['paid'] / m['shares'], 'trades': m['trades']}
        for (day, side), m in sorted(marks.items())
        if m['shares'] > 0
    ]


def compare_with_benchmark(equity_rows, closes, starting_value=None, since=None):
    """
    The portfolio next to the same money put into one fund and left there.

    Both start at 1.0, at the end of the last day before the first one compared: the fund at its
    close, the portfolio at its last value that day or, on its very first day, its starting value.
    After that there is one point per day on which both have a value.

    Args:
        equity_rows: every equity snapshot, oldest first
        closes: [(date, close)] of the fund on finished trading days, oldest first
        starting_value: the portfolio's value at the start (None = the first snapshot)
        since: compare from the day of the first snapshot at or after this moment (None = all)

    Returns:
        {points: [{day, bot, benchmark}], bot_return, benchmark_return, bot_drawdown, benchmark_drawdown},
        or None when there is no finished day to compare yet
    """
    last_by_day, first_day = {}, None
    for row in equity_rows:
        moment = dt.datetime.fromisoformat(row['ts'])
        day = moment.astimezone(ET).date()
        last_by_day[day] = row['equity']
        if first_day is None and (since is None or moment >= since):
            first_day = day
    if first_day is None:
        return None
    before = [close for day, close in closes if day < first_day]
    earlier = [value for day, value in last_by_day.items() if day < first_day]
    start = earlier[-1] if earlier else starting_value or equity_rows[0]['equity']
    if not before or not start:
        return None
    points = [
        {'day': day.isoformat(), 'bot': last_by_day[day] / start, 'benchmark': close / before[-1]}
        for day, close in closes
        if day >= first_day and day in last_by_day
    ]
    if not points:
        return None
    return {
        'points': [{'day': 'Start', 'bot': 1.0, 'benchmark': 1.0}, *points],
        'bot_return': points[-1]['bot'] - 1,
        'benchmark_return': points[-1]['benchmark'] - 1,
        'bot_drawdown': max_drawdown([1.0, *(p['bot'] for p in points)]),
        'benchmark_drawdown': max_drawdown([1.0, *(p['benchmark'] for p in points)]),
    }


def summarize(trades, equity_rows, starting_cash=None):
    sells = [t for t in trades if t['side'] == 'SELL' and t.get('pnl') is not None]
    wins = [t['pnl'] for t in sells if t['pnl'] > 0]
    losses = [t['pnl'] for t in sells if t['pnl'] <= 0]
    values = [r['equity'] for r in equity_rows]
    start = starting_cash or (values[0] if values else None)
    end = values[-1] if values else None

    sell_ids = {id(t) for t in sells}
    by_symbol = defaultdict(lambda: {'trades': 0, 'round_trips': 0, 'realized_pnl': 0.0, 'wins': 0})
    for t in trades:
        s = by_symbol[t['symbol']]
        s['trades'] += 1
        if id(t) in sell_ids:
            s['round_trips'] += 1
            s['realized_pnl'] = round(s['realized_pnl'] + t['pnl'], 2)
            s['wins'] += t['pnl'] > 0

    return {
        'starting_value': start,
        'current_value': end,
        'total_return': (end / start - 1) if start and end else None,
        'realized_pnl': round(sum(t['pnl'] for t in sells), 2),
        'trades': len(trades),
        'round_trips': len(sells),
        'win_rate': len(wins) / len(sells) if sells else None,
        'avg_win': round(sum(wins) / len(wins), 2) if wins else None,
        'avg_loss': round(sum(losses) / len(losses), 2) if losses else None,
        'max_drawdown': max_drawdown(values),
        'daily_pnl': daily_pnl(equity_rows),
        'by_symbol': dict(sorted(by_symbol.items())),
    }
