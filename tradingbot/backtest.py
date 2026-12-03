"""
Backtester: replays historical prices through the same strategy, engine and
risk rules the bot trades with, and reports how it would have done.

Usage:
    # From a CSV with columns: timestamp,symbol,price  (or timestamp,symbol,close)
    python -m tradingbot.backtest --csv prices.csv --cash 10000

    # Try different settings
    python -m tradingbot.backtest --csv prices.csv --set trading_buffer=0.005 --set stop_loss_pct=0.03

    # From Robinhood history (needs a saved Robinhood login on this computer)
    python -m tradingbot.backtest --symbols QQQ SPY --interval 5minute --span week

    # Other strategies: sma (default), rsi, bollinger, sma_cross, macd
    python -m tradingbot.backtest --symbols QQQ --swing --set strategy=rsi --set rsi_buy_below=25

    # Daily swing mode: daily closes, swing_sma_days / swing_buffer (5 years by default)
    python -m tradingbot.backtest --symbols QQQ SPY --swing
    python -m tradingbot.backtest --symbols QQQ SPY --swing --set swing_sma_days=50 --set swing_buffer=0.05

Robinhood's historicals give one price per bar, so a 5-minute bar stands in
for the bot's 30-second checks. Treat results as a rough guide, not a promise.
"""

import argparse
import csv
import datetime as dt
import json
from collections import defaultdict

from .engine import decide
from .market_clock import ET
from .performance import max_drawdown
from .risk import DailyLossGuard
from .strategy import STRATEGIES, make_strategy

DEFAULTS = {
    'trading_buffer': 0.02,
    'sma_window': 12,
    'max_cash_per_stock': 0.25,
    'min_shares_to_buy': 1,
    'limit_offset_pct': 0.001,
    'stop_loss_pct': 0.0,
    'take_profit_pct': 0.0,
    'max_daily_loss_pct': 0.0,
    'strategy': 'sma',
    'rsi_period': 14,
    'rsi_buy_below': 30.0,
    'rsi_sell_above': 70.0,
    'bb_period': 20,
    'bb_std': 2.0,
    'cross_fast': 10,
    'cross_slow': 30,
    'macd_fast': 12,
    'macd_slow': 26,
    'macd_signal': 9,
}

# Swing mode settings: map onto sma_window / trading_buffer for the replay
SWING_DEFAULTS = {
    'swing_sma_days': 20,
    'swing_buffer': 0.03,
}


def swing_to_strategy(settings):
    """Settings with the swing SMA/buffer in place of the intraday ones."""
    out = {k: v for k, v in settings.items() if k not in SWING_DEFAULTS}
    out['sma_window'] = int(settings.get('swing_sma_days', SWING_DEFAULTS['swing_sma_days']))
    out['trading_buffer'] = float(settings.get('swing_buffer', SWING_DEFAULTS['swing_buffer']))
    return out


def run_backtest(bars, settings=None, starting_cash=10_000.0):
    """
    Args:
        bars: iterable of (timestamp, symbol, price), any order
        settings: strategy/risk settings (see DEFAULTS)
        starting_cash: simulated cash at the start

    Returns:
        dict of metrics, the trade list and the equity curve
    """
    cfg = {**DEFAULTS, **(settings or {})}
    bars = sorted(bars, key=lambda b: b[0])
    symbols = sorted({b[1] for b in bars})
    if not bars:
        raise ValueError('No price data to backtest')

    if cfg['strategy'] not in STRATEGIES:
        raise ValueError(f"unknown strategy '{cfg['strategy']}'. Choose from: {', '.join(STRATEGIES)}")
    strategy = make_strategy(cfg, symbols)
    loss_guard = DailyLossGuard(cfg['max_daily_loss_pct'])

    cash = float(starting_cash)
    shares = defaultdict(float)
    avg_cost = defaultdict(float)
    last_price = {}
    first_price = {}
    trades = []
    equity_curve = []
    halted_day = None
    open_buys = {}
    stopped_out = {}  # symbol -> day of its last stop-loss

    def equity():
        return cash + sum(shares[s] * last_price.get(s, 0) for s in symbols)

    for ts, symbol, price in bars:
        price = float(price)
        last_price[symbol] = price
        first_price.setdefault(symbol, price)
        signal = strategy.get_trade_signal(symbol, price)
        day = ts.astimezone(ET).date() if ts.tzinfo else ts.date()

        tripped, _ = loss_guard.check(equity(), day)
        if tripped:
            halted_day = day
        if halted_day == day:
            equity_curve.append((ts, equity()))
            continue

        d = decide(signal, price, shares[symbol], avg_cost[symbol], cash, cfg, allow_buy=stopped_out.get(symbol) != day)
        if d.action == 'BUY' and d.shares * d.limit <= cash:
            cash -= d.shares * d.limit
            avg_cost[symbol] = d.limit
            shares[symbol] = d.shares
            open_buys[symbol] = d.limit
            trades.append(
                {
                    'time': ts.isoformat(),
                    'symbol': symbol,
                    'side': 'BUY',
                    'shares': d.shares,
                    'price': d.limit,
                    'reason': d.reason,
                }
            )
        elif d.action == 'SELL':
            cash += d.shares * d.limit
            entry = open_buys.pop(symbol, avg_cost[symbol])
            trades.append(
                {
                    'time': ts.isoformat(),
                    'symbol': symbol,
                    'side': 'SELL',
                    'shares': d.shares,
                    'price': d.limit,
                    'reason': d.reason,
                    'pnl': round((d.limit - entry) * d.shares, 2),
                }
            )
            shares[symbol] = 0
            avg_cost[symbol] = 0
            if d.reason.startswith('Stop-loss'):
                stopped_out[symbol] = day
        equity_curve.append((ts, equity()))

    final = equity()
    max_dd = max_drawdown([starting_cash] + [value for _, value in equity_curve])

    closed = [t for t in trades if t['side'] == 'SELL']
    wins = [t for t in closed if t['pnl'] > 0]
    buy_hold = sum(last_price[s] / first_price[s] - 1 for s in symbols) / len(symbols)

    return {
        'symbols': symbols,
        'start': bars[0][0].isoformat(),
        'end': bars[-1][0].isoformat(),
        'starting_cash': starting_cash,
        'final_equity': round(final, 2),
        'total_return': final / starting_cash - 1,
        'buy_and_hold_return': buy_hold,
        'max_drawdown': max_dd,
        'trades': len(trades),
        'round_trips': len(closed),
        'win_rate': len(wins) / len(closed) if closed else None,
        'open_positions': {s: q for s, q in shares.items() if q},
        'trade_list': trades,
        'equity_curve': [(t.isoformat(), round(v, 2)) for t, v in equity_curve],
    }


def load_csv(path):
    bars = []
    with open(path, newline='') as f:
        for row in csv.DictReader(f):
            ts = dt.datetime.fromisoformat(row['timestamp'])
            price = row.get('price') or row.get('close')
            bars.append((ts, row['symbol'].upper(), float(price)))
    return bars


def load_robinhood(symbols, interval='5minute', span='week'):
    """Fetch historical bars from Robinhood (requires an existing login session)."""
    import robin_stocks.robinhood as rh

    rh.authentication.login(store_session=True)
    bars = []
    for symbol in symbols:
        for bar in rh.stocks.get_stock_historicals(symbol, interval=interval, span=span) or []:
            if bar and bar.get('close_price'):
                ts = dt.datetime.fromisoformat(bar['begins_at'].replace('Z', '+00:00'))
                bars.append((ts, symbol.upper(), float(bar['close_price'])))
    return bars


def format_report(result):
    def pct(x):
        return 'n/a' if x is None else f'{x:+.2%}'

    def pct_plain(x):
        return 'n/a' if x is None else f'{x:.0%}'

    lines = [
        f'Backtest {", ".join(result["symbols"])}  ({result["start"][:10]} → {result["end"][:10]})',
        f'  Final equity:     ${result["final_equity"]:,.2f}  (from ${result["starting_cash"]:,.2f})',
        f'  Strategy return:  {pct(result["total_return"])}',
        f'  Buy & hold:       {pct(result["buy_and_hold_return"])}',
        f'  Max drawdown:     {result["max_drawdown"]:.2%}',
        f'  Trades:           {result["trades"]}  ({result["round_trips"]} round trips)',
        f'  Win rate:         {pct_plain(result["win_rate"])}',
    ]
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Backtest the trading bot's strategy")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument('--csv', help='CSV with timestamp,symbol,price columns')
    src.add_argument('--symbols', nargs='+', help='Fetch history from Robinhood for these symbols')
    parser.add_argument(
        '--swing',
        action='store_true',
        help='Daily swing mode: daily bars and the swing_sma_days / swing_buffer settings',
    )
    parser.add_argument('--interval', default=None, help='Robinhood bar size (5minute, 10minute, hour, day)')
    parser.add_argument('--span', default=None, help='Robinhood span (day, week, month, 3month, year, 5year)')
    parser.add_argument('--cash', type=float, default=10_000)
    parser.add_argument('--settings', help='bot_settings.json to take strategy settings from')
    parser.add_argument(
        '--set',
        action='append',
        default=[],
        metavar='KEY=VALUE',
        help='Override a setting, e.g. --set trading_buffer=0.005 (repeatable)',
    )
    parser.add_argument('--json', action='store_true', help='Print full results as JSON')
    args = parser.parse_args(argv)

    known = {**DEFAULTS, **(SWING_DEFAULTS if args.swing else {})}
    settings = {}
    if args.settings:
        with open(args.settings) as f:
            settings = {k: v for k, v in json.load(f).items() if k in known}
    for item in args.set:
        key, _, value = item.partition('=')
        if key not in known:
            parser.error(f"unknown setting '{key}'. Choose from: {', '.join(known)}")
        settings[key] = type(known[key])(float(value)) if isinstance(known[key], (int, float)) else value
    if settings.get('strategy', 'sma') not in STRATEGIES:
        parser.error(f'unknown strategy. Choose from: {", ".join(STRATEGIES)}')
    if args.swing:
        settings = swing_to_strategy(settings)
        if args.interval not in (None, 'day'):
            parser.error('--swing uses daily bars; leave out --interval')
    interval = 'day' if args.swing else (args.interval or '5minute')
    span = args.span or ('5year' if args.swing else 'week')

    bars = load_csv(args.csv) if args.csv else load_robinhood(args.symbols, interval, span)
    result = run_backtest(bars, settings, args.cash)
    print(json.dumps(result, indent=2) if args.json else format_report(result))


if __name__ == '__main__':
    main()
