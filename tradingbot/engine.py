"""
Turns a strategy signal plus account state into an order decision.

The live bot loop and the backtester both call `decide()`, so a backtest
exercises exactly the rules the bot trades with.
"""

from dataclasses import dataclass

from .risk import exit_reason, limit_price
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
        allow_buy: False blocks new buys (e.g. same day as a stop-loss on this symbol)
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
            return Decision(None, reason='Re-entry blocked until next trading day after a stop-loss')
        budget = cash * settings.get('max_cash_per_stock', 0.15)
        limited = room is not None and room.dollars < budget
        shares = int((room.dollars if limited else budget) / price)
        if shares < settings.get('min_shares_to_buy', 1):
            if limited:
                return Decision(None, reason=f'{room.reason}: ${room.dollars:,.2f} left, too little to buy')
            return Decision(None, reason=f'Budget ${budget:,.2f} buys fewer than the minimum shares')
        return Decision('BUY', shares, limit_price(price, 'BUY', offset), f'{_strategy_label(settings)}: buy signal')

    return Decision(None, reason='No signal')
