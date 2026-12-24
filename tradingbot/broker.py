"""
Broker seam: everything the bot reads from (or would send to) the brokerage.

The bot loop and the dashboard talk to a broker object instead of calling
robin_stocks directly, so tests and future brokers (e.g. Alpaca) can plug in
without touching the loop.

Orders are refused unless the `live_enabled` callable says the user has chosen
their real account; in PAPER mode tradingbot.execution fills orders in the
simulated portfolio instead. See docs/architecture/automated-trading.md.
"""

import datetime as dt
import math

# A matching order may carry a creation time slightly before ours if the two clocks differ
CLOCK_SKEW = dt.timedelta(seconds=60)


class LiveTradingDisabled(RuntimeError):
    """An order was attempted while the bot is trading on paper."""


class OrderRejected(RuntimeError):
    """The order was definitely not placed."""


class OrderUnknown(RuntimeError):
    """No usable reply: the order may or may not have been placed, so it must not be sent again."""


def _rejection_text(response):
    """Robinhood explains a refusal in 'detail' or in per-field lists of messages."""
    parts = []
    for value in response.values():
        parts.extend(str(v) for v in value) if isinstance(value, list) else parts.append(str(value))
    return ' '.join(parts)[:300] or 'no reason given'


class RobinhoodBroker:
    """Reads account data from Robinhood through robin_stocks."""

    name = 'robinhood'

    def __init__(self, rh, live_enabled=lambda: False):
        self.rh = rh  # robin_stocks.robinhood (or a fake with the same shape)
        self.live_enabled = live_enabled  # checked before every order

    # ---------------- account ----------------
    def account(self):
        """{'cash': float, 'equity': float}; raises if the profile can't be loaded."""
        profile = self.rh.account.build_user_profile()
        # With an expired session robin_stocks returns a profile without the balances
        if not profile or 'equity' not in profile or 'cash' not in profile:
            raise RuntimeError('Failed to fetch account profile')
        return {'cash': float(profile.get('cash', 0)), 'equity': float(profile.get('equity', 0))}

    def latest_prices(self, symbols):
        """{symbol: price}; 0.0 for any symbol without a usable quote."""
        raw = self.rh.stocks.get_latest_price(symbols)
        prices = {}
        for i, symbol in enumerate(symbols):
            try:
                price = float(raw[i]) if raw[i] else 0.0
            except (TypeError, ValueError, IndexError):
                price = 0.0
            # 'nan' and 'inf' parse as floats but would slip past every price comparison
            prices[symbol] = price if math.isfinite(price) and price > 0 else 0.0
        return prices

    def quote(self, symbol):
        """Robinhood quote dict (last_trade_price, previous_close, ...)."""
        return self.rh.stocks.get_stock_quote_by_symbol(symbol) or {}

    def daily_closes(self, symbol, span='week'):
        """Daily closing prices over `span`, oldest first (0.0 where a close is missing)."""
        bars = self.rh.stocks.get_stock_historicals(symbol, interval='day', span=span) or []
        return [float(bar.get('close_price') or 0) for bar in bars]

    def daily_bars(self, symbol, days):
        """
        [(date, close)] for the last completed trading days, oldest first, enough to
        cover `days` bars. Robinhood labels each daily bar with the date it covers.
        """
        span = '3month' if days <= 55 else 'year' if days <= 240 else '5year'
        bars = self.rh.stocks.get_stock_historicals(symbol, interval='day', span=span) or []
        out = []
        for bar in bars:
            try:
                day = dt.date.fromisoformat(str(bar['begins_at'])[:10])
                close = float(bar['close_price'])
            except (KeyError, TypeError, ValueError):
                continue
            if close > 0:
                out.append((day, close))
        return out

    def raw_holdings(self):
        return self.rh.account.build_holdings() or {}

    def holdings(self, symbols, raw=None):
        """{symbol: shares held} for the given symbols (0 if not held)."""
        raw = self.raw_holdings() if raw is None else raw
        out = {}
        for symbol in symbols:
            try:
                out[symbol] = float(raw[symbol]['quantity'])
            except (KeyError, TypeError, ValueError):
                out[symbol] = 0
        return out

    def holdings_detail(self, configured, raw=None):
        """
        Every configured symbol plus anything actually held, with quantity,
        average price, equity and percent change.
        Returns (holdings {symbol: qty}, info {symbol: {...}}).
        """
        raw = self.raw_holdings() if raw is None else raw
        symbols = list(set(configured) | set(raw.keys()))
        holdings, info = {}, {}
        for symbol in symbols:
            try:
                holdings[symbol] = float(raw[symbol]['quantity'])
                info[symbol] = {
                    'quantity': holdings[symbol],
                    'avg_price': float(raw[symbol]['average_buy_price']),
                    'equity': float(raw[symbol]['equity']),
                    'percent_change': float(raw[symbol]['percent_change']),
                    'configured': symbol in configured,
                }
            except (KeyError, TypeError):
                holdings[symbol] = 0
                info[symbol] = {
                    'quantity': 0,
                    'avg_price': 0,
                    'equity': 0,
                    'percent_change': 0,
                    'configured': symbol in configured,
                }
        return holdings, info

    def options_positions(self, log=print):
        """Open option positions with current mark and P/L. Errors are logged, not raised."""
        options = []
        try:
            positions = self.rh.options.get_open_option_positions()
        except Exception as e:
            log(f'Error fetching options: {e}')
            return options
        for opt in positions or []:
            try:
                qty = float(opt.get('quantity', 0))
                if qty <= 0:
                    continue
                option_id = opt.get('option_id', '')
                instrument, market = {}, {}
                if option_id:
                    try:
                        instrument = self.rh.options.get_option_instrument_data_by_id(option_id) or {}
                    except Exception as e:
                        log(f'Error getting option instrument: {e}')
                    try:
                        md = self.rh.options.get_option_market_data_by_id(option_id)
                        if md and isinstance(md, list):
                            market = md[0]
                        elif md and isinstance(md, dict):
                            market = md
                    except Exception as e:
                        log(f'Error getting market data: {e}')

                avg_price = float(opt.get('average_price', 0)) / 100  # Robinhood stores cents
                current = 0
                if market:
                    current = float(
                        market.get('adjusted_mark_price')
                        or market.get('mark_price')
                        or market.get('last_trade_price')
                        or 0
                    )
                pct = ((current - avg_price) / avg_price) * 100 if avg_price > 0 and current > 0 else 0
                options.append(
                    {
                        'symbol': opt.get('chain_symbol', 'N/A'),
                        'type': (instrument.get('type', '') or 'N/A').upper(),
                        'strike': float(instrument.get('strike_price', 0) or 0),
                        'expiration': opt.get('expiration_date') or instrument.get('expiration_date', 'N/A'),
                        'quantity': int(qty),
                        'avg_price': avg_price,
                        'current_price': current,
                        'equity': qty * current * 100,  # 100 shares per contract
                        'percent_change': pct,
                    }
                )
            except Exception as e:
                log(f'Error processing option: {e}')
        return options

    # ---------------- orders ----------------
    def buy_limit(self, symbol, shares, limit):
        """Place a real buy order, good for today. Returns its id; raises OrderRejected or OrderUnknown."""
        return self._place(lambda: self.rh.orders.order_buy_limit, symbol, shares, limit)

    def sell_limit(self, symbol, shares, limit):
        """Place a real sell order, good for today. Returns its id; raises OrderRejected or OrderUnknown."""
        return self._place(lambda: self.rh.orders.order_sell_limit, symbol, shares, limit)

    def _place(self, order_function, symbol, shares, limit):
        if not self.live_enabled():
            raise LiveTradingDisabled('The bot is trading on paper, so real orders are refused')
        try:
            response = order_function()(symbol, shares, limit, timeInForce='gfd')
        except Exception as e:
            # robin_stocks catches every error from the moment it sends the order, so one that
            # escapes happened while preparing it
            raise OrderRejected(f'The order could not be prepared: {e}') from e
        if not isinstance(response, dict):
            raise OrderUnknown(f'No reply from Robinhood to the order for {symbol}')
        if not response.get('id'):
            raise OrderRejected(_rejection_text(response))
        return response['id']

    def order_status(self, order_id):
        """{'state', 'filled' shares, 'average_price' or None}, or None if it couldn't be read."""
        info = self.rh.orders.get_stock_order_info(order_id)
        if not info or not info.get('state'):
            return None
        return {
            'state': info['state'],
            'filled': float(info.get('cumulative_quantity') or 0),
            'average_price': float(info['average_price']) if info.get('average_price') else None,
        }

    def find_order(self, side, symbol, shares, limit, since, exclude=()):
        """
        The id of an order placed since `since` that matches, or None if there is none.
        Raises if the order list can't be read: "not found" has to be certain.
        """
        since = since.astimezone(dt.timezone.utc) - CLOCK_SKEW
        orders = self.rh.orders.get_all_stock_orders(start_date=since.strftime('%Y-%m-%dT%H:%M:%SZ'))
        instruments = self.rh.stocks.get_instruments_by_symbols(symbol, info='url')
        if orders is None or None in orders or not instruments:
            raise RuntimeError('Could not read the order list')
        for order in orders:
            created = dt.datetime.fromisoformat(order['created_at'].replace('Z', '+00:00'))
            if (
                order['id'] not in exclude
                and order['side'] == side.lower()
                and order['instrument'] == instruments[0]
                and float(order['quantity']) == shares
                and abs(float(order.get('price') or 0) - limit) < 0.005
                and created >= since
            ):
                return order['id']
        return None

    def cancel(self, order_id):
        """Ask Robinhood to cancel an order. It may still fill first: check order_status afterwards."""
        self.rh.orders.cancel_stock_order(order_id)
