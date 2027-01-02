"""
Which stocks and funds suited the chosen strategy, for an owner who doesn't know what to watch.

suggest() replays the strategy on each symbol of CANDIDATES, ranks them on the earlier years and
shows the last year, which the ranking never saw, next to it. StockFinder loads the prices and runs
that in the background. Nothing here changes a setting or trades: the owner adds symbols and saves.

CANDIDATES is a fixed list of large companies and funds as they are known today. Those did well
enough to still be large, so every past result below is flattering (survivorship bias).
"""

import logging
import threading
import time

from .autotest import HISTORY_DAYS, PricesUnavailable, last_finished_day
from .market_clock import MarketClock
from .optimizer import TRADING_DAYS_PER_YEAR, describe, measure, replay, to_bars
from .preferences import preferences_from
from .risk import SIMILAR_CORRELATION, correlation
from .settings import default_settings, is_swing, stocks_from
from .strategy import make_strategy

log = logging.getLogger(__name__)

# symbol: (name, kind). Two or so large companies per sector; funds for markets, sectors, bonds and gold.
CANDIDATES = {
    'SPY': ('S&P 500', 'fund'),
    'QQQ': ('Nasdaq 100', 'fund'),
    'DIA': ('Dow Jones Industrial Average', 'fund'),
    'IWM': ('Small US companies', 'fund'),
    'VTV': ('US value stocks', 'fund'),
    'SCHD': ('US dividend stocks', 'fund'),
    'USMV': ('Calmer US stocks', 'fund'),
    'VEA': ('Developed markets outside the US', 'fund'),
    'VWO': ('Emerging markets', 'fund'),
    'XLK': ('Technology', 'fund'),
    'XLF': ('Banks and finance', 'fund'),
    'XLV': ('Health care', 'fund'),
    'XLE': ('Energy', 'fund'),
    'XLI': ('Industrial companies', 'fund'),
    'XLP': ('Everyday goods', 'fund'),
    'XLU': ('Utilities', 'fund'),
    'VNQ': ('Real estate', 'fund'),
    'BND': ('US bonds', 'fund'),
    'TLT': ('Long US government bonds', 'fund'),
    'GLD': ('Gold', 'fund'),
    'AAPL': ('Apple', 'stock'),
    'MSFT': ('Microsoft', 'stock'),
    'NVDA': ('Nvidia', 'stock'),
    'GOOGL': ('Alphabet', 'stock'),
    'META': ('Meta', 'stock'),
    'AMZN': ('Amazon', 'stock'),
    'HD': ('Home Depot', 'stock'),
    'MCD': ("McDonald's", 'stock'),
    'WMT': ('Walmart', 'stock'),
    'KO': ('Coca-Cola', 'stock'),
    'PG': ('Procter & Gamble', 'stock'),
    'JPM': ('JPMorgan Chase', 'stock'),
    'V': ('Visa', 'stock'),
    'JNJ': ('Johnson & Johnson', 'stock'),
    'LLY': ('Eli Lilly', 'stock'),
    'UNH': ('UnitedHealth', 'stock'),
    'XOM': ('Exxon Mobil', 'stock'),
    'CVX': ('Chevron', 'stock'),
    'CAT': ('Caterpillar', 'stock'),
    'UNP': ('Union Pacific', 'stock'),
    'LIN': ('Linde', 'stock'),
    'NEE': ('NextEra Energy', 'stock'),
}

SHOWN_PER_KIND = 5
CHECK_DAYS = TRADING_DAYS_PER_YEAR  # the last year is kept out of the ranking
MIN_RANK_DAYS = TRADING_DAYS_PER_YEAR
FULL_HISTORY = 0.95  # with less than this share of the longest history, a stock is judged on other days
# Each symbol is replayed on its own with nearly all the money in it. The rest pays the order costs.
MEASURE_SHARE = 0.95
MIN_COMPARED = 10  # with prices for fewer symbols than this there is nothing to choose from
MAX_FAILURES_IN_A_ROW = 3  # then Robinhood is down: don't wait for a timeout per symbol


def _figures(returns, prefs):
    stats = measure(returns, prefs)
    return {key: stats[key] for key in ('annual_return', 'max_drawdown', 'ratio', 'score')}


def _closest(closes, watched):
    """(the watched stock it moves most like as {'symbol', 'correlation'} or None, symbols without an answer)."""
    values = {symbol: correlation(closes, other) for symbol, other in watched.items()}
    known = [symbol for symbol, value in values.items() if value is not None]
    top = max(known, key=values.get, default=None)
    closest = {'symbol': top, 'correlation': values[top]} if top else None
    return closest, [symbol for symbol in watched if symbol not in known]


def suggest(history, settings, budget=None, watched=None):
    """
    Args:
        history: {symbol: [(date, close), ...]} oldest first, on finished trading days
        settings: the bot's settings; the strategy, its stop-loss and the preferences are used
        budget: the most dollars one purchase may cost. With whole shares a dearer one could
            never be bought. None = unknown or fractional shares, leave nothing out for its price
        watched: {symbol: closes} of the stocks already on the owner's list, to compare the picks with

    Returns:
        JSON-ready dict: `picks` (best first, at most SHOWN_PER_KIND of each kind, no two that move
        together), `average` (figures of everything compared), `group` (last year's average return of the picks and of everything compared) and
        `left_out` ({reason: [symbol]})

    Raises:
        PricesUnavailable: too few symbols have enough prices to compare
    """
    settings = {**default_settings(), **settings}
    prefs = preferences_from(settings)
    alone = {
        **settings,
        'timeframe': 'swing',
        'max_cash_per_stock': MEASURE_SHARE,
        'max_invested_pct': 1,
        'max_similar_pct': 1,
        'min_shares_to_buy': 1,
        'fractional_shares': False,
    }
    warm_up = make_strategy(alone, []).lookback
    history = {symbol: closes for symbol, closes in history.items() if closes}
    longest = max((len(closes) for closes in history.values()), default=0)
    newest = max((closes[-1][0] for closes in history.values()), default=None)
    left_out = {'history': [], 'price': [], 'result': [], 'similar': []}
    compared = []
    for symbol, closes in history.items():
        enough = len(closes) >= max(warm_up + MIN_RANK_DAYS + CHECK_DAYS, FULL_HISTORY * longest)
        if not enough or closes[-1][0] != newest:
            left_out['history'].append(symbol)
            continue
        # Prices are scaled so that whole shares don't favor cheap stocks; signals only use ratios
        scale = 50 / closes[0][1]
        track = replay(to_bars({symbol: [(day, close * scale) for day, close in closes]}, [symbol]), alone)
        name, kind = CANDIDATES.get(symbol, (symbol, 'stock'))
        compared.append(
            {
                'symbol': symbol,
                'name': name,
                'kind': kind,
                'price': closes[-1][1],
                'ranked': _figures(track.returns[warm_up:-CHECK_DAYS], prefs),
                'check': _figures(track.returns[-CHECK_DAYS:], prefs),
                'held': closes[-1][1] / closes[-1 - CHECK_DAYS][1] - 1,  # simply owning it over the last year
                'sales': len(track.closed_days),
            }
        )
        time.sleep(0)  # let the trading loop and web requests in
    if len(compared) < MIN_COMPARED:
        raise PricesUnavailable(f'Only {len(compared)} stocks and funds have enough daily prices to compare.')

    picks = []
    for row in sorted(compared, key=lambda row: row['ranked']['score'], reverse=True):
        symbol = row['symbol']
        if sum(pick['kind'] == row['kind'] for pick in picks) == SHOWN_PER_KIND:
            continue
        if row['ranked']['score'] <= 0:  # cash would have suited these preferences better
            left_out['result'].append(symbol)
            continue
        if budget is not None and row['price'] > budget:
            left_out['price'].append(symbol)
            continue
        alike = (correlation(history[symbol], history[pick['symbol']]) for pick in picks)
        if any(value is None or value >= SIMILAR_CORRELATION for value in alike):
            left_out['similar'].append(symbol)
            continue
        closest, unknown = _closest(history[symbol], {s: c for s, c in (watched or {}).items() if s != symbol})
        picks.append({**row, 'alike': closest, 'not_compared': unknown})

    def average(rows):
        return sum(row['check']['annual_return'] for row in rows) / len(rows) if rows else None

    return {
        'strategy': describe(settings),
        'risk': prefs['risk_tolerance'],
        'through': newest.isoformat(),
        'check_from': history[compared[0]['symbol']][-CHECK_DAYS][0].isoformat(),
        'compared': len(compared),
        'picks': picks,
        'average': {
            part: {key: sum(row[part][key] for row in compared) / len(compared) for key in compared[0][part]}
            for part in ('ranked', 'check')
        },
        'group': {'picks': average(picks), 'all': average(compared)},
        'left_out': left_out,
    }


class StockFinder:
    """
    Runs suggest() in the background, one at a time, and keeps the last result in memory.

    Args:
        broker: needs daily_bars(symbol, days) -> [(date, close)]
        login_check: callable returning None when prices can be read, else why not
        now: injectable for tests
    """

    def __init__(self, broker, login_check, now=MarketClock.now):
        self.broker = broker
        self.login_check = login_check
        self.now = now
        self.thread = None
        self._lock = threading.Lock()  # guards the three fields below
        self._running = False
        self._error = None
        self._result = None
        self._prices = (None, {})  # (finished day, {symbol: closes}); only the running thread uses it

    def start(self, settings, budget=None, done=lambda result: None):
        """
        Begin a search for these settings; `done` gets the result, or None if it failed.
        Returns None, or why it can't start, for the user.
        """
        if not is_swing(settings):
            return (
                'Suggestions are based on daily prices, so they need a style that decides once a day. '
                'Choose another trading style first.'
            )
        with self._lock:
            if self._running:
                return 'Already looking. This can take a minute.'
            self._running, self._error, self._result = True, None, None
        self.thread = threading.Thread(
            target=self._run, args=(settings, budget, done), name='stock-finder', daemon=True
        )
        self.thread.start()
        return None

    def status(self):
        """{'running', 'error', 'result'}; the error is written for the user."""
        with self._lock:
            return {'running': self._running, 'error': self._error, 'result': self._result}

    def _run(self, settings, budget, done):
        result = error = None
        try:
            problem = self.login_check()
            if problem:
                raise PricesUnavailable(f'Prices are not available: {problem}')
            prices = self._history(settings)
            candidates = {s: closes for s, closes in prices.items() if s in CANDIDATES}
            watched = {s: prices.get(s, []) for s in stocks_from(settings)}
            result = suggest(candidates, settings, budget, watched)
            done(result)
        except PricesUnavailable as e:
            error = str(e)
        except Exception as e:  # the details go to the log, not to the browser
            log.exception(f'Looking for stocks failed: {e}')
            result, error = None, 'Something went wrong. See the server log for details.'
        if error:
            done(None)
        with self._lock:
            self._running, self._error, self._result = False, error, result

    def _history(self, settings):
        """Closes of every candidate and watched stock up to the last finished day, each asked for once a day."""
        clock = MarketClock(extra_holidays=settings.get('extra_market_holidays') or [])
        day = last_finished_day(clock, self.now())
        saved_day, prices = self._prices
        if saved_day != day:
            prices = {}
            self._prices = (day, prices)
        failures = 0
        for symbol in dict.fromkeys((*CANDIDATES, *stocks_from(settings))):
            if symbol in prices:
                continue
            try:
                closes = [bar for bar in self.broker.daily_bars(symbol, HISTORY_DAYS) if bar[0] <= day]
            except Exception as e:
                log.warning(f"{symbol}: couldn't load daily prices ({e})")
                failures += 1
                if failures == MAX_FAILURES_IN_A_ROW:
                    raise PricesUnavailable("Robinhood isn't giving prices right now. Try again later.") from e
                continue
            failures = 0
            if closes:
                prices[symbol] = closes
        return prices
