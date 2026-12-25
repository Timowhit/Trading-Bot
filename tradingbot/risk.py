"""
Risk rules shared by the live bot loop and the backtester.

- limit_price:      percentage-based limit offset instead of a fixed $0.10
- exit_reason:      stop-loss / take-profit relative to average cost
- PDTGuard:         blocks the trade that would get a <$25k account flagged
                    as a Pattern Day Trader (4+ day trades in 5 trading days)
- DailyLossGuard:   trips when equity falls a set % below the day's start
"""

PDT_EQUITY_THRESHOLD = 25_000
PDT_MAX_DAY_TRADES = 3  # a 4th within 5 trading days triggers the PDT flag
PDT_WINDOW_DAYS = 5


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


class PDTGuard:
    """
    Tracks day trades (buy and sell of the same symbol on the same day).

    State is a plain dict so it can be saved in bot_settings.json:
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

    def record_sell(self, symbol, today):
        if self.is_day_trade(symbol, today):
            self.day_trades.append(today.isoformat())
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
