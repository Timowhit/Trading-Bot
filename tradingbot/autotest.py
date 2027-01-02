"""
Continuous backtesting: a background thread that re-tests the user's strategy and the
alternatives for their preferences (optimizer.py) after every trading day, and again
whenever the stocks, strategy, risk rules or preferences change.

Tests run daily, but the answer only counts once per `decide_every` preference (a quarter by default).

Each run is saved in the database. On paper money a recommended strategy is used right away
(the `auto_apply_backtest` setting); on a real account, or when it would end
intraday trading or a style meant for holding longer, it waits for the user to apply it.
"""

import datetime as dt
import hashlib
import json
import logging
import threading

from .market_clock import MarketClock
from .notify import NullNotifier
from .optimizer import STRATEGY_KEYS, TEST_DAYS, TRADING_DAYS_PER_YEAR, Cancelled, evaluate
from .preferences import DECISION_PERIODS, preferences_from
from .settings import default_settings, stocks_from, validate_risk_settings
from .strategy import DAILY_STRATEGIES

log = logging.getLogger(__name__)

HISTORY_DAYS = 5 * TRADING_DAYS_PER_YEAR  # the most Robinhood gives for daily bars
CHECK_SECONDS = 300  # how often to look for a new day or changed settings
RETRY_SECONDS = 1800  # wait after a failed run
CLOSE_SETTLE = dt.timedelta(minutes=30)  # daily closes are final a little after the bell
METHOD_VERSION = 6  # raise when optimizer.py or backtest.py changes its results, so saved runs are redone


def settings_hash(settings):
    """Identifies everything in the settings that a run depends on."""
    settings = {**default_settings(), **settings}
    relevant = {
        'version': METHOD_VERSION,
        'stocks': stocks_from(settings),
        'preferences': preferences_from(settings),
        **{key: settings.get(key) for key in STRATEGY_KEYS},
    }
    if not relevant['fractional_shares']:
        del relevant['fractional_shares']  # off is how every earlier run was made, so those stay valid
    return hashlib.sha256(json.dumps(relevant, sort_keys=True).encode()).hexdigest()[:16]


def last_finished_day(clock, now):
    """The newest trading day whose close is final."""
    today = now.date()
    session = clock.session(today)
    if session and now < session[1] + CLOSE_SETTLE:
        today -= dt.timedelta(days=1)
    return clock.trading_days_back(today, 1)[0]


DECIDED_KEY = 'backtest_decided'  # the last day a test's answer counted


def next_decision(store, prefs):
    """The first day whose test may change the strategy again, as a date. None = the next test may."""
    decided = store.get_json(DECIDED_KEY)
    if not decided:
        return None
    return dt.date.fromisoformat(decided) + dt.timedelta(days=DECISION_PERIODS[prefs['decide_every']][1])


def apply_recommendation(settings_file, store, run, automatic=False):
    """
    Write a saved run's recommendation into the settings, and note that on the run.

    Returns:
        None when applied, else why not, written for the user
    """
    recommendation = run.get('recommendation')
    if run.get('verdict') != 'switch' or not recommendation:
        return 'This test did not recommend a change.'
    settings = settings_file.load()
    if settings_hash(settings) != run.get('settings_hash'):
        return 'Your settings changed after this test. Wait for the new test, then try again.'
    changes = recommendation['changes']
    error = validate_risk_settings({**settings, **changes})
    if error:
        return error
    settings_file.update(
        'Switched by the automatic backtest' if automatic else 'Applied from the Strategy page',
        **changes,
        preset_applied=None,  # the setup no longer matches a preset
        strategy_source='backtest',
        strategy_applied_at=dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
    )
    store.mark_backtest_applied(run['id'], MarketClock.now(), automatic)
    store.set_json(DECIDED_KEY, run['tested_through'])
    return None


class PricesUnavailable(Exception):
    """No prices to test with; the message is written for the user."""


class StrategyTester:
    """
    Args:
        broker: needs daily_bars(symbol, days) -> [(date, close)]
        settings: tradingbot.settings.SettingsFile
        store: tradingbot.storage.Store
        login_check: callable returning None when the broker is ready, else an error message
        notifier: tradingbot.notify.Notifier
        now: injectable for tests
        also: other daily work for this thread, as callables; one that fails doesn't stop the rest
    """

    def __init__(self, broker, settings, store, login_check, notifier=None, now=MarketClock.now, also=()):
        self.broker = broker
        self.settings = settings
        self.store = store
        self.login_check = login_check
        self.notifier = notifier or NullNotifier()
        self.now = now
        self.also = also

        self.thread = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._lock = threading.Lock()  # guards the fields below
        self._running = False
        self._requested = False
        self._error = None
        self._failed = None  # (settings hash, when) of the last failed run

    # ---------------- control ----------------
    def start(self):
        """Start the background thread (once)."""
        with self._lock:
            if self.thread and self.thread.is_alive():
                return
            self._stop.clear()
            self.thread = threading.Thread(target=self._loop, name='strategy-tester', daemon=True)
            self.thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def request(self):
        """Ask for a run now, even if nothing changed. Returns False if one is already going."""
        with self._lock:
            if self._running or self._requested:
                return False
            self._requested = True
        self._wake.set()
        self.start()
        return True

    def status(self):
        with self._lock:
            return {'running': self._running or self._requested, 'error': self._error}

    def _loop(self):
        while not self._stop.is_set():
            self._wake.clear()
            for job in (self.check, *self.also):
                try:
                    job()
                except Exception as e:  # keep testing tomorrow whatever went wrong today
                    log.exception(f'Strategy test check failed: {e}')
            self._wake.wait(CHECK_SECONDS)

    # ---------------- one run ----------------
    def check(self):
        """Run a test if one was asked for or is due. Returns the saved run, or None."""
        settings = self.settings.load()
        now = self.now()
        fingerprint = settings_hash(settings)
        day = last_finished_day(MarketClock(extra_holidays=settings.get('extra_market_holidays') or []), now)
        with self._lock:
            requested, self._requested = self._requested, False
            if not requested and not self._due(settings, fingerprint, day, now):
                return None
            self._running = True
        try:
            run = self._run(settings, fingerprint, day, now)
            error = None
        except Cancelled:
            return None
        except PricesUnavailable as e:
            run, error = None, str(e)
        except Exception as e:  # the details go to the log, not to the browser
            log.exception(f'Strategy test failed: {e}')
            run, error = None, 'It will be tried again in half an hour. See the server log for details.'
        finally:
            with self._lock:
                self._running = False
        with self._lock:
            self._error = error
            self._failed = (fingerprint, now) if error else None
        if run:
            self._follow_up(run)
        return run

    def _due(self, settings, fingerprint, day, now):
        if not settings.get('auto_backtest', True):
            return False
        if self._failed:
            failed_hash, failed_at = self._failed
            if failed_hash == fingerprint and (now - failed_at).total_seconds() < RETRY_SECONDS:
                return False
        latest = self.store.latest_backtest()
        return not latest or latest['settings_hash'] != fingerprint or latest['tested_through'] != day.isoformat()

    def _run(self, settings, fingerprint, day, now):
        error = self.login_check()
        if error:
            raise PricesUnavailable(f'Prices are not available: {error}')
        log.info(f'Testing strategies on daily prices through {day}...')
        history, missing = {}, []
        for symbol in stocks_from(settings):
            bars = [(d, close) for d, close in self.broker.daily_bars(symbol, HISTORY_DAYS) if d <= day]
            if len(bars) < TEST_DAYS:
                missing.append(symbol)
            else:
                history[symbol] = bars
        result = evaluate(history, settings, should_stop=self._stop.is_set)
        run = {
            **result,
            'method_version': METHOD_VERSION,
            'settings_hash': fingerprint,
            'tested_through': day.isoformat(),
            'missing_symbols': missing,
        }
        due = next_decision(self.store, preferences_from(settings))
        run['counts'] = due is None or day >= due  # False: too soon after the last decision, only shown
        run['id'] = self.store.record_backtest(now, run)
        log.info(f'Strategy test finished: {run["summary"]}')
        return run

    def _follow_up(self, run):
        """
        On a day that counts: tell the user about a recommendation, and apply it if they asked for that.
        One that waits for the user stays open, so the next test can still withdraw it.
        """
        if not run['counts']:
            return
        if run['verdict'] != 'switch':
            if run['verdict'] == 'keep':
                self.store.set_json(DECIDED_KEY, run['tested_through'])
            return
        settings = self.settings.load()
        applied = False
        # An intraday strategy could not be compared, and leaving it means trading once a day
        # instead of all day, so that first move to daily trading is the user's call. So is giving
        # up a style chosen to hold for months or years.
        automatic = (
            settings.get('auto_apply_backtest', True)
            and settings.get('trading_mode', 'paper') == 'paper'
            and run['current']['comparable']
            and settings.get('strategy') not in DAILY_STRATEGIES
        )
        if automatic:
            error = apply_recommendation(self.settings, self.store, run, automatic=True)
            applied = error is None
            if error:
                log.warning(f'Recommendation not applied: {error}')
        key = json.dumps([run['settings_hash'], run['recommendation']['changes']], sort_keys=True)
        if not applied and self.store.get_json('backtest_notified') == key:
            return  # the same advice as last time
        self.store.set_json('backtest_notified', key)
        stats = run['tested']['stats']
        self.notifier.notify(
            'strategy',
            'Strategy changed' if applied else 'A better strategy was found',
            f'{run["recommendation"]["description"]}\n'
            f'On prices it had not seen: {stats["annual_return"]:+.1%} a year, largest fall {stats["max_drawdown"]:.1%}.\n'
            + ('It was applied to your paper portfolio.' if applied else 'Review it on the Strategy page.'),
        )
