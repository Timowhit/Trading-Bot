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

    # Other strategies: sma (default), rsi, bollinger, sma_cross, macd, trend_hold,
    # and for holding longer (daily bars, so with --swing): mid_term, long_term, buy_hold
    python -m tradingbot.backtest --symbols QQQ --swing --set strategy=rsi --set rsi_buy_below=25

    # Daily swing mode: daily closes, swing_sma_days / swing_buffer (5 years by default)
    python -m tradingbot.backtest --symbols QQQ SPY --swing
    python -m tradingbot.backtest --symbols QQQ SPY --swing --set swing_sma_days=50 --set swing_buffer=0.05

It starts from the bot's own default limits and obeys the same guards: a daily loss
limit ends trading for good (the bot waits for Resume, which a replay can't press), and
the day-trade guard holds back a sale. On top of the bot's limit price, every order pays
half of `spread_pct`, the assumed gap between buying and selling prices.

Robinhood's historicals give one price per bar, so a 5-minute bar stands in
for the bot's 30-second checks. Treat results as a rough guide, not a promise.
"""

import argparse
import csv
import datetime as dt
import itertools
import json
import math
from collections import defaultdict

from .engine import decide, wants_more
from .market_clock import ET
from .performance import max_drawdown
from .risk import SIMILAR_WINDOW_DAYS, DailyLossGuard, PDTGuard, buy_room
from .settings import default_settings, make_market_clock
from .strategy import DAILY_STRATEGIES, STRATEGIES, make_strategy

# Settings a replay uses. Values come from default_settings(), so a backtest starts from the bot's limits.
BOT_KEYS = (
    'trading_buffer',
    'sma_window',
    'max_cash_per_stock',
    'min_shares_to_buy',
    'fractional_shares',
    'limit_offset_pct',
    'stop_loss_pct',
    'take_profit_pct',
    'max_invested_pct',
    'max_similar_pct',
    'max_daily_loss_pct',
    'pdt_guard',
    'extra_market_holidays',  # the day-trade guard counts trading days
    'strategy',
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
)
# Assumed gap between buying and selling prices (0.0005 = 0.05%). An estimate for large, busy
# stocks and funds, not a measurement: raise it for thinly traded ones.
DEFAULT_SPREAD_PCT = 0.0005
DEFAULTS = {**{key: default_settings()[key] for key in BOT_KEYS}, 'spread_pct': DEFAULT_SPREAD_PCT}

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


def _usable(price):
    """The bot treats a missing, impossible or non-finite quote as no quote."""
    return math.isfinite(price) and price > 0


def run_backtest(bars, settings=None, starting_cash=10_000.0, trade_days=None, positions=None):
    """
    Replay prices as the bot's loop would see them: bars with the same timestamp are one check.

    Args:
        bars: iterable of (timestamp, symbol, price), any order; unusable prices are skipped
        settings: strategy/risk settings (see DEFAULTS)
        starting_cash: simulated cash at the start
        trade_days: the only dates to trade on, or None for all. Prices of other days are still
            learned from, as the bot learns from closes of days it did not run
        positions: {symbol: {'shares', 'avg_cost', 'full'}} already held at the start, as PaperPortfolio
            keeps them. The result's `total_return` is measured on cash alone, so ignore it then

    Returns:
        dict of metrics, the trade list and the equity curve (one point per check). `halted` is
        None, or when and why the daily loss limit ended trading; positions are kept from then on.

    Raises:
        ValueError: no usable prices, an unknown strategy or an impossible spread
    """
    cfg = {**DEFAULTS, **(settings or {})}
    half_spread = float(cfg['spread_pct']) / 2
    if not 0 <= half_spread < 0.5:
        raise ValueError('spread_pct must be at least 0 and below 1 (0.0005 = 0.05%)')
    given = [(ts, symbol, float(price)) for ts, symbol, price in bars]
    bars = sorted((b for b in given if _usable(b[2])), key=lambda b: b[0])
    symbols = sorted({b[1] for b in bars})
    if not bars:
        raise ValueError('No price data to backtest')

    if cfg['strategy'] not in STRATEGIES:
        raise ValueError(f"unknown strategy '{cfg['strategy']}'. Choose from: {', '.join(STRATEGIES)}")
    strategy = make_strategy(cfg, symbols)
    loss_guard = DailyLossGuard(cfg['max_daily_loss_pct'])
    pdt_guard = PDTGuard(make_market_clock(cfg), enabled=cfg['pdt_guard'])

    cash = float(starting_cash)
    shares = defaultdict(float)
    avg_cost = defaultdict(float)
    full = defaultdict(float)  # shares held right after the last buy
    for symbol, held in (positions or {}).items():
        shares[symbol], avg_cost[symbol] = held['shares'], held['avg_cost']
        full[symbol] = max(held['shares'], held.get('full', 0))
    last_price = {}
    first_price = {}
    trades = []
    equity_curve = []
    halted = None
    day_trades_blocked = set()  # (symbol, day), as the bot asks again at every check
    closes = defaultdict(list)  # symbol -> [(day, last price)] of earlier days
    stopped_out = {}  # symbol -> day of its last stop-loss

    def equity():
        return cash + sum(shares[s] * last_price.get(s, 0) for s in symbols)

    for ts, check in itertools.groupby(bars, key=lambda b: b[0]):
        prices = {symbol: price for _, symbol, price in check}
        last_price.update(prices)
        day = ts.astimezone(ET).date() if ts.tzinfo else ts.date()
        trading = trade_days is None or day in trade_days
        for symbol, price in prices.items():
            if trading:
                first_price.setdefault(symbol, price)
        equity_now = equity()
        for symbol, price in prices.items():
            if closes[symbol] and closes[symbol][-1][0] == day:
                closes[symbol].pop()
            closes[symbol] = [*closes[symbol][-SIMILAR_WINDOW_DAYS - 1 :], (day, price)]

        if not trading:
            for symbol, price in prices.items():
                strategy.get_trade_signal(symbol, price)  # only to remember the price
            continue
        if not halted:
            tripped, message = loss_guard.check(equity_now, day)
            if tripped:
                halted = {'at': ts.isoformat(), 'reason': message}
        if halted:
            equity_curve.append((ts, equity_now))
            continue

        for symbol, price in prices.items():
            signal = strategy.get_trade_signal(symbol, price)
            room = None
            if signal == 'BUY' and (not shares[symbol] or wants_more(shares[symbol], full[symbol], cfg)):
                invested = {s: shares[s] * last_price[s] for s in symbols if shares[s]}
                known = {s: [c for c in closes[s] if c[0] < day] for s in (symbol, *invested)} if invested else {}
                room = buy_room(symbol, equity_now, invested, known, cfg)
            d = decide(
                signal,
                price,
                shares[symbol],
                avg_cost[symbol],
                cash,
                cfg,
                allow_buy=stopped_out.get(symbol) != day,
                room=room,
                full_shares=full[symbol],
            )
            if d.action == 'BUY':
                fill = d.limit * (1 + half_spread)
                if d.shares * fill > cash:
                    continue
                cash -= d.shares * fill
                total = shares[symbol] + d.shares
                avg_cost[symbol] = (shares[symbol] * avg_cost[symbol] + d.shares * fill) / total
                shares[symbol] = full[symbol] = total
                pdt_guard.record_buy(symbol, day)
            elif d.action == 'SELL':
                allowed, _ = pdt_guard.sell_allowed(symbol, equity_now, day)
                if not allowed:
                    day_trades_blocked.add((symbol, day))
                    continue
                fill = d.limit * (1 - half_spread)
                cash += d.shares * fill
                pnl = round((fill - avg_cost[symbol]) * d.shares, 2)
                shares[symbol] -= d.shares
                if not shares[symbol]:
                    avg_cost[symbol] = full[symbol] = 0
                pdt_guard.record_sell(symbol, day)
                if d.reason.startswith('Stop-loss'):
                    stopped_out[symbol] = day
            else:
                continue
            trade = {
                'time': ts.isoformat(),
                'symbol': symbol,
                'side': d.action,
                'shares': d.shares,
                'price': fill,
                'reason': d.reason,
            }
            if d.action == 'SELL':
                trade['pnl'] = pnl
            trades.append(trade)
        equity_curve.append((ts, equity()))

    final = equity()
    max_dd = max_drawdown([starting_cash] + [value for _, value in equity_curve])

    closed = [t for t in trades if t['side'] == 'SELL']
    wins = [t for t in closed if t['pnl'] > 0]
    buy_hold = sum(last_price[s] / first_price.get(s, last_price[s]) - 1 for s in symbols) / len(symbols)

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
        'halted': halted,
        'day_trades_blocked': len(day_trades_blocked),
        'skipped_prices': len(given) - len(bars),
        'settings': {key: cfg[key] for key in DEFAULTS},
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

    used = result['settings']
    lines = [
        f'Backtest {", ".join(result["symbols"])}  ({result["start"][:10]} → {result["end"][:10]})',
        f'  Final equity:     ${result["final_equity"]:,.2f}  (from ${result["starting_cash"]:,.2f})',
        f'  Strategy return:  {pct(result["total_return"])}',
        f'  Buy & hold:       {pct(result["buy_and_hold_return"])}',
        f'  Max drawdown:     {result["max_drawdown"]:.2%}',
        f'  Trades:           {result["trades"]}  ({result["round_trips"]} round trips)',
        f'  Win rate:         {pct_plain(result["win_rate"])}',
        f'  Limits:           stop-loss {used["stop_loss_pct"]:.1%}, daily loss {used["max_daily_loss_pct"]:.1%}, '
        f'invested {used["max_invested_pct"]:.0%}, moving together {used["max_similar_pct"]:.0%}, '
        f'day-trade guard {"on" if used["pdt_guard"] else "off"} (0% = off)',
        f'  Costs per order:  limit {used["limit_offset_pct"]:.3%} past the price, plus half of an assumed '
        f'{used["spread_pct"]:.3%} spread',
    ]
    if result['day_trades_blocked']:
        lines.append(f'  Day trades blocked: {result["day_trades_blocked"]} (held until a later day)')
    if result['skipped_prices']:
        lines.append(f'  Unusable prices skipped: {result["skipped_prices"]}')
    if result['halted']:
        lines.append(f'  Halted {result["halted"]["at"][:16]}: {result["halted"]["reason"]}')
        lines.append('    No trades after that: the bot stays stopped until you press Resume.')
    return '\n'.join(lines)


def _parse_setting(default, text):
    """`text` from --set as the type of `default`. Raises ValueError when it isn't one."""
    if isinstance(default, bool):
        if text.lower() not in ('true', 'false'):
            raise ValueError(f"'{text}' is not true or false")
        return text.lower() == 'true'
    if isinstance(default, list):
        return [item for item in text.split(',') if item]
    if isinstance(default, (int, float)):
        number = float(text)
        return int(number) if isinstance(default, int) and number.is_integer() else number
    return text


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
        try:
            settings[key] = _parse_setting(known[key], value)
        except ValueError as e:
            parser.error(f'{key}: {e}')
    if settings.get('strategy', 'sma') not in STRATEGIES:
        parser.error(f'unknown strategy. Choose from: {", ".join(STRATEGIES)}')
    if settings.get('strategy') in DAILY_STRATEGIES and not args.swing:
        parser.error(f'{settings["strategy"]} needs daily bars: add --swing')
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
