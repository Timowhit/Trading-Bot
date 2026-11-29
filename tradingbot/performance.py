"""
Performance statistics from the trade journal and equity snapshots.
Pure functions, shared by the performance page and the backtester.
"""

import datetime as dt
from collections import OrderedDict, defaultdict

from .market_clock import ET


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
