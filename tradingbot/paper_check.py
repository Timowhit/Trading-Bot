"""
Compares the paper trades with a backtest of the same days, stocks and settings.

The bot saves what each daily paper decision was based on (`day_record`). `compare` replays those days
with run_backtest on the official closes, starting from the cash and holdings the bot really had, and
lines up the trades. It is condition 2 for real orders in docs/architecture/automated-trading.md.

Pure: the caller supplies the saved days, the journal and the closes.
"""

import datetime as dt

from .backtest import BOT_KEYS, run_backtest
from .market_clock import ET
from .optimizer import to_bars

# The owner's measure (SHR-009): this many trading days, and at least one buy with its sale
NEEDED_DAYS = 20
NEEDED_FULL_TRADES = 1
# The bot decides 15 minutes before the close a backtest uses, so sizes differ a little. A trade more than
# this much larger or smaller than the other (0.1 = 10%), and by more than one share, is not the same trade.
# With fractional shares one share can be most of a trade, so only the 10% counts
MAX_SIZE_DIFFERENCE = 0.1

REPLAY_KEYS = (*BOT_KEYS, 'timeframe', 'swing_sma_days', 'swing_buffer')

BOTH, SIZE, PAPER_ONLY, BACKTEST_ONLY = 'both', 'size', 'paper_only', 'backtest_only'


def day_record(settings, stocks, book, prices, decisions):
    """
    What to save about one daily decision, JSON-ready.

    Args:
        settings: the settings the bot traded with; only those a replay uses are kept
        stocks: the symbols on the owner's list, in order
        book: {'cash', 'positions'} just before the decision
        prices: {symbol: price} the bot saw
        decisions: {symbol: why it did or didn't trade}
    """
    return {
        'settings': {key: settings[key] for key in REPLAY_KEYS if key in settings},
        'stocks': list(stocks),
        'cash': book['cash'],
        'positions': book['positions'],
        'prices': prices,
        'decisions': decisions,
    }


def _setup(record):
    """Days with an equal setup can be replayed together. A held stock that left the list is part of it."""
    settings = {'fractional_shares': False, **record['settings']}  # days saved before the setting existed
    return settings, record['stocks'], sorted(set(record['positions']) - set(record['stocks']))


def latest_run(days):
    """The newest days, oldest first, that were all traded with the same stocks and settings."""
    run = []
    for day, record in reversed(days):
        if run and _setup(record) != _setup(run[-1][1]):
            break
        run.append((day, record))
    return run[::-1]


def _same_size(a, b, fractional):
    return abs(a - b) <= max(0 if fractional else 1, MAX_SIZE_DIFFERENCE * max(a, b))


def _line_up(paper, replayed, records, fractional):
    """One row per trade, matched on day, stock and side. A daily style trades a stock at most once a day."""
    rows = []
    for key in sorted(paper.keys() | replayed.keys()):
        day, symbol, side = key
        ours, theirs = paper.get(key), replayed.get(key)
        if ours and theirs:
            result = BOTH if _same_size(ours['shares'], theirs['shares'], fractional) else SIZE
        else:
            result = PAPER_ONLY if ours else BACKTEST_ONLY
        record = records.get(day, {})
        rows.append(
            {
                'day': day.isoformat(),
                'symbol': symbol,
                'side': side,
                'result': result,
                'paper': ours and {'shares': ours['shares'], 'price': ours['price']},
                'backtest': theirs and {'shares': theirs['shares'], 'price': theirs['price']},
                'price_seen': record.get('prices', {}).get(symbol),
                'bot_said': (ours or {}).get('reason') or record.get('decisions', {}).get(symbol),
            }
        )
    return rows


def _full_trades(rows):
    """Sales of a stock bought earlier in the run, counting only trades found on both sides."""
    bought, count = set(), 0
    for row in rows:
        if row['result'] != BOTH:
            continue
        if row['side'] == 'BUY':
            bought.add(row['symbol'])
        elif row['symbol'] in bought:
            bought.discard(row['symbol'])
            count += 1
    return count


def _report(status, message, **values):
    empty = {
        'first_day': None,
        'last_day': None,
        'days': 0,
        'missed_days': 0,
        'earlier_days': 0,
        'paper_trades': 0,
        'backtest_trades': 0,
        'matched': 0,
        'full_trades': 0,
        'rows': [],
    }
    needed = {'needed_days': NEEDED_DAYS, 'needed_full_trades': NEEDED_FULL_TRADES}
    return {'status': status, 'message': message, **empty, **needed, **values}


def compare(days, trades, closes, clock):
    """
    Args:
        days: Store.paper_days()
        trades: paper trades from the journal, any order
        closes: {symbol: [(date, close)]} on finished trading days, for every stock of latest_run(days)
        clock: MarketClock, to count trading days the bot missed

    Returns:
        dict with `status` ('not_started', 'unavailable', 'mismatch', 'running' or 'matched'), a
        `message` for the owner, the period, the counts and one row per trade. A trade in only one
        of the two is a mismatch, also when it is the bot that didn't trade.
    """
    run = latest_run(days)
    if not run:
        return _report(
            'not_started',
            'The paper run has not started: the bot has not made a daily decision since this comparison was added. '
            'It counts from the first trading day the bot runs in a style that decides once a day.',
        )
    earlier = len(days) - len(run)
    first = run[0][1]
    off_list = sorted(set(first['positions']) - set(first['stocks']))
    if off_list:
        return _report(
            'unavailable',
            f'The bot still holds {", ".join(off_list)}, which is no longer on your list. '
            'The count starts once that is sold.',
            earlier_days=earlier,
        )
    without = [symbol for symbol in first['stocks'] if not closes.get(symbol)]
    if without:
        return _report(
            'unavailable',
            f'Closing prices of {", ".join(without)} could not be loaded. They need a working Robinhood connection.',
            earlier_days=earlier,
        )
    covered = min(closes[symbol][-1][0] for symbol in first['stocks'])
    run = [(day, record) for day, record in run if day <= covered]
    if not run:
        return _report(
            'running',
            'The first day can be compared after the market has closed and its closing prices are in.',
            earlier_days=earlier,
        )
    records = dict(run)
    start, end = run[0][0], run[-1][0]
    gaps = [symbol for symbol in first['stocks'] if records.keys() - {day for day, _ in closes[symbol]}]
    period = {
        'first_day': start.isoformat(),
        'last_day': end.isoformat(),
        'days': len(run),
        'missed_days': sum(clock.is_trading_day(start + dt.timedelta(n)) for n in range((end - start).days))
        + 1
        - len(run),
        'earlier_days': earlier,
    }
    if gaps:
        return _report('unavailable', f'Some closing prices of {", ".join(gaps)} are missing for these days.', **period)

    history = {symbol: [bar for bar in closes[symbol] if bar[0] <= end] for symbol in first['stocks']}
    # Paper fills pay no spread. The daily loss limit can't trip with one decision a day (see optimizer.replay)
    setup = {**first['settings'], 'timeframe': 'swing', 'max_daily_loss_pct': 0.0, 'spread_pct': 0.0}
    replay = run_backtest(
        to_bars(history, first['stocks']),
        setup,
        first['cash'],
        trade_days=records.keys(),
        positions=first['positions'],
    )
    paper = {}
    for trade in trades:
        day = dt.datetime.fromisoformat(trade['ts']).astimezone(ET).date()
        if start <= day <= end:
            paper[day, trade['symbol'], trade['side']] = trade
    replayed = {
        (dt.date.fromisoformat(trade['time'][:10]), trade['symbol'], trade['side']): trade
        for trade in replay['trade_list']
    }
    rows = _line_up(paper, replayed, records, first['settings'].get('fractional_shares', False))
    matched = sum(row['result'] == BOTH for row in rows)
    counts = {
        'paper_trades': len(paper),
        'backtest_trades': len(replayed),
        'matched': matched,
        'full_trades': _full_trades(rows),
        'rows': rows,
    }
    status, message = _verdict(len(run), len(rows) - matched, counts['full_trades'])
    return _report(status, message, **period, **counts)


def _verdict(days, different, full_trades):
    if different:
        trades = '1 trade differs' if different == 1 else f'{different} trades differ'
        return 'mismatch', f'The paper run does not match the backtest: {trades}.'
    missing = []
    if days < NEEDED_DAYS:
        left = NEEDED_DAYS - days
        missing.append(f'{left} more trading {"day" if left == 1 else "days"}')
    if full_trades < NEEDED_FULL_TRADES:
        missing.append('one buy with its sale')
    if missing:
        return (
            'running',
            f'No difference so far, but it is too early to call it a match. Still needed: {" and ".join(missing)}.',
        )
    return 'matched', 'The paper run matches the backtest.'
