"""
SMA mean-reversion strategy (moved unchanged from Trading_Bot_Dashboard.py).

BUY when price drops more than `trading_buffer` below its simple moving
average, SELL when it rises more than `trading_buffer` above it, otherwise
HOLD. Returns WAIT until `sma_window` prices have been collected.
"""


class TradingStrategy:
    def __init__(self, stocks, sma_window=12, trading_buffer=0.002):
        self.stocks = list(stocks)
        self.sma_window = sma_window
        self.trading_buffer = trading_buffer
        self.price_history = {stock: [] for stock in self.stocks}
        self.runtime = 0

    def seed_history(self, stock, prices):
        """Pre-load recent prices (e.g. on startup) so the bot doesn't wait a full window."""
        history = self.price_history.setdefault(stock, [])
        history.extend(float(p) for p in prices if p)
        del history[:-self.sma_window * 2]

    def get_trade_signal(self, stock, current_price):
        history = self.price_history.setdefault(stock, [])
        history.append(current_price)

        # Keep 2x the window so memory doesn't grow forever
        if len(history) > self.sma_window * 2:
            del history[:-self.sma_window * 2]

        if len(history) < self.sma_window:
            return 'WAIT'

        window = history[-self.sma_window:]
        sma = sum(window) / len(window)
        ratio = current_price / sma if sma > 0 else 1.0

        if ratio < (1 - self.trading_buffer):
            return 'BUY'
        if ratio > (1 + self.trading_buffer):
            return 'SELL'
        return 'HOLD'

    def get_status(self, stock):
        prices = self.price_history.get(stock, [])
        if len(prices) >= self.sma_window:
            sma = sum(prices[-self.sma_window:]) / self.sma_window
            current = prices[-1]
            ratio = current / sma if sma > 0 else 1.0
        else:
            sma = sum(prices) / len(prices) if prices else 0
            ratio = 1.0
        return {
            'sma': sma,
            'price_sma_ratio': ratio,
            'prices_collected': len(prices),
            # Prices that would trigger a signal right now (for "explain the signal" in the UI)
            'buy_below': sma * (1 - self.trading_buffer) if sma else None,
            'sell_above': sma * (1 + self.trading_buffer) if sma else None,
        }

    def increment_runtime(self):
        self.runtime += 1
