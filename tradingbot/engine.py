"""
Turns a strategy signal plus account state into an order decision.

The live bot loop and the backtester both call `decide()`, so a backtest
exercises exactly the rules the bot trades with.
"""

import math
from dataclasses import dataclass

from .risk import exit_levels, exit_reason, limit_price
from .strategy import STRATEGIES

CORE_STYLE = 'core_trend'  # the only strategy that sells and buys back part of a position

# With `fractional_shares` on. Robinhood counts to 6 decimals and refuses orders below $1
SHARE_DECIMALS = 6
MIN_FRACTIONAL_DOLLARS = 1.0
CASH_KEPT_BACK = 0.002  # 0.2% of the cash, so a buy with all of it can still pay the spread


@dataclass
class Decision:
    action: str | None  # 'BUY', 'SELL' or None
    shares: float = 0
    limit: float = 0.0
    reason: str = ''


def _strategy_label(settings):
    name = settings.get('strategy', 'sma')
    return STRATEGIES.get(name, name)


def decide(signal, price, held_shares, avg_cost, cash, settings, allow_buy=True, room=None, full_shares=0):
    """
    Args:
        signal: 'BUY' / 'SELL' / 'HOLD' / 'WAIT' from the strategy
        price: latest price
        held_shares: shares currently held
        avg_cost: average buy price of the held shares (0 if none)
        cash: buying power available
        settings: dict with max_cash_per_stock, min_shares_to_buy,
                  limit_offset_pct, stop_loss_pct, take_profit_pct, fractional_shares
        allow_buy: False blocks new buys (same day as a stop-loss or a sale by hand of this symbol)
        room: risk.Room, the most a buy may cost; needed for every order that may be a buy
        full_shares: shares held after the last buy, before any partial sale (see core_shares)
    """
    if price <= 0:
        return Decision(None, reason='No price')

    offset = settings.get('limit_offset_pct', 0.001)

    if held_shares > 0:
        forced = exit_reason(price, avg_cost, settings.get('stop_loss_pct', 0.0), settings.get('take_profit_pct', 0.0))
        if forced:
            label = 'Stop-loss' if forced == 'STOP_LOSS' else 'Take-profit'
            change = price / avg_cost - 1
            return Decision(
                'SELL',
                held_shares,
                limit_price(price, 'SELL', offset),
                f'{label}: {change:+.1%} vs avg cost ${avg_cost:,.2f}',
            )
        core = core_shares(full_shares or held_shares, settings)
        if signal == 'SELL' and core:
            extra = round(held_shares - core, SHARE_DECIMALS)
            if extra <= 0:
                return Decision(None, reason=f'Keeping the core of {held_shares:g} shares through the decline')
            return Decision(
                'SELL',
                extra,
                limit_price(price, 'SELL', offset),
                f'{_strategy_label(settings)}: sell signal, {core:g} shares kept',
            )
        if signal == 'BUY' and wants_more(held_shares, full_shares, settings):
            return _buy(
                price, cash, settings, allow_buy, room, offset, most=round_shares(full_shares - held_shares, settings)
            )
        if signal == 'SELL':
            return Decision(
                'SELL', held_shares, limit_price(price, 'SELL', offset), f'{_strategy_label(settings)}: sell signal'
            )
        return Decision(None, reason='Holding')

    if signal == 'BUY':
        return _buy(price, cash, settings, allow_buy, room, offset)
    return Decision(None, reason='No signal')


def round_shares(shares, settings):
    """`shares` rounded down to what one order may hold: a whole number, or 6 decimals with fractional shares on."""
    if settings.get('fractional_shares') is not True:
        return int(shares)
    step = 10**SHARE_DECIMALS
    return math.floor(round(shares * step, 3)) / step  # round() first: 0.3 * 10**6 may be a hair below 300,000


def core_shares(full_shares, settings):
    """How many of a position's shares are kept when the strategy says sell. 0 for every style but one."""
    if settings.get('strategy') != CORE_STYLE:
        return 0
    return round_shares(full_shares * settings.get('core_pct', 0.0), settings)


def wants_more(held_shares, full_shares, settings):
    """Whether a buy signal should buy back what the core style sold of a position it still holds."""
    return (
        settings.get('strategy') == CORE_STYLE
        and held_shares > 0
        and round_shares(full_shares - held_shares, settings) > 0
    )


def _buy(price, cash, settings, allow_buy, room, offset, most=None):
    """The buy decision for a new position, or for at most `most` shares more of one."""
    if not allow_buy:
        return Decision(None, reason='Re-entry blocked until next trading day: sold by a stop-loss or sold by hand')
    budget = cash * settings.get('max_cash_per_stock', 0.15)
    limited = room is not None and room.dollars < budget
    fractional = settings.get('fractional_shares') is True
    limit = limit_price(price, 'BUY', offset)
    shares = (room.dollars if limited else budget) / price
    if fractional:
        shares = min(shares, cash * (1 - CASH_KEPT_BACK) / limit)
    shares = round_shares(shares, settings)
    if most is not None:
        shares = min(shares, most)
    if fractional and shares * price < MIN_FRACTIONAL_DOLLARS:
        left = f'{room.reason}: ${room.dollars:,.2f} left' if limited else f'Budget ${budget:,.2f}'
        return Decision(None, reason=f'{left}, and an order needs at least ${MIN_FRACTIONAL_DOLLARS:g}')
    if not fractional and shares < settings.get('min_shares_to_buy', 1):
        if limited:
            return Decision(None, reason=f'{room.reason}: ${room.dollars:,.2f} left, too little to buy')
        return Decision(None, reason=f'Budget ${budget:,.2f} buys fewer than the minimum shares')
    return Decision('BUY', shares, limit, f'{_strategy_label(settings)}: buy signal')


def next_levels(price, avg_cost, trigger, settings):
    """
    The prices that would make the bot act on one stock, nearest first.

    Args:
        price: latest price
        avg_cost: average cost of the shares the bot holds (0 or None if it holds none)
        trigger: the strategy's numbers at the last check (buy_below, sell_above, prices_collected,
            needed), or None
        settings: dict with stop_loss_pct and take_profit_pct

    Returns:
        [{rule, side, price, change}]: `change` is how far the price has to move, 0.02 = up 2%.
        It is 0 when the level has been reached. Strategies without a price level add nothing.
    """
    trigger = trigger or {}
    ready = trigger.get('prices_collected', 0) >= trigger.get('needed', 1)
    levels = []
    if avg_cost:
        exits = exit_levels(avg_cost, settings.get('stop_loss_pct', 0.0), settings.get('take_profit_pct', 0.0))
        labels = {'STOP_LOSS': 'Stop-loss', 'TAKE_PROFIT': 'Take-profit'}
        levels = [(labels[rule], 'SELL', level, rule == 'TAKE_PROFIT') for rule, level in exits.items()]
        if ready and trigger.get('sell_above'):
            levels.append((_strategy_label(settings), 'SELL', trigger['sell_above'], True))
    elif ready and trigger.get('buy_below'):
        levels.append((_strategy_label(settings), 'BUY', trigger['buy_below'], False))
    if not price or price <= 0:
        return []
    out = []
    for rule, side, level, above in levels:
        change = level / price - 1
        out.append({'rule': rule, 'side': side, 'price': level, 'change': max(change, 0) if above else min(change, 0)})
    return sorted(out, key=lambda row: abs(row['change']))
