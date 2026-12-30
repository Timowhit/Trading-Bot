"""
Risk rules shared by the live bot loop and the backtester.

- limit_price:      percentage-based limit offset instead of a fixed $0.10
- exit_reason:      stop-loss / take-profit relative to average cost
- PDTGuard:         blocks the trade that would get a <$25k account flagged
                    as a Pattern Day Trader (4+ day trades in 5 trading days)
- DailyLossGuard:   trips when equity falls a set % below the day's start
- fall_from_best:   how far the portfolio is below its highest value
- buy_room:         how much more may be invested, in total and in stocks that move together
"""

import math
from dataclasses import dataclass

PDT_EQUITY_THRESHOLD = 25_000
PDT_MAX_DAY_TRADES = 3  # a 4th within 5 trading days triggers the PDT flag
PDT_WINDOW_DAYS = 5

SIMILAR_CORRELATION = 0.8  # daily returns at least this alike count as moving together
SIMILAR_WINDOW_DAYS = 126  # about six months of trading days
MIN_SIMILAR_DAYS = 60  # with fewer days in common, two stocks are assumed to move together


def limit_price(price, side, offset_pct):
    """
    Limit price a small percentage through the market so the order fills.

    BUY pays up to price * (1 + offset), SELL accepts down to price * (1 - offset).
    The offset is at least one cent. Sub-dollar stocks use 4 decimals.
    """
    if price <= 0:
        raise ValueError('price must be positive')
    offset = max(price * offset_pct, 0.01)
    raw = price + offset if side == 'BUY' else price - offset
    return round(max(raw, 0.0001), 4 if price < 1 else 2)


def exit_reason(price, avg_cost, stop_loss_pct=0.0, take_profit_pct=0.0):
    """'STOP_LOSS', 'TAKE_PROFIT' or None. A pct of 0 turns that rule off."""
    if not avg_cost or avg_cost <= 0:
        return None
    change = price / avg_cost - 1
    if stop_loss_pct and change <= -stop_loss_pct:
        return 'STOP_LOSS'
    if take_profit_pct and change >= take_profit_pct:
        return 'TAKE_PROFIT'
    return None


def exit_levels(avg_cost, stop_loss_pct=0.0, take_profit_pct=0.0):
    """The prices at which exit_reason() starts to sell: {'STOP_LOSS': price, 'TAKE_PROFIT': price}, only rules in use."""
    levels = {}
    if avg_cost and avg_cost > 0:
        if stop_loss_pct:
            levels['STOP_LOSS'] = avg_cost * (1 - stop_loss_pct)
        if take_profit_pct:
            levels['TAKE_PROFIT'] = avg_cost * (1 + take_profit_pct)
    return levels


@dataclass
class Room:
    """The most dollars a new position may cost, and the rule that sets it."""

    dollars: float
    reason: str


def correlation(closes_a, closes_b):
    """
    How alike two stocks' daily returns were over the last SIMILAR_WINDOW_DAYS (1 = the same).

    Args:
        closes_a, closes_b: [(date, close)], oldest first

    Returns:
        -1 to 1, or None when there is too little shared history, or a price never moved
    """
    a, b = (dict(closes[-(SIMILAR_WINDOW_DAYS + 1) :]) for closes in (closes_a, closes_b))
    days = sorted(a.keys() & b.keys())
    if len(days) <= MIN_SIMILAR_DAYS:
        return None
    steps = list(zip(days, days[1:]))
    returns_a = [a[day] / a[before] - 1 for before, day in steps]
    returns_b = [b[day] / b[before] - 1 for before, day in steps]
    mean_a, mean_b = sum(returns_a) / len(steps), sum(returns_b) / len(steps)
    spread_a = math.sqrt(sum((x - mean_a) ** 2 for x in returns_a))
    spread_b = math.sqrt(sum((y - mean_b) ** 2 for y in returns_b))
    if not spread_a or not spread_b:
        return None
    return sum((x - mean_a) * (y - mean_b) for x, y in zip(returns_a, returns_b)) / (spread_a * spread_b)


def moving_together(symbol, held, closes):
    """
    The held symbols in the same group as `symbol`: alike directly, or through another held one.
    Stocks that can't be compared count as alike, so missing history never allows a larger bet.
    """
    group, rest, queue = [], [s for s in held if s != symbol], [symbol]
    while queue:
        current = queue.pop()
        for other in list(rest):
            alike = correlation(closes.get(current, []), closes.get(other, []))
            if alike is None or alike >= SIMILAR_CORRELATION:
                rest.remove(other)
                group.append(other)
                queue.append(other)
    return group


def buy_room(symbol, equity, invested, closes, settings):
    """
    How much a new position in `symbol` may cost. The limits hold back buys; they never sell.

    Args:
        equity: value of the portfolio the bot trades, cash included
        invested: {symbol: dollars held, or on order}
        closes: {symbol: [(date, close)]} up to yesterday, for `symbol` and everything invested in
        settings: dict with max_invested_pct and max_similar_pct (0.8 = 80% of equity)
    """
    total, similar = settings['max_invested_pct'], settings['max_similar_pct']
    in_total = equity * total - sum(invested.values())
    group = moving_together(symbol, invested, closes)
    in_group = equity * similar - invested.get(symbol, 0) - sum(invested[s] for s in group)
    if in_total <= in_group:
        return Room(round(max(in_total, 0), 6), f'At most {total:.0%} of the money may be invested')
    alike = f' with {", ".join(sorted(group))}' if group else ''
    return Room(round(max(in_group, 0), 6), f'At most {similar:.0%} may be in stocks that move together{alike}')


def fall_from_best(profit, best_profit, starting_cash):
    """
    How far a portfolio is below its highest value, 0.2 = 20%. It takes profits in dollars instead of
    values, so changing how much money the bot may use counts as neither a gain nor a loss.
    """
    highest = starting_cash + best_profit
    return max(best_profit - profit, 0) / highest if highest > 0 else 0.0


class PDTGuard:
    """
    Tracks day trades (buy and sell of the same symbol on the same day).

    State is a plain dict so it can be saved in the Store:
        {'buys': {symbol: 'YYYY-MM-DD'}, 'day_trades': ['YYYY-MM-DD', ...]}
    """

    def __init__(self, clock, state=None, enabled=True):
        self.clock = clock
        self.enabled = enabled
        state = state or {}
        self.buys = dict(state.get('buys', {}))
        self.day_trades = list(state.get('day_trades', []))

    def to_state(self):
        return {'buys': self.buys, 'day_trades': self.day_trades}

    def _window(self, today):
        return {d.isoformat() for d in self.clock.trading_days_back(today, PDT_WINDOW_DAYS)}

    def day_trades_in_window(self, today):
        window = self._window(today)
        return sum(1 for d in self.day_trades if d in window)

    def is_day_trade(self, symbol, today):
        return self.buys.get(symbol) == today.isoformat()

    def sell_allowed(self, symbol, equity, today):
        """(allowed, message). Only selling a position bought today can be a day trade."""
        if not self.enabled or equity >= PDT_EQUITY_THRESHOLD or not self.is_day_trade(symbol, today):
            return True, None
        used = self.day_trades_in_window(today)
        if used >= PDT_MAX_DAY_TRADES:
            return False, (
                f'PDT guard: selling {symbol} today would be day trade #{used + 1} '
                f'in 5 trading days (account under ${PDT_EQUITY_THRESHOLD:,}). '
                f'Holding until tomorrow.'
            )
        return True, None

    def record_buy(self, symbol, today):
        self.buys[symbol] = today.isoformat()

    def record_sell(self, symbol, today, sold_on=None):
        """`sold_on`: the day of a sale that is only recorded now, `today`."""
        day = sold_on or today
        if self.is_day_trade(symbol, day):
            self.day_trades.append(day.isoformat())
        self.buys.pop(symbol, None)
        # Forget day trades that have left the window
        window = self._window(today)
        self.day_trades = [d for d in self.day_trades if d in window]


class DailyLossGuard:
    """Trips once equity is `max_loss_pct` below the first equity seen today."""

    def __init__(self, max_loss_pct=0.0, day=None, start_equity=None):
        self.max_loss_pct = max_loss_pct
        self.day = day  # pass the saved day and start equity to carry on after a restart
        self.start_equity = start_equity

    def check(self, equity, today):
        """(tripped, message)."""
        if today != self.day or self.start_equity is None:
            self.day, self.start_equity = today, equity
        if not self.max_loss_pct or not self.start_equity:
            return False, None
        loss = 1 - equity / self.start_equity
        if loss >= self.max_loss_pct:
            return True, (
                f'Daily loss limit hit: equity ${equity:,.2f} is {loss:.1%} below '
                f"today's start (${self.start_equity:,.2f})."
            )
        return False, None
