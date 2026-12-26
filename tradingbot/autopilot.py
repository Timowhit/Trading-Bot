"""
Keeps the bot running without anyone pressing buttons.

Pressing Start turns automation on, and it stays on across restarts, crashes and lost
connections until the user presses Stop, or trading is halted. While it is on, a
background thread starts the bot whenever it isn't running, waiting longer after each
failed try. Whenever the bot isn't running, the same thread cancels real orders it left open.
"""

import logging
import threading
import time

log = logging.getLogger(__name__)

CHECK_SECONDS = 10
FIRST_RETRY_SECONDS = 30
MAX_RETRY_SECONDS = 15 * 60
FIRST_CANCEL_RETRY_SECONDS = 10
MAX_CANCEL_RETRY_SECONDS = 5 * 60
STEADY_SECONDS = 10 * 60  # running this long means the last problem is over


class Autopilot:
    """
    Args:
        runner: tradingbot.bot.BotRunner
        settings: tradingbot.settings.SettingsFile
        enabled_by_default: used until the user has pressed Start or Stop once (AUTO_START_BOT)
        login_reminder: tradingbot.rh_session.LoginReminder, checked on the same rounds
        clock: injectable for tests
    """

    def __init__(self, runner, settings, enabled_by_default=False, login_reminder=None, clock=time.monotonic):
        self.runner = runner
        self.settings = settings
        self.enabled_by_default = enabled_by_default
        self.login_reminder = login_reminder
        self.clock = clock
        self.failures = 0
        self.last_start = None
        self.cancel_failures = 0  # tries in a row that left a real order open
        self.last_cancel = None
        self.lock = threading.Lock()  # a Stop can't slip in between a check and its start

    def _enabled_in(self, settings):
        return bool(settings.get('automation_enabled', self.enabled_by_default))

    @property
    def enabled(self):
        return self._enabled_in(self.settings.load())

    def enable(self):
        """Start the bot and keep it running. Returns (started, message)."""
        with self.lock:
            self.failures = 0
            started, message = self._start()
            if started or self.runner.running:
                self.settings.update(automation_enabled=True)
            return started, message

    def disable(self):
        """Stop the bot and keep it stopped. Returns (stopped, message)."""
        with self.lock:
            was_enabled = self.enabled
            self.settings.update(automation_enabled=False)
            sent, message = self.runner.stop()
            if not sent and was_enabled:
                return True, 'Automatic trading is off'
            return sent, message

    def retry_now(self):
        """The cause may be fixed (Robinhood was just reconnected), so don't wait out the delay."""
        with self.lock:
            self.failures = 0
            self.cancel_failures = 0

    def _start(self):
        self.last_start = self.clock()
        return self.runner.start()

    def retry_in(self):
        """Seconds until the next automatic start (0 = at the next check)."""
        if self.last_start is None or not self.failures:
            return 0
        wait = min(FIRST_RETRY_SECONDS * 2 ** (self.failures - 1), MAX_RETRY_SECONDS)
        return max(0, self.last_start + wait - self.clock())

    def check(self):
        """Start the bot if it should be running and isn't."""
        with self.lock:
            settings = self.settings.load()
            if self.runner.running:
                if self.last_start is not None and self.clock() - self.last_start >= STEADY_SECONDS:
                    self.failures = 0
                return
            if not self._enabled_in(settings) or settings.get('trading_halted') or self.retry_in() > 0:
                return
            self.failures += 1  # forgotten once the bot has run steadily for a while
            started, message = self._start()
            log.info(f'Automatic start: {message}')

    def check_orders(self):
        """
        Cancel real orders left open while the bot isn't running: halted, stopped, or waiting to start again.
        Without the lock, because it asks the brokerage: Stop must not wait for that.
        """
        if self.cancel_failures:
            wait = min(FIRST_CANCEL_RETRY_SECONDS * 2 ** (self.cancel_failures - 1), MAX_CANCEL_RETRY_SECONDS)
            if self.clock() < self.last_cancel + wait:
                return
        self.last_cancel = self.clock()
        failures = self.cancel_failures
        self.cancel_failures = failures + 1  # also when it raises
        if self.runner.clear_open_orders():
            self.cancel_failures = 0

    def start_background(self):
        if self.enabled:
            log.info('Automatic trading is on: the bot starts by itself')
        thread = threading.Thread(target=self._run, name='autopilot', daemon=True)
        thread.start()
        return thread

    def _run(self):
        while True:
            try:
                self.check()
            except Exception as e:
                log.warning(f'Automatic start failed, trying again soon: {e}')
            try:
                self.check_orders()
            except Exception as e:
                log.warning(f'Could not cancel the open real orders, trying again soon: {e}')
            try:
                if self.login_reminder:
                    self.login_reminder.check()
            except Exception as e:
                log.warning(f'Could not check when the Robinhood login ends: {e}')
            time.sleep(CHECK_SECONDS)
