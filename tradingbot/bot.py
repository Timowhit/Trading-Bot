"""
The trading bot: a background thread that checks prices on an interval and
trades the paper portfolio.

BotRunner owns the thread, the stop flag and the live state the dashboard
shows. The web app creates one runner and calls start/stop/halt/snapshot;
nothing here imports Flask.
"""

import datetime as dt
import threading
import time
import traceback

from .engine import decide
from .market_clock import ET, MarketClock
from .notify import NullNotifier, daily_summary_message, trade_message
from .paper import InsufficientFunds
from .risk import DailyLossGuard, PDTGuard
from .settings import is_swing, make_market_clock, stocks_from, strategy_params
from .strategy import STRATEGIES, make_strategy


def initial_state():
    return {
        'running': False,  # Whether the trading loop is active
        'last_update': None,  # Timestamp of last data refresh
        'holdings': {},  # {symbol: quantity} in the real account
        'holdings_info': {},  # Detailed holdings (avg price, equity, P/L)
        'options': [],  # Open option positions
        'prices': {},  # {symbol: latest price}
        'signals': {},  # {symbol: 'BUY'/'SELL'/'HOLD'/'WAIT'}
        'sma_values': {},  # {symbol: SMA}
        'ratios': {},  # {symbol: price / SMA}
        'cash': 0,  # Real account cash
        'equity': 0,  # Real account equity
        'trade_log': [],  # Recent trades shown on the dashboard (newest first)
        'configured_stocks': [],  # Symbols the user monitors
        'strategy_shown_this_session': False,
        'active_preset': None,
    }


class BotRunner:
    """
    Args:
        broker: account/price source (tradingbot.broker.RobinhoodBroker or a fake)
        settings: tradingbot.settings.SettingsFile
        store: tradingbot.storage.Store
        paper: tradingbot.paper.PaperPortfolio
        paper_lock: lock guarding `paper` (the web app shares it)
        login_check: callable returning None when the broker is ready, else an error message
        mode: 'PAPER' (live trading is disabled)
        clock_factory: settings -> market clock (tests swap in a fake)
        notifier: tradingbot.notify.Notifier (trades, halts, errors, daily summary)
        sleep, log: injectable for tests
    """

    def __init__(
        self,
        broker,
        settings,
        store,
        paper,
        paper_lock,
        login_check,
        mode='PAPER',
        clock_factory=make_market_clock,
        sleep=time.sleep,
        log=print,
        notifier=None,
    ):
        self.broker = broker
        self.settings = settings
        self.store = store
        self.paper = paper
        self.paper_lock = paper_lock
        self.login_check = login_check
        self.mode = mode
        self.clock_factory = clock_factory
        self.sleep = sleep
        self.log = log
        self.notifier = notifier or NullNotifier()

        self.state = initial_state()
        self.lock = threading.Lock()  # guards self.state
        self.stop_event = threading.Event()
        self.thread = None

    # ---------------- control ----------------
    @property
    def running(self):
        with self.lock:
            return self.state['running']

    def start(self):
        """Start the loop in a background thread. Returns (started, message)."""
        with self.lock:  # check-and-set under one lock so two callers can't both start it
            if self.state['running']:
                return False, 'Bot is already running'
            self.state['running'] = True
        # Clear the stop flag before reading the halt: one pressed from here on sets it again
        self.stop_event.clear()
        try:
            halted = self.settings.load().get('trading_halted')
        except ValueError as e:
            # Defaults would drop a halt and the owner's risk limits, so don't trade on them
            self.log(f'Settings file is unreadable: {e}')
            self.set(running=False)
            return False, "The settings file can't be read, so the bot was not started. Fix or restore it first."
        if halted:
            self.set(running=False)
            return False, f'Trading is halted: {halted.get("reason")}. Resume it from the dashboard first.'
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()
        return True, 'Bot started'

    def stop(self):
        """Ask the loop to stop after its current step. Returns (sent, message)."""
        if not self.running:
            return False, 'Bot is not running'
        self.stop_event.set()
        return True, 'Stop signal sent'

    def halt(self, reason):
        """Kill switch: stop the bot and keep it stopped (even across restarts) until resumed."""
        self.settings.update(trading_halted={'at': dt.datetime.now().isoformat(timespec='seconds'), 'reason': reason})
        self.stop_event.set()
        self.log(f'🛑 TRADING HALTED: {reason}')
        self.notifier.notify(
            'halt',
            '🛑 Trading halted',
            f'{reason}\nThe bot stays stopped until you press Resume on the dashboard.',
            priority='urgent',
        )

    def resume(self):
        self.settings.update(trading_halted=None)

    # ---------------- state ----------------
    def snapshot(self):
        with self.lock:
            return dict(self.state)

    def update(self, **values):
        """Set state keys and stamp last_update."""
        with self.lock:
            self.state.update(values)
            self.state['last_update'] = dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    def set(self, **values):
        """Set state keys without touching last_update."""
        with self.lock:
            self.state.update(values)

    def add_trade_log(self, stock, action, shares, price):
        with self.lock:
            self.state['trade_log'].insert(
                0,
                {
                    'time': dt.datetime.now().strftime('%H:%M:%S'),
                    'stock': stock,
                    'action': action,
                    'shares': shares,
                    'price': price,
                },
            )
            self.state['trade_log'] = self.state['trade_log'][:50]

    def clear_paper_view(self):
        with self.lock:
            self.state['trade_log'] = []
            self.state.pop('paper', None)

    def _save_pdt_state(self, guard):
        self.settings.update(pdt_state=guard.to_state())

    def _wait(self, seconds, step=1):
        """Sleep in small steps so a stop request is noticed quickly."""
        for _ in range(int(seconds // step)):
            if self.stop_event.is_set():
                break
            self.sleep(step)

    # ---------------- the loop ----------------
    def run(self):
        """
        1. Check the broker login
        2. Load settings and risk rules, warm up the SMA from saved prices
        3. Loop until stopped: market open? -> prices -> daily loss check ->
           signal per stock -> decision (stop-loss, take-profit, PDT, cooldown) ->
           paper fill + journal -> dashboard state -> wait
        """
        log = self.log
        log('=' * 60)
        log('TRADING BOT STARTED')
        log('=' * 60)
        try:
            error = self.login_check()
            if error:
                log(f'ERROR: {error}')
                self.set(running=False, error=error)
                self.notifier.notify('error', '⚠️ Bot could not start', error, priority='high')
                return
            log('✓ Login verified!')
            self.set(error=None)

            settings = self.settings.load()
            stocks = stocks_from(settings)
            swing = is_swing(settings)
            sma_window, trading_buffer = strategy_params(settings)
            check_interval = int(settings.get('check_interval', 30))
            lead = dt.timedelta(minutes=int(settings.get('swing_decision_lead_minutes', 15)))

            clock = self.clock_factory(settings)
            pdt_guard = PDTGuard(clock, settings.get('pdt_state'), enabled=settings.get('pdt_guard', True))
            loss_guard = DailyLossGuard(settings.get('max_daily_loss_pct', 0.0))
            stopped_out = {}  # symbol -> date of its last stop-loss (no re-entry that day)

            log(f'Monitoring stocks: {", ".join(stocks)}')
            strategy = make_strategy(settings, stocks)
            log(f'Strategy: {STRATEGIES.get(strategy.name, strategy.name)} (needs {strategy.lookback} prices)')
            if swing:
                log(f'Style: DAILY SWING | decides {lead.seconds // 60} min before the close')
                if strategy.name == 'sma':
                    log(f'  SMA: {sma_window} daily closes | buffer: {trading_buffer}')
            elif strategy.name == 'sma':
                log(f'Style: intraday | Trading buffer: {trading_buffer} | SMA window: {sma_window}')
            else:
                log('Style: intraday')
            log(
                f'Stop-loss: {settings.get("stop_loss_pct")} | Take-profit: {settings.get("take_profit_pct")} | '
                f'Daily loss limit: {settings.get("max_daily_loss_pct")} | PDT guard: {pdt_guard.enabled}'
            )

            # Warm up the SMA from prices saved before a restart (only recent ones,
            # so an old session's prices don't mix into today's average)
            startup = MarketClock.now()
            self.store.prune_prices(startup - dt.timedelta(days=7))
            for stock in [] if swing else stocks:
                recent = self.store.recent_prices(stock, strategy.history_cap, max_age_minutes=20, now=startup)
                if recent:
                    strategy.seed_history(stock, recent)
                    log(f'  {stock}: warmed up with {len(recent)} saved prices')

            iteration = 0
            traded_today = None  # date the market was last seen open (for the daily summary)
            decided_on = None  # swing: date of the last daily decision
            while not self.stop_event.is_set():
                market = clock.status()
                self.set(market=market)
                if market['open']:
                    traded_today = MarketClock.now().date()
                elif traded_today is not None:
                    self.send_daily_summary(traded_today)  # the market just closed
                    traded_today = None
                if not market['open']:
                    log(f'Market closed ({market["reason"]}). Next open: {market.get("next_open_label")}')
                    self._wait(60, step=10)  # re-check the clock each minute
                    continue

                if swing:
                    now = MarketClock.now()
                    decides_at = dt.datetime.fromisoformat(market['closes_at']) - lead
                    self.set(
                        swing={
                            'decides_at': decides_at.isoformat(timespec='minutes'),
                            'decided_today': decided_on == now.date(),
                        }
                    )
                    if decided_on == now.date() or now < decides_at:
                        self._wait(60, step=10)  # one decision a day, near the close
                        continue
                    decided_on = now.date()
                    self.set(swing={'decides_at': decides_at.isoformat(timespec='minutes'), 'decided_today': True})
                    log(f'Daily swing decision for {decided_on}')

                iteration += 1
                try:
                    if swing:
                        strategy = self._swing_strategy(settings, stocks, decided_on)
                    if not self._tick(
                        iteration, settings, stocks, strategy.lookback, strategy, pdt_guard, loss_guard, stopped_out
                    ):
                        break
                except Exception as e:
                    log(f'Error in iteration: {e}')
                    traceback.print_exc()
                    self.notifier.notify('error', '⚠️ Bot error', f'Error in iteration: {e}', priority='high')

                if swing:
                    log(f'Next swing decision: next trading day, {lead.seconds // 60} min before the close')
                    continue
                log(f'\nWaiting {check_interval} seconds...')
                self._wait(check_interval)
        except Exception as e:
            log(f'Bot error: {e}')
            traceback.print_exc()
            self.notifier.notify('error', '⚠️ Bot stopped by an error', f'Bot error: {e}', priority='urgent')
        finally:
            log('\n' + '=' * 60)
            log('TRADING BOT STOPPED')
            log('=' * 60)
            self.set(running=False)

    def _swing_strategy(self, settings, stocks, today):
        """
        The configured strategy, seeded with each stock's previous daily closes, so
        today's price (added by _tick) is judged the same way the backtester judges
        a daily bar.
        """
        strategy = make_strategy(settings, stocks)
        for stock in stocks:
            try:
                closes = [close for day, close in self.broker.daily_bars(stock, strategy.history_cap) if day < today]
            except Exception as e:
                self.log(f"  {stock}: couldn't load daily history ({e})")
                continue
            strategy.seed_history(stock, closes)
            if len(closes) < strategy.lookback - 1:
                self.log(f'  {stock}: only {len(closes)} daily closes, need {strategy.lookback - 1}: waiting')
        return strategy

    def send_daily_summary(self, day):
        """Trades, realized P/L and paper equity change for `day` (an Eastern-time date)."""
        try:
            start = dt.datetime.combine(day, dt.time(0, 0), tzinfo=ET)
            end = start + dt.timedelta(days=1)
            trades = [
                t
                for t in self.store.trades(limit=10_000, mode=self.mode, since=start)
                if dt.datetime.fromisoformat(t['ts']) < end
            ]
            curve = self.store.equity_curve(self.mode, since=start)
            curve = [row for row in curve if dt.datetime.fromisoformat(row['ts']) < end]
            equity = curve[-1]['equity'] if curve else None
            start_equity = curve[0]['equity'] if curve else None
            title, text = daily_summary_message(day, trades, equity, start_equity, mode=self.mode)
            self.notifier.notify('daily_summary', title, text, priority='low')
        except Exception as e:
            self.log(f'Daily summary failed: {e}')

    def _tick(self, iteration, settings, stocks, sma_window, strategy, pdt_guard, loss_guard, stopped_out):
        """One pass over every stock. Returns False if trading was halted."""
        log = self.log
        now_et = MarketClock.now()
        today = now_et.date()
        log(f'\n--- Iteration {iteration} at {now_et.strftime("%H:%M:%S")} ET ---')

        account = self.broker.account()
        cash, equity = account['cash'], account['equity']
        price_dict = self.broker.latest_prices(stocks)
        holdings = self.broker.holdings(stocks)
        log(f'Account cash: ${cash:,.2f} | Account equity: ${equity:,.2f}')

        # Paper portfolio: a paper BUY really "owns" the shares afterwards
        with self.paper_lock:
            if not self.paper.initialized:
                starting = float(settings.get('paper_starting_cash') or cash or 10_000)
                self.paper.start(starting, now_et)
                log(f'🧪 Paper portfolio started with ${starting:,.2f}')
            paper_equity = self.paper.equity(price_dict)
            paper_cash = self.paper.cash
        log(f'Paper cash: ${paper_cash:,.2f} | Paper equity: ${paper_equity:,.2f}')

        # Daily loss limit on the portfolio the bot is trading: halt until resumed
        tripped, loss_message = loss_guard.check(paper_equity, today)
        if tripped:
            self.halt(loss_message)
            return False

        signals, smas, ratios, triggers, decisions = {}, {}, {}, {}, {}
        for stock in stocks:
            if self.stop_event.is_set():  # halted or stopped during this pass: no more orders
                break
            try:
                price = price_dict[stock]
                log(f'\n{stock}: ${price:.2f}')
                if price <= 0:
                    continue
                self.store.record_price(now_et, stock, price)

                signal = strategy.get_trade_signal(stock, price)
                status = strategy.get_status(stock)
                signals[stock] = signal
                smas[stock] = status['sma']
                ratios[stock] = status['price_sma_ratio']
                triggers[stock] = {
                    'buy_below': status['buy_below'],
                    'sell_above': status['sell_above'],
                    'prices_collected': status['prices_collected'],
                    'needed': sma_window,
                    'indicator': status.get('indicator', ''),
                    'hint_buy': status.get('hint_buy', ''),
                    'hint_sell': status.get('hint_sell', ''),
                }
                log(f'  Signal: {signal}')

                with self.paper_lock:
                    held = self.paper.shares(stock)
                    avg_cost = self.paper.avg_cost(stock)
                    paper_cash = self.paper.cash
                decision = decide(
                    signal, price, held, avg_cost, paper_cash, settings, allow_buy=stopped_out.get(stock) != today
                )

                # PDT guard: don't let a same-day sell flag the account
                # (judged on the real account's equity, as Robinhood would)
                if decision.action == 'SELL':
                    allowed, pdt_message = pdt_guard.sell_allowed(stock, equity, today)
                    if not allowed:
                        log(f'  ⚠️ {pdt_message}')
                        decision.action, decision.reason = None, pdt_message

                decisions[stock] = decision.reason

                if decision.action == 'BUY':
                    try:
                        with self.paper_lock:
                            self.paper.buy(stock, decision.shares, decision.limit)
                    except InsufficientFunds as e:
                        log(f'  Skipped buy: {e}')
                        decisions[stock] = 'Not enough paper cash'
                        continue
                    log(f'🟢 BUY: {stock} - {decision.shares} shares @ ${decision.limit} ({decision.reason})')
                    self.add_trade_log(stock, 'BUY', decision.shares, decision.limit)
                    self.store.record_trade(
                        now_et, stock, 'BUY', decision.shares, decision.limit, decision.reason, self.mode
                    )
                    self.notifier.notify(
                        'trade',
                        *trade_message('BUY', stock, decision.shares, decision.limit, decision.reason, mode=self.mode),
                    )
                    pdt_guard.record_buy(stock, today)
                    self._save_pdt_state(pdt_guard)
                    # LIVE TRADING IS DISABLED (paper mode): see broker.buy_limit

                elif decision.action == 'SELL':
                    with self.paper_lock:
                        pnl, sold_avg = self.paper.sell(stock, decision.shares, decision.limit)
                    log(
                        f'🔴 SELL: {stock} - {decision.shares} shares @ ${decision.limit} '
                        f'({decision.reason}) P/L ${pnl:+,.2f}'
                    )
                    self.add_trade_log(stock, 'SELL', decision.shares, decision.limit)
                    self.store.record_trade(
                        now_et,
                        stock,
                        'SELL',
                        decision.shares,
                        decision.limit,
                        decision.reason,
                        self.mode,
                        pnl=pnl,
                        avg_cost=sold_avg,
                    )
                    self.notifier.notify(
                        'trade',
                        *trade_message(
                            'SELL', stock, decision.shares, decision.limit, decision.reason, pnl=pnl, mode=self.mode
                        ),
                    )
                    pdt_guard.record_sell(stock, today)
                    self._save_pdt_state(pdt_guard)
                    if decision.reason.startswith('Stop-loss'):
                        stopped_out[stock] = today
                    # LIVE TRADING IS DISABLED (paper mode): see broker.sell_limit

                elif held > 0:
                    log(f'  Holding {held} paper shares')

                if status.get('indicator'):
                    log(f'  {status["indicator"]}')
            except Exception as e:
                log(f'Error processing {stock}: {e}')

        # Equity snapshot (the store keeps at most one a minute) and dashboard state
        with self.paper_lock:
            paper_summary = self.paper.summary(price_dict)
        self.store.record_equity(now_et, paper_summary['equity'], paper_summary['cash'], self.mode)

        self.update(
            holdings=holdings,
            prices=price_dict,
            signals=signals,
            sma_values=smas,
            ratios=ratios,
            cash=cash,
            equity=equity,
        )
        self.set(
            triggers=triggers,
            decisions=decisions,
            paper=paper_summary,
            pdt={
                'day_trades_in_window': pdt_guard.day_trades_in_window(today),
                'limit': 3,
                'applies': pdt_guard.enabled and equity < 25_000,
            },
            last_tick=now_et.isoformat(timespec='seconds'),
        )
        strategy.increment_runtime()
        return True
