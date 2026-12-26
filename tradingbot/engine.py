"""
Turns a strategy signal plus account state into an order decision.

The live bot loop and the backtester both call `decide()`, so a backtest
exercises exactly the rules the bot trades with.
"""

from dataclasses import dataclass

from .risk import exit_levels, exit_reason, limit_price
from .strategy import STRATEGIES


@dataclass
class Decision:
    action: str | None  # 'BUY', 'SELL' or None
    shares: float = 0
    limit: float = 0.0
    reason: str = ''


def _strategy_label(settings):
    name = settings.get('strategy', 'sma')
    return STRATEGIES.get(name, name)


def decide(signal, price, held_shares, avg_cost, cash, settings, allow_buy=True, room=None):
    """
    Args:
        signal: 'BUY' / 'SELL' / 'HOLD' / 'WAIT' from the strategy
        price: latest price
        held_shares: shares currently held
        avg_cost: average buy price of the held shares (0 if none)
        cash: buying power available
        settings: dict with max_cash_per_stock, min_shares_to_buy,
                  limit_offset_pct, stop_loss_pct, take_profit_pct
        allow_buy: False blocks new buys (same day as a stop-loss or a sale by hand of this symbol)
        room: risk.Room, the most a new position may cost; needed for every order that may be a buy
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
        if signal == 'SELL':
            return Decision(
                'SELL', held_shares, limit_price(price, 'SELL', offset), f'{_strategy_label(settings)}: sell signal'
            )
        return Decision(None, reason='Holding')

    if signal == 'BUY':
        if not allow_buy:
            return Decision(None, reason='Re-entry blocked until next trading day: sold by a stop-loss or sold by hand')
        budget = cash * settings.get('max_cash_per_stock', 0.15)
        limited = room is not None and room.dollars < budget
        shares = int((room.dollars if limited else budget) / price)
        if shares < settings.get('min_shares_to_buy', 1):
            if limited:
                return Decision(None, reason=f'{room.reason}: ${room.dollars:,.2f} left, too little to buy')
            return Decision(None, reason=f'Budget ${budget:,.2f} buys fewer than the minimum shares')
        return Decision('BUY', shares, limit_price(price, 'BUY', offset), f'{_strategy_label(settings)}: buy signal')

    return Decision(None, reason='No signal')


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
