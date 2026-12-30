"""
Trading strategies. Each turns a stream of prices (one per check intraday, one
per day in swing mode) into BUY / SELL / HOLD, or WAIT while it collects enough
history. The engine (engine.py) then applies position sizing and risk rules.

    sma        Mean reversion around a simple moving average (the original strategy)
    rsi        Buy when RSI is oversold, sell when overbought
    bollinger  Buy below the lower Bollinger Band, sell above the upper band
    sma_cross  Trend following: hold while a fast SMA is above a slow SMA
    macd       Trend following: hold while the MACD line is above its signal line
    trend_hold Stay invested; leave in a long decline and come back early after a rebound
    core_trend The signals of trend_hold, but decide() keeps `core_pct` of the shares when they say sell
    mid_term   Momentum over months: own what costs more than it did half a year ago
    long_term  The same over a year, for holding months to years
    buy_hold   Buy once and keep it

The last three count trading days, so they always decide once a day (DAILY_STRATEGIES).

Pick one with the `strategy` setting; make_strategy() builds it. The live bot,
swing mode and the backtester all go through make_strategy, so a backtest runs
exactly what the bot trades.
"""

import math

STRATEGIES = {
    'sma': 'SMA mean reversion',
    'rsi': 'RSI oversold / overbought',
    'bollinger': 'Bollinger Bands',
    'sma_cross': 'Moving-average crossover (trend)',
    'macd': 'MACD (trend)',
    'trend_hold': 'Stay invested, step aside in declines',
    'core_trend': 'Always hold a core, follow the trend with the rest',
    'mid_term': 'Mid-term momentum',
    'long_term': 'Long-term momentum',
    'buy_hold': 'Buy and hold',
}

# Trading styles of their own: they only make sense on daily closes. {strategy: name of the style}
DAILY_STRATEGIES = {'mid_term': 'Mid-term', 'long_term': 'Long-term', 'buy_hold': 'Buy and hold'}


def _money(value):
    return f'${value:,.2f}'


class PriceStrategy:
    """Shared history handling. Subclasses set `lookback` and implement _signal / _status."""

    lookback = 1  # prices needed before the first signal
    history_factor = 2  # history kept = lookback * history_factor

    def __init__(self, stocks):
        self.stocks = list(stocks)
        self.price_history = {stock: [] for stock in self.stocks}
        self.runtime = 0

    @property
    def history_cap(self):
        return self.lookback * self.history_factor

    def seed_history(self, stock, prices):
        """Pre-load recent prices (e.g. on startup) so the bot doesn't wait a full window."""
        history = self.price_history.setdefault(stock, [])
        history.extend(float(p) for p in prices if p)
        del history[: -self.history_cap]

    def get_trade_signal(self, stock, current_price):
        history = self.price_history.setdefault(stock, [])
        history.append(current_price)
        if len(history) > self.history_cap:  # bounded memory
            del history[: -self.history_cap]
        if len(history) < self.lookback:
            return 'WAIT'
        return self._signal(history)

    def get_status(self, stock):
        """
        Numbers for the dashboard and log. Always has prices_collected, needed,
        indicator (short text) and hint_buy / hint_sell (what would trigger the next
        trade). sma / price_sma_ratio / buy_below / sell_above are filled where the
        strategy has a price level to show, else None.
        """
        prices = self.price_history.get(stock, [])
        status = {
            'prices_collected': len(prices),
            'needed': self.lookback,
            'sma': None,
            'price_sma_ratio': None,
            'buy_below': None,
            'sell_above': None,
            'indicator': '',
            'hint_buy': '',
            'hint_sell': '',
        }
        if len(prices) >= self.lookback:
            status.update(self._status(prices))
        return status

    def increment_runtime(self):
        self.runtime += 1

    # subclasses
    def _signal(self, history):
        raise NotImplementedError

    def _status(self, history):
        return {}


class TradingStrategy(PriceStrategy):
    """
    SMA mean reversion. BUY when price drops more than `trading_buffer` below its
    simple moving average, SELL when it rises more than `trading_buffer` above it.
    """

    name = 'sma'

    def __init__(self, stocks, sma_window=12, trading_buffer=0.002):
        super().__init__(stocks)
        self.sma_window = sma_window
        self.trading_buffer = trading_buffer
        self.lookback = sma_window

    def _signal(self, history):
        window = history[-self.sma_window :]
        sma = sum(window) / len(window)
        current_price = history[-1]
        ratio = current_price / sma if sma > 0 else 1.0
        if ratio < (1 - self.trading_buffer):
            return 'BUY'
        if ratio > (1 + self.trading_buffer):
            return 'SELL'
        return 'HOLD'

    def get_status(self, stock):
        prices = self.price_history.get(stock, [])
        if len(prices) >= self.sma_window:
            sma = sum(prices[-self.sma_window :]) / self.sma_window
            current = prices[-1]
            ratio = current / sma if sma > 0 else 1.0
        else:
            sma = sum(prices) / len(prices) if prices else 0
            ratio = 1.0
        buy_below = sma * (1 - self.trading_buffer) if sma else None
        sell_above = sma * (1 + self.trading_buffer) if sma else None
        return {
            'sma': sma,
            'price_sma_ratio': ratio,
            'prices_collected': len(prices),
            'needed': self.sma_window,
            # Prices that would trigger a signal right now (for "explain the signal" in the UI)
            'buy_below': buy_below,
            'sell_above': sell_above,
            'indicator': f'SMA {_money(sma)}' if sma else '',
            'hint_buy': f'Buys below {_money(buy_below)}' if buy_below else '',
            'hint_sell': f'Sells above {_money(sell_above)}' if sell_above else '',
        }


# Older name kept for anything importing it
SmaStrategy = TradingStrategy


def rsi(prices, period):
    """Wilder's RSI over the whole series (0-100). Needs len(prices) > period."""
    gains, losses = [], []
    for a, b in zip(prices, prices[1:]):
        change = b - a
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for gain, loss in zip(gains[period:], losses[period:]):
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100 - 100 / (1 + rs)


class RsiStrategy(PriceStrategy):
    """BUY when RSI falls below `buy_below` (oversold), SELL when it rises above `sell_above`."""

    name = 'rsi'
    history_factor = 4  # Wilder smoothing settles with more history

    def __init__(self, stocks, period=14, buy_below=30, sell_above=70):
        super().__init__(stocks)
        self.period, self.buy_below, self.sell_above = period, buy_below, sell_above
        self.lookback = period + 1

    def _signal(self, history):
        value = rsi(history, self.period)
        if value < self.buy_below:
            return 'BUY'
        if value > self.sell_above:
            return 'SELL'
        return 'HOLD'

    def _status(self, history):
        value = rsi(history, self.period)
        return {
            'indicator': f'RSI {value:.1f}',
            'hint_buy': f'Buys when RSI < {self.buy_below:g} (now {value:.1f})',
            'hint_sell': f'Sells when RSI > {self.sell_above:g} (now {value:.1f})',
        }


class BollingerStrategy(PriceStrategy):
    """BUY below the lower band (SMA - k·σ), SELL above the upper band (SMA + k·σ)."""

    name = 'bollinger'

    def __init__(self, stocks, period=20, num_std=2.0):
        super().__init__(stocks)
        self.period, self.num_std = period, num_std
        self.lookback = period

    def bands(self, history):
        window = history[-self.period :]
        mid = sum(window) / len(window)
        std = math.sqrt(sum((p - mid) ** 2 for p in window) / len(window))
        return mid - self.num_std * std, mid, mid + self.num_std * std

    def _signal(self, history):
        lower, _, upper = self.bands(history)
        price = history[-1]
        if price < lower:
            return 'BUY'
        if price > upper:
            return 'SELL'
        return 'HOLD'

    def _status(self, history):
        lower, mid, upper = self.bands(history)
        return {
            'sma': mid,
            'price_sma_ratio': history[-1] / mid if mid else None,
            'buy_below': lower,
            'sell_above': upper,
            'indicator': f'Bands {_money(lower)}–{_money(upper)}',
            'hint_buy': f'Buys below {_money(lower)}',
            'hint_sell': f'Sells above {_money(upper)}',
        }


class SmaCrossStrategy(PriceStrategy):
    """Trend following: BUY while the fast SMA is above the slow SMA, SELL while it's below."""

    name = 'sma_cross'

    def __init__(self, stocks, fast=10, slow=30):
        super().__init__(stocks)
        self.fast, self.slow = fast, slow
        self.lookback = slow

    def averages(self, history):
        return sum(history[-self.fast :]) / self.fast, sum(history[-self.slow :]) / self.slow

    def _signal(self, history):
        fast, slow = self.averages(history)
        if fast > slow:
            return 'BUY'
        if fast < slow:
            return 'SELL'
        return 'HOLD'

    def _status(self, history):
        fast, slow = self.averages(history)
        trend = 'up' if fast > slow else 'down' if fast < slow else 'flat'
        return {
            'sma': slow,
            'price_sma_ratio': fast / slow if slow else None,
            'indicator': f'Fast {_money(fast)} / slow {_money(slow)}',
            'hint_buy': f'Trend {trend}: buys while the {self.fast}-bar average is above the {self.slow}-bar',
            'hint_sell': f'Trend {trend}: sells when the {self.fast}-bar average drops below the {self.slow}-bar',
        }


def ema_series(values, period):
    """Exponential moving average, seeded with the SMA of the first `period` values."""
    k = 2 / (period + 1)
    out = [sum(values[:period]) / period]
    for v in values[period:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


class MacdStrategy(PriceStrategy):
    """Trend following: BUY while MACD (fast EMA - slow EMA) is above its signal EMA, SELL while below."""

    name = 'macd'
    history_factor = 4

    def __init__(self, stocks, fast=12, slow=26, signal=9):
        super().__init__(stocks)
        self.fast, self.slow, self.signal_period = fast, slow, signal
        self.lookback = slow + signal

    def lines(self, history):
        fast = ema_series(history, self.fast)[self.slow - self.fast :]
        slow = ema_series(history, self.slow)
        macd = [f - s for f, s in zip(fast, slow)]
        signal = ema_series(macd, self.signal_period)
        return macd[-1], signal[-1]

    def _signal(self, history):
        macd, signal = self.lines(history)
        if macd > signal:
            return 'BUY'
        if macd < signal:
            return 'SELL'
        return 'HOLD'

    def _status(self, history):
        macd, signal = self.lines(history)
        return {
            'indicator': f'MACD {macd:+.3f} / signal {signal:+.3f}',
            'hint_buy': 'Buys while MACD is above its signal line',
            'hint_sell': 'Sells when MACD drops below its signal line',
        }


TREND_FAST_BARS = 20  # a rebound must also be above the average of this many prices
TREND_LOW_BARS = 63  # a rebound is measured from the lowest of this many prices (a quarter of days)


class TrendHoldStrategy(PriceStrategy):
    """
    Own the stock unless it is in a long decline.

    BUY while the price is above its slow average, and earlier than that after a rebound: at
    least `rebound` above its recent low and above its fast average. SELL when the price is more
    than `buffer` below the slow average and there is no rebound. In between, HOLD.

    Args:
        slow: prices in the slow average
        buffer: how far below it the price may fall before selling (0.05 = 5%)
        rebound: rise from the recent low that counts as a rebound (0.08 = 8%, 0 = off)
    """

    def __init__(self, stocks, slow=200, buffer=0.05, rebound=0.08, name='trend_hold'):
        super().__init__(stocks)
        self.name = name
        self.slow, self.buffer, self.rebound = slow, buffer, rebound
        self.lookback = max(slow, TREND_LOW_BARS)

    def slow_average(self, history):
        return sum(history[-self.slow :]) / self.slow

    def rebounding(self, history):
        if not self.rebound:
            return False
        price = history[-1]
        fast = sum(history[-TREND_FAST_BARS:]) / TREND_FAST_BARS
        return price >= min(history[-TREND_LOW_BARS:]) * (1 + self.rebound) and price > fast

    def _signal(self, history):
        price, slow = history[-1], self.slow_average(history)
        if price > slow or self.rebounding(history):
            return 'BUY'
        if price < slow * (1 - self.buffer):
            return 'SELL'
        return 'HOLD'

    def _status(self, history):
        slow = self.slow_average(history)
        rebound = f', or once {self.rebound:.0%} above the recent low' if self.rebound else ''
        return {
            'sma': slow,
            'price_sma_ratio': history[-1] / slow if slow else None,
            'indicator': f'{self.slow}-price average {_money(slow)}',
            'hint_buy': f'Buys above {_money(slow)}{rebound}',
            'hint_sell': f'Sells below {_money(slow * (1 - self.buffer))}' + (' unless rebounding' if rebound else ''),
        }


class MomentumStrategy(PriceStrategy):
    """
    Own a stock while it costs more than it did `days` prices ago.

    BUY above that earlier price, SELL more than `buffer` below it, HOLD in between, so a price
    hovering around the line doesn't cause a trade a day.

    Args:
        name: 'mid_term' or 'long_term'
        days: how far back to compare (126 is about six months of trading days, 252 a year)
        buffer: how far below the earlier price it may be before selling (0.05 = 5%)
    """

    def __init__(self, stocks, name, days, buffer):
        super().__init__(stocks)
        self.name, self.days, self.buffer = name, days, buffer
        self.lookback = days + 1

    def _signal(self, history):
        price, earlier = history[-1], history[-1 - self.days]
        if price > earlier:
            return 'BUY'
        if price < earlier * (1 - self.buffer):
            return 'SELL'
        return 'HOLD'

    def _status(self, history):
        earlier = history[-1 - self.days]
        return {
            'indicator': f'{history[-1] / earlier - 1:+.1%} in {self.days} days',
            'hint_buy': f'Buys above {_money(earlier)}, the price {self.days} days ago',
            'hint_sell': f'Sells below {_money(earlier * (1 - self.buffer))}',
        }


class BuyHoldStrategy(PriceStrategy):
    """Always BUY: the engine buys what it doesn't hold yet. Only a stop-loss or take-profit sells."""

    name = 'buy_hold'

    def _signal(self, history):
        return 'BUY'

    def _status(self, history):
        return {
            'indicator': 'Buy and hold',
            'hint_buy': 'Buys at the next decision if the limits leave room',
            'hint_sell': 'Never sells by itself; your stop-loss and take-profit still do',
        }


def make_strategy(settings, stocks):
    """The strategy chosen in settings (default: SMA). SMA follows the intraday/swing style."""
    from .settings import strategy_params  # local import: settings imports nothing from here

    name = settings.get('strategy', 'sma')
    if name == 'rsi':
        return RsiStrategy(
            stocks,
            int(settings.get('rsi_period', 14)),
            float(settings.get('rsi_buy_below', 30)),
            float(settings.get('rsi_sell_above', 70)),
        )
    if name == 'bollinger':
        return BollingerStrategy(stocks, int(settings.get('bb_period', 20)), float(settings.get('bb_std', 2.0)))
    if name == 'sma_cross':
        return SmaCrossStrategy(stocks, int(settings.get('cross_fast', 10)), int(settings.get('cross_slow', 30)))
    if name == 'macd':
        return MacdStrategy(
            stocks,
            int(settings.get('macd_fast', 12)),
            int(settings.get('macd_slow', 26)),
            int(settings.get('macd_signal', 9)),
        )
    if name in ('trend_hold', 'core_trend'):
        return TrendHoldStrategy(
            stocks,
            int(settings.get('trend_slow', 200)),
            float(settings.get('trend_buffer', 0.05)),
            float(settings.get('trend_rebound', 0.08)),
            name,
        )
    if name in ('mid_term', 'long_term'):
        default_days, default_buffer = (126, 0.03) if name == 'mid_term' else (252, 0.05)
        return MomentumStrategy(
            stocks,
            name,
            int(settings.get(f'{name}_days', default_days)),
            float(settings.get(f'{name}_buffer', default_buffer)),
        )
    if name == 'buy_hold':
        return BuyHoldStrategy(stocks)
    window, buffer = strategy_params(settings)
    return TradingStrategy(stocks, window, buffer)
