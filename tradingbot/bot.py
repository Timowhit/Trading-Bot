"""
The trading bot: a background thread that checks prices on an interval and
trades the paper portfolio, or the real account once the user has chosen it.

BotRunner owns the thread, the stop flag and the live state the dashboard
shows. The web app creates one runner and calls start/stop/halt/snapshot;
nothing here imports Flask.
"""

import copy
import datetime as dt
import logging
import threading
import time
from dataclasses import dataclass, field

from .day_state import DayState
from .engine import decide, wants_more
from .execution import LIVE_BOOK_KEY, LiveExecutor, OrderNotPlaced, PaperExecutor
from .fall_state import FallState
from .market_clock import ET, MarketClock
from .notify import NullNotifier, daily_summary_message, trade_message
from .paper import PaperPortfolio
from .paper_check import day_record
from .preferences import drawdown_limit, preferences_from
from .risk import SIMILAR_WINDOW_DAYS, DailyLossGuard, PDTGuard, buy_room
from .settings import (
    is_swing,
    make_market_clock,
    paper_only_problem,
    stocks_from,
    strategy_params,
    style_name,
    trading_mode,
    trading_settings,
)
from .strategy import STRATEGIES, make_strategy

log = logging.getLogger(__name__)

HISTORY_RETRY = dt.timedelta(minutes=10)  # wait before asking again for a stock's missing daily prices
MAX_FAILED_CHECKS = 5  # in a row, before the bot stops and its connection is checked again
NO_ORDER_CONNECTION = 'Trading your real account is not available yet: no approved order connection is set up.'


class ConnectionLost(RuntimeError):
    """Checks keep failing: stop, so the supervisor can start over with a verified login."""


@dataclass
class Session:
    """Everything one run of a strategy needs. A settings change ends it and starts a new one."""

    settings: dict
    stocks: list  # symbols the user chose
    watched: list  # those, plus anything the bot still holds
    strategy: object
    executor: object
    day: DayState
    clock: object
    loss_guard: DailyLossGuard
    fall_limit: float  # largest fall the owner accepts, 0.2 = 20%
    settings_ok: bool = True  # False while the settings file can't be read
    iteration: int = 0
    closes: dict = field(default_factory=dict)  # symbol -> (day fetched, retry after, [(date, close)])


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
        'active_preset': None,
    }


class BotRunner:
    """
    Args:
        broker: account/price source (tradingbot.broker.RobinhoodBroker or a fake)
        settings: tradingbot.settings.SettingsFile
        store: tradingbot.storage.Store
        paper: tradingbot.paper.PaperPortfolio
        paper_lock: lock guarding `paper` and `live` (the web app shares it)
        login_check: callable returning None when the broker is ready, else an error message
        clock_factory: settings -> market clock (tests swap in a fake)
        notifier: tradingbot.notify.Notifier (trades, halts, errors, daily summary)
        on_connection_lost: called when checks keep failing, so the login is verified again
        order_connection: tradingbot.execution.OrderConnection for real orders; None = only paper is possible
        sleep: injectable for tests
    """

    def __init__(
        self,
        broker,
        settings,
        store,
        paper,
        paper_lock,
        login_check,
        clock_factory=make_market_clock,
        sleep=time.sleep,
        notifier=None,
        on_connection_lost=lambda: None,
        order_connection=None,
    ):
        self.broker = broker
        self.settings = settings
        self.store = store
        self.paper = paper
        self.live = PaperPortfolio(store, key=LIVE_BOOK_KEY)  # what the bot bought in the real account
        self.paper_lock = paper_lock
        self.login_check = login_check
        self.on_connection_lost = on_connection_lost
        self.order_connection = order_connection
        self.clock_factory = clock_factory
        self.sleep = sleep
        self.notifier = notifier or NullNotifier()

        self.reported_login_error = None
        self.state = initial_state()
        self.lock = threading.Lock()  # guards self.state
        self.fall_lock = threading.Lock()  # guards what FallState saves
        self.stop_event = threading.Event()
        self.halt_pressed = None  # the last halt since this program started; only resume() clears it
        self.thread = None
        self.clearing_orders = False  # clear_open_orders() is at work, so the loop must not start
        self.reported_open_orders = False  # the owner knows an order could not be cancelled yet

    # ---------------- control ----------------
    @property
    def mode(self):
        """'PAPER' or 'LIVE'. If the settings can't be read, paper."""
        try:
            return trading_mode(self.settings.load())
        except Exception:
            return 'PAPER'

    @property
    def book(self):
        """The portfolio of the active mode."""
        return self.live if self.mode == 'LIVE' else self.paper

    def record_event(self, kind, detail=''):
        """Add to the activity record. A failure is only logged: a halt must still be announced."""
        try:
            self._record_or_fail(kind, detail)
        except Exception as e:
            log.warning(f'Could not record "{kind}" in the activity log: {e}')

    def _record_or_fail(self, kind, detail=''):
        self.store.record_event(MarketClock.now(), kind, detail)

    def order_problem(self):
        """Why no real order can be sent now, or None."""
        return NO_ORDER_CONNECTION if self.order_connection is None else self.order_connection.problem()

    def live_problem(self, settings):
        """Why the real account can't be traded yet, or None."""
        problem = self.order_problem()
        if problem:
            return problem
        if not self.live.initialized or self.live.starting_cash <= 0:
            return 'Set how much real money the bot may use before trading your real account.'
        if not settings.get('max_daily_loss_pct'):
            return 'Set a daily loss limit in Settings before trading your real account.'
        return paper_only_problem(settings)

    @property
    def running(self):
        with self.lock:
            return self.state['running']

    def start(self):
        """Start the loop in a background thread. Returns (started, message)."""
        with self.lock:  # check-and-set under one lock so two callers can't both start it
            if self.state['running']:
                return False, 'Bot is already running'
            if self.clearing_orders:
                return False, 'The bot is still cancelling its open real orders. Try again in a moment.'
            self.state['running'] = True
        # Clear the stop flag before reading the halt: one pressed from here on sets it again
        self.stop_event.clear()
        try:
            settings = self.settings.load()
        except ValueError as e:
            # Defaults would drop a halt and the owner's risk limits, so don't trade on them
            log.error(f'Settings file is unreadable: {e}')
            self.set(running=False)
            return False, "The settings file can't be read, so the bot was not started. Fix or restore it first."
        halted = self.halted(settings)
        problem = None
        if halted:
            problem = f'Trading is halted: {halted.get("reason")}. Resume it from the dashboard first.'
        elif trading_mode(settings) == 'LIVE':
            problem = self.live_problem(settings)
        if problem:
            self.set(running=False)
            return False, problem
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()
        return True, 'Bot started'

    def stop(self):
        """Ask the loop to stop after its current step. Returns (sent, message)."""
        if not self.running:
            return False, 'Bot is not running'
        self.stop_event.set()
        return True, 'Stop signal sent'

    def halted(self, settings):
        """
        {'at', 'reason'} of the halt in force, plus 'unsaved' when it is not on disk, or None. A halt
        counts from the moment it is pressed, so a start at the same time, or a settings file that
        can't be saved, doesn't undo it.
        """
        return settings.get('trading_halted') or self.halt_pressed

    def halt(self, reason):
        """
        Kill switch: stop the bot and keep it stopped (even across restarts) until resumed.
        Raises when the settings can't be saved: trading is stopped, but only until the program restarts.
        """
        # Both before saving, and in this order: start() clears the stop flag and then looks for a halt
        self.halt_pressed = {'at': dt.datetime.now().isoformat(timespec='seconds'), 'reason': reason}
        self.stop_event.set()
        not_saved = None
        try:
            self.settings.update(trading_halted=self.halt_pressed, automation_enabled=False)
        except Exception as e:
            not_saved = e
            self.halt_pressed = {**self.halt_pressed, 'unsaved': True}
            log.error(f'The halt could not be saved, so it ends if the program restarts: {e}')
        self.record_event('halt', reason)
        log.warning(f'Trading halted: {reason}')
        lasts = 'The bot stays stopped until you press Resume on the dashboard.'
        if not_saved:
            lasts = 'The halt could not be saved: the bot is stopped, but may trade again if the program restarts.'
        self.notifier.notify('halt', '🛑 Trading halted', f'{reason}\n{lasts}', priority='urgent')
        if not_saved:
            raise not_saved

    def resume(self):
        """Clear a halt. The daily loss limit counts again from here, or it would halt at once."""
        for mode in ('PAPER', 'LIVE'):
            DayState(self.store, mode).forget_equity()
        self.settings.update(trading_halted=None)
        self.halt_pressed = None
        self.record_event('resume')

    # ---------------- largest fall the owner accepts ----------------
    def _fall_state(self, mode):
        return FallState(self.store, mode, self.live if mode == 'LIVE' else self.paper)

    def buying_paused(self):
        """{'at', 'reason'} while new buys are paused in the account being traded, or None."""
        with self.fall_lock:
            return self._fall_state(self.mode).paused

    def resume_buying(self):
        """The owner lets the bot buy again after a fall. A halt stays. Returns False if nothing was paused."""
        with self.fall_lock:
            resumed = self._fall_state(self.mode).resume()
        if resumed:
            self.record_event('resume_buys')
        return resumed

    def _check_fall(self, run, equity, now):
        """Pause new buys once the portfolio is as far below its highest value as the owner accepts."""
        with self.fall_lock:
            paused, started = self._fall_state(run.executor.mode).check(equity, run.fall_limit, now)
        if started:
            log.warning(f'New buys are paused: {paused["reason"]}')
            self.record_event('pause_buys', paused['reason'])
            self.notifier.notify(
                'halt',
                '⏸️ New buys paused',
                f'{paused["reason"]}\nThe bot keeps what it holds, still follows its sell rules, and buys nothing new '
                'until you press Resume buying on the dashboard.',
                priority='urgent',
            )
        return paused

    # ---------------- orders left open ----------------
    def clear_open_orders(self):
        """
        Cancel the real orders the bot left open when it died or lost Robinhood, and book what filled.
        Sends no order, so it works during a halt and in every trading mode. Does nothing while the bot
        runs, which looks after its own orders; start() is refused meanwhile, or a fill could be booked
        twice. Returns False while an order is still open or unaccounted for: call it again later.
        """
        with self.lock:  # the same check-and-set as start()
            if self.state['running'] or self.clearing_orders:
                return True
            self.clearing_orders = True
        try:
            with self.paper_lock:
                found = [dict(order) for order in self.live.orders]
            if not found:
                self.reported_open_orders = False
                return True
            problem = self.order_problem()
            if not problem:
                executor = self._make_executor('LIVE', self._leftover_recorder())
                executor.is_live = lambda: False  # whatever the settings say, this one only cancels
                self._report_fills(executor.close(MarketClock.now()), 'LIVE')
            with self.paper_lock:
                left = [dict(order) for order in self.live.orders]
            self._report_open_orders(found, left, problem)
            return not left
        finally:
            with self.lock:
                self.clearing_orders = False

    def _leftover_recorder(self):
        try:
            settings = self.settings.load()
        except Exception as e:
            log.warning(f"The settings can't be read, so open orders are cancelled without them: {e}")
            settings = {}  # only decides how a fill is remembered, with the day-trade guard on
        return self._risk_recorder(settings, self.clock_factory(settings), 'LIVE')

    def _report_open_orders(self, found, left, problem):
        """Tell the owner once that orders could not be cancelled, and once that none are open any more."""

        def names(orders):
            return ', '.join(f'{o["side"]} {o["shares"]:g} {o["symbol"]}' for o in orders)

        if not left:
            self.reported_open_orders = False
            message = f'No real order is open any more. Left open when the bot stopped: {names(found)}.'
            log.info(message)
            self.notifier.notify('error', 'No real orders left open', message, priority='high')
        elif not self.reported_open_orders:
            self.reported_open_orders = True
            message = (
                f'The bot is not running, but these real orders may still be open and could fill: {names(left)}. '
                'It keeps trying to cancel them. To be sure, check them in the Robinhood app.'
            )
            if problem:
                message += f' Reason: {problem}'
            log.error(message)
            self.notifier.notify('error', '⚠️ Real orders may still be open', message, priority='urgent')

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

    def _pdt_guard(self, settings, clock, mode):
        """
        The day trades saved so far. Read each time, so a trade that is undone is not counted.
        Paper day trades must not count against the real account, or the reverse.
        """
        saved = self.store.get_json(f'pdt:{mode}')
        if saved is None and mode == 'PAPER':
            saved = settings.get('pdt_state')  # where they were kept before 2026-12-25
        return PDTGuard(clock, saved, enabled=settings.get('pdt_guard', True))

    def _risk_recorder(self, settings, clock, mode):
        """What the risk rules must remember about a fill, saved in the same transaction as the trade."""

        def on_fill(fill, now):
            today = now.date()
            guard = self._pdt_guard(settings, clock, mode)
            if fill.side == 'BUY':
                guard.record_buy(fill.symbol, today)
            else:
                guard.record_sell(fill.symbol, today, fill.sold_on)
                # Buying back at once what the owner just sold would undo their decision
                if fill.reason.startswith('Stop-loss') or fill.sold_on:
                    DayState(self.store, mode).add_stopped_out(fill.symbol, today)
            self.store.set_json(f'pdt:{mode}', guard.to_state())

        return on_fill

    def _wait(self, seconds, step=1):
        """Sleep in small steps so a stop request is noticed quickly."""
        for _ in range(int(seconds // step)):
            if self.stop_event.is_set():
                break
            self.sleep(step)

    # ---------------- the loop ----------------
    def run(self):
        """Check the login, then trade until stopped, starting a new session whenever the settings change."""
        log.info('Bot starting')
        try:
            error = self.login_check()
            if error:
                log.error(f'The bot could not start: {error}')
                self.set(error=error)
                if error != self.reported_login_error:  # told once, not at every automatic retry
                    self.record_event('problem', error)
                    self.notifier.notify('error', '⚠️ Bot could not start', error, priority='high')
                self.reported_login_error = error
                return
            log.info('Login verified')
            self.reported_login_error = None
            self.set(error=None)
            while self._run_session():
                log.info('Settings changed: reloading the strategy')
        except ConnectionLost as e:
            log.error(f'Lost the connection: {e}')
            self.set(error=str(e))
            self.notifier.notify('error', '⚠️ Bot lost its connection', str(e), priority='high')
            self.on_connection_lost()
        except Exception as e:
            log.exception(f'The bot stopped because of an error: {e}')
            self.set(error='The bot stopped because of an error. See the server log for details.')
            self.notifier.notify('error', '⚠️ Bot stopped by an error', f'Bot error: {e}', priority='urgent')
        finally:
            log.info('Bot stopped')
            self.set(running=False)

    def _make_executor(self, mode, on_fill):
        if mode == 'PAPER':
            return PaperExecutor(self.paper, self.paper_lock, on_fill)

        def on_problem(message):
            log.warning(message)
            self.notifier.notify('error', '⚠️ Order problem', message, priority='high')

        def is_live():
            self._check_not_stopped()  # again: comparing quotes and holdings took a while
            return trading_mode(self.settings.load()) == 'LIVE'

        return LiveExecutor(
            self.broker,
            self.order_connection,
            is_live,
            self.live,
            self.paper_lock,
            on_problem=on_problem,
            on_event=self._record_or_fail,  # no real order without its record
            on_fill=on_fill,
        )

    def _check_not_stopped(self):
        """The kill switch or Stop may have been pressed while the bot waited for an answer."""
        if self.stop_event.is_set():
            raise OrderNotPlaced('The bot was stopped before the order was placed')

    def _new_session(self, settings, clock):
        mode = trading_mode(settings)
        problem = self.live_problem(settings) if mode == 'LIVE' else None
        if problem:  # the settings file was edited by hand while the bot ran
            raise RuntimeError(problem)
        stocks = stocks_from(settings)
        executor = self._make_executor(mode, self._risk_recorder(settings, clock, mode))
        with self.paper_lock:
            still_held = set(executor.book.positions) | {o['symbol'] for o in executor.book.orders}
        watched = stocks + sorted(still_held - set(stocks))
        day = DayState(self.store, mode)
        return Session(
            settings=settings,
            stocks=stocks,
            watched=watched,
            strategy=make_strategy(settings, watched),
            executor=executor,
            day=day,
            clock=clock,
            loss_guard=DailyLossGuard(settings.get('max_daily_loss_pct', 0.0), day.date, day.start_equity),
            fall_limit=drawdown_limit(preferences_from(settings)),
        )

    def _describe(self, run):
        settings, strategy = run.settings, run.strategy
        style = style_name(settings).lower()
        summary = f'{STRATEGIES.get(strategy.name, strategy.name)}, {style}, {run.executor.mode.lower()} account'
        log.info(f'Monitoring stocks: {", ".join(run.watched)}')
        log.info(f'Strategy: {summary} (needs {strategy.lookback} prices)')
        if strategy.name == 'sma':
            window, buffer = strategy_params(settings)
            log.info(f'SMA window: {window} | buffer: {buffer}')
        log.info(
            f'Stop-loss: {settings.get("stop_loss_pct")} | Take-profit: {settings.get("take_profit_pct")} | '
            f'Most invested: {settings.get("max_invested_pct")} | Moving together: {settings.get("max_similar_pct")} | '
            f'Daily loss limit: {settings.get("max_daily_loss_pct")} | PDT guard: {settings.get("pdt_guard", True)}'
        )
        self.record_event('start', summary)

    def _run_session(self):
        """Trade with the current settings. Returns True to reload them, False when the bot should stop."""
        settings = self.settings.load()
        if self.halted(settings):
            return False
        clock = self.clock_factory(settings)
        run = self._new_session(settings, clock)
        self._describe(run)

        # Warm up from prices saved before a restart (only recent ones, so an old
        # session's prices don't mix into today's average)
        startup = MarketClock.now()
        self.store.prune_prices(startup - dt.timedelta(days=7))
        for stock in [] if is_swing(settings) else run.watched:
            recent = self.store.recent_prices(stock, run.strategy.history_cap, max_age_minutes=20, now=startup)
            if recent:
                run.strategy.seed_history(stock, recent)
                log.info(f'{stock}: warmed up with {len(recent)} saved prices')
        why = 'Because of an error'
        try:
            reload = self._loop(run, clock)
            why = 'To start again with the changed settings' if reload else ''
            return reload
        except ConnectionLost:
            why = 'Lost the connection to Robinhood'
            raise
        finally:
            now = MarketClock.now()
            self._report_fills(run.executor.close(now), run.executor.mode)
            self.record_event('stop', why)

    def _settings_changed(self, run):
        """'halted', 'changed' or None. Remembers when the file can't be read."""
        try:
            latest = self.settings.load()
        except Exception as e:
            if run.settings_ok:
                message = f"The settings can't be read, so no new positions are opened: {e}"
                log.warning(message)
                self.notifier.notify('error', '⚠️ Settings problem', message, priority='high')
            run.settings_ok = False
            return None
        run.settings_ok = True
        run.fall_limit = drawdown_limit(preferences_from(latest))  # preferences don't restart the strategy
        if self.halted(latest):
            return 'halted'
        return 'changed' if trading_settings(latest) != trading_settings(run.settings) else None

    def _loop(self, run, clock):
        """
        Repeat until stopped: settings unchanged? -> fills of open orders -> market open? ->
        prices -> daily loss check -> largest-fall check -> signal per stock -> decision (stop-loss, take-profit,
        PDT, cooldown) -> order -> dashboard state -> wait
        """
        settings = run.settings
        swing = is_swing(settings)
        check_interval = int(settings.get('check_interval', 30))
        lead = dt.timedelta(minutes=int(settings.get('swing_decision_lead_minutes', 15)))
        failures = 0
        said_closed = None
        traded_today = None  # date the market was last seen open (for the daily summary)
        while not self.stop_event.is_set():
            change = self._settings_changed(run)
            if change:
                return change == 'changed'
            now = MarketClock.now()
            self._report_fills(run.executor.settle(now), run.executor.mode)

            market = clock.status()
            self.set(market=market)
            if market['open']:
                traded_today = now.date()
            else:
                if traded_today is not None:
                    self.send_daily_summary(traded_today, run.executor.mode)  # the market just closed
                    traded_today = None
                closed = f'Market closed ({market["reason"]}). Next open: {market.get("next_open_label")}'
                if closed != said_closed:  # once, not every minute of the night
                    log.info(closed)
                    said_closed = closed
                self._wait(60, step=10)  # re-check the clock each minute
                continue

            if swing:
                decides_at = dt.datetime.fromisoformat(market['closes_at']) - lead
                decided = run.day.swing_decided(now.date())
                self.set(swing={'decides_at': decides_at.isoformat(timespec='minutes'), 'decided_today': decided})
                if decided or now < decides_at:
                    self._wait(60, step=10)  # one decision a day, near the close
                    continue
                log.info(f'Daily swing decision for {now.date()}')

            run.iteration += 1
            try:
                if swing:
                    before = self._paper_book(run)
                    run.strategy = self._swing_strategy(settings, run.watched, now.date())
                if not self._tick(run):
                    return False
                failures = 0
                if swing:
                    self._record_paper_day(run, before, now.date())
                    run.day.set_swing_decided(now.date())  # only now: a failed try is repeated in a minute
                    self.set(swing={'decides_at': decides_at.isoformat(timespec='minutes'), 'decided_today': True})
                    log.info(f'Next swing decision: next trading day, {lead.seconds // 60} min before the close')
                    continue
            except Exception as e:
                failures += 1
                log.exception(f'A price check failed: {e}')
                self.notifier.notify('error', '⚠️ Bot error', f'Error in iteration: {e}', priority='high')
                if failures >= MAX_FAILED_CHECKS:
                    raise ConnectionLost(f'{failures} checks in a row failed; reconnecting to Robinhood') from e

            log.debug(f'Waiting {60 if swing else check_interval} seconds...')
            self._wait(*((60, 10) if swing else (check_interval,)))
        return False

    def _paper_book(self, run):
        """The paper book before a daily decision, or None when a real account is traded."""
        if run.executor.mode != 'PAPER':
            return None
        with self.paper_lock:
            return copy.deepcopy({'cash': run.executor.book.cash, 'positions': run.executor.book.positions})

    def _record_paper_day(self, run, before, today):
        """
        Save what today's paper decision was based on, for the comparison with a backtest. A failure
        is only logged: the decision has been made, and repeating it could trade twice.
        """
        if before is None:
            return
        try:
            with self.paper_lock:
                if not before['cash'] and not before['positions']:  # the first check ever started the book
                    before['cash'] = run.executor.book.starting_cash
            state = self.snapshot()
            record = day_record(run.settings, run.stocks, before, state['prices'], state['decisions'])
            self.store.record_paper_day(today, record)
        except Exception as e:
            log.warning(f"Today's paper decision could not be saved for the comparison with a backtest: {e}")

    def _swing_strategy(self, settings, stocks, today):
        """
        The configured strategy, seeded with each stock's previous daily closes, so
        today's price (added by _tick) is judged the same way the backtester judges
        a daily bar.
        """
        strategy = make_strategy(settings, stocks)
        failed = 0
        for stock in stocks:
            try:
                closes = [close for day, close in self.broker.daily_bars(stock, strategy.history_cap) if day < today]
            except Exception as e:
                log.warning(f"{stock}: couldn't load daily history ({e})")
                failed += 1
                continue
            strategy.seed_history(stock, closes)
            if len(closes) < strategy.lookback - 1:
                log.warning(f'{stock}: only {len(closes)} daily closes, need {strategy.lookback - 1}: waiting')
        if failed == len(stocks):
            raise RuntimeError('No daily history could be loaded')  # tried again in a minute
        return strategy

    def send_daily_summary(self, day, mode='PAPER'):
        """Trades, realized P/L and paper equity change for `day` (an Eastern-time date)."""
        try:
            start = dt.datetime.combine(day, dt.time(0, 0), tzinfo=ET)
            end = start + dt.timedelta(days=1)
            trades = [
                t
                for t in self.store.trades(limit=10_000, mode=mode, since=start)
                if dt.datetime.fromisoformat(t['ts']) < end
            ]
            curve = self.store.equity_curve(mode, since=start)
            curve = [row for row in curve if dt.datetime.fromisoformat(row['ts']) < end]
            equity = curve[-1]['equity'] if curve else None
            start_equity = curve[0]['equity'] if curve else None
            title, text = daily_summary_message(day, trades, equity, start_equity, mode=mode)
            self.notifier.notify('daily_summary', title, text, priority='low')
        except Exception as e:
            log.warning(f'Daily summary failed: {e}')

    def _report_fills(self, fills, mode):
        """Dashboard log and notification for fills. The executor has already saved them."""
        for fill in fills:
            result = '' if fill.pnl is None else f' P/L ${fill.pnl:+,.2f}'
            log.info(f'{mode} {fill.side} {fill.shares:g} {fill.symbol} @ ${fill.price} ({fill.reason}){result}')
            self.add_trade_log(fill.symbol, fill.side, fill.shares, fill.price)
            self.notifier.notify(
                'trade',
                *trade_message(fill.side, fill.symbol, fill.shares, fill.price, fill.reason, pnl=fill.pnl, mode=mode),
            )

    def _value_prices(self, book, prices):
        """
        (prices to value the book at, held symbols without a current quote). The last saved price
        stands in for a missing one: the average cost would hide a loss from the daily limit.
        """
        with self.paper_lock:
            missing = [symbol for symbol in book.positions if not prices.get(symbol)]
        return {**prices, **self.store.last_prices(missing)}, missing

    def _daily_closes(self, run, symbols, now):
        """
        {symbol: [(date, close)]} up to yesterday, fetched once a day. Empty for a stock whose
        history can't be loaded: buy_room() then counts it as moving with everything else.
        """
        today = now.date()
        for symbol in symbols:
            day, retry_after, bars = run.closes.get(symbol, (None, None, []))
            if day == today and (bars or now < retry_after):
                continue
            try:
                bars = [bar for bar in self.broker.daily_bars(symbol, SIMILAR_WINDOW_DAYS + 1) if bar[0] < today]
            except Exception as e:
                log.warning(f"{symbol}: couldn't load daily history ({e})")
                bars = []
            run.closes[symbol] = (today, now + HISTORY_RETRY, bars)
        return {symbol: run.closes[symbol][2] for symbol in symbols}

    def _buy_room(self, run, symbol, equity, prices, now):
        """What the investment limits leave for a new position, open real buy orders included."""
        book = run.executor.book
        with self.paper_lock:
            invested = {s: p['shares'] * (prices.get(s) or p['avg_cost']) for s, p in book.positions.items()}
            for order in book.orders:
                if order['side'] == 'BUY':
                    waiting = (order['shares'] - order['filled']) * order['limit']
                    invested[order['symbol']] = invested.get(order['symbol'], 0) + waiting
        closes = self._daily_closes(run, [symbol, *invested], now) if invested else {}
        return buy_room(symbol, equity, invested, closes, run.settings)

    def _tick(self, run):
        """One pass over every stock. Returns False if trading was halted."""
        settings, strategy, executor, book = run.settings, run.strategy, run.executor, run.executor.book
        now_et = MarketClock.now()
        today = now_et.date()
        log.debug(f'Price check {run.iteration}')

        # A real order connection may trade in an account of its own
        account = self.order_connection.balances() if run.executor.mode == 'LIVE' else self.broker.account()
        cash, equity = account['cash'], account['equity']
        price_dict = self.broker.latest_prices(run.watched)
        holdings = self.broker.holdings(run.watched)
        log.debug(f'Account cash: ${cash:,.2f} | Account equity: ${equity:,.2f}')

        with self.paper_lock:
            if not book.initialized:  # only paper: a live bot doesn't start without its limit
                starting = float(settings.get('paper_starting_cash') or cash or 10_000)
                book.start(starting, now_et)
                log.info(f'Paper portfolio started with ${starting:,.2f}')
        executor.begin(cash)
        self._report_fills(executor.reconcile(now_et), executor.mode)
        value_prices, unpriced = self._value_prices(book, price_dict)
        with self.paper_lock:
            book_equity, book_cash = book.equity(value_prices), book.cash
        log.debug(
            f'{executor.mode.title()} cash: ${book_cash:,.2f} | {executor.mode.title()} equity: ${book_equity:,.2f}'
        )

        # Daily loss limit on the portfolio the bot is trading: halt until resumed
        tripped, loss_message = run.loss_guard.check(book_equity, today)
        run.day.save_equity(run.loss_guard.day, run.loss_guard.start_equity)
        if tripped:
            self.halt(loss_message)
            return False

        paused = self._check_fall(run, book_equity, now_et)
        no_new_positions = None
        if paused:
            no_new_positions = f'New buys are paused: {paused["reason"]}'
        elif not run.settings_ok:
            no_new_positions = "No new positions: the settings can't be read"
        elif unpriced:
            no_new_positions = f'No new positions: no current price for {", ".join(unpriced)}'

        signals, smas, ratios, triggers, decisions = {}, {}, {}, {}, {}
        for stock in run.watched:
            if self.stop_event.is_set():
                break  # the kill switch takes effect between orders
            try:
                price = price_dict[stock]
                log.debug(f'{stock}: ${price:.2f}')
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
                    'needed': strategy.lookback,
                    'indicator': status.get('indicator', ''),
                    'hint_buy': status.get('hint_buy', ''),
                    'hint_sell': status.get('hint_sell', ''),
                }
                log.debug(f'{stock}: signal {signal}')

                with self.paper_lock:
                    held = book.shares(stock)
                    avg_cost = book.avg_cost(stock)
                    # Never more of a stock that is off the list
                    full = book.full_shares(stock) if stock in run.stocks else held
                if held <= 0 and stock not in run.stocks:
                    decisions[stock] = 'No longer on your list'
                    continue
                waiting = executor.blocked(stock, now_et)
                if waiting:
                    log.debug(f'{stock}: {waiting}')
                    decisions[stock] = waiting
                    continue
                buying = signal == 'BUY' and (held <= 0 or wants_more(held, full, settings))
                room = self._buy_room(run, stock, book_equity, value_prices, now_et) if buying else None
                decision = decide(
                    signal,
                    price,
                    held,
                    avg_cost,
                    executor.available_cash(),
                    settings,
                    allow_buy=not run.day.was_stopped_out(stock, today),
                    room=room,
                    full_shares=full,
                )
                if decision.action == 'BUY' and no_new_positions:
                    decision.action, decision.reason = None, no_new_positions

                # PDT guard: don't let a same-day sell flag the account
                # (judged on the real account's equity, as Robinhood would)
                if decision.action == 'SELL':
                    guard = self._pdt_guard(settings, run.clock, executor.mode)
                    allowed, pdt_message = guard.sell_allowed(stock, equity, today)
                    if not allowed:
                        log.warning(f'{stock}: {pdt_message}')
                        decision.action, decision.reason = None, pdt_message

                decisions[stock] = decision.reason
                if decision.action:
                    place = executor.buy if decision.action == 'BUY' else executor.sell
                    try:
                        self._check_not_stopped()
                        fills = place(stock, decision.shares, decision.limit, decision.reason, now_et)
                    except OrderNotPlaced as e:
                        log.warning(f'{stock}: {decision.action} skipped: {e}')
                        decisions[stock] = str(e)
                        continue
                    self._report_fills(fills, executor.mode)
                elif held > 0:
                    log.debug(f'{stock}: holding {held:g} shares')

                if status.get('indicator'):
                    log.debug(f'{stock}: {status["indicator"]}')
            except Exception as e:
                log.warning(f'{stock} could not be checked: {e!r}')

        # Equity snapshot (the store keeps at most one a minute) and dashboard state
        with self.paper_lock:
            summary = book.summary(value_prices)
        self.store.record_equity(now_et, summary['equity'], summary['cash'], executor.mode)

        self.update(
            holdings=holdings,
            prices=price_dict,
            signals=signals,
            sma_values=smas,
            ratios=ratios,
            cash=cash,
            equity=equity,
        )
        guard = self._pdt_guard(settings, run.clock, executor.mode)
        self.set(
            triggers=triggers,
            decisions=decisions,
            pdt={
                'day_trades_in_window': guard.day_trades_in_window(today),
                'limit': 3,
                'applies': guard.enabled and equity < 25_000,
            },
            last_tick=now_et.isoformat(timespec='seconds'),
        )
        strategy.increment_runtime()
        return True
