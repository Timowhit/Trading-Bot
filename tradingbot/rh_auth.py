"""
Robinhood login for a web app.

robin_stocks (3.4+) handles Robinhood's verification workflow, but it was
written for a terminal:
  - "approve on your phone" prompts are polled inside the login call, which can
    take minutes (or forever, if nobody approves), and
  - SMS / email codes are read with input(), which would hang or crash a web server.

RobinhoodLogin runs the login in a background thread, exposes its progress for
the page to poll, and turns robin_stocks' input() calls into "show a code box on
the page and wait for the user to submit it".
"""

import logging
import queue
import threading
import time

log = logging.getLogger(__name__)


class RobinhoodLogin:
    IDLE, PENDING, NEEDS_CODE, SUCCESS, FAILED = 'idle', 'pending', 'needs_code', 'success', 'failed'

    def __init__(
        self,
        login_fn,
        auth_module,
        on_success,
        on_failure=lambda: None,
        timeout_seconds=180,
        code_timeout_seconds=150,
        clock=time.monotonic,
    ):
        """
        Args:
            login_fn: robin_stocks.robinhood.authentication.login (or a fake in tests)
            auth_module: the module whose input() calls should come to us instead of the console
            on_success: called (in the login thread) after a successful login, e.g. to save the token
            on_failure: called (in the login thread) after a failed one, e.g. to go back to the old login
        """
        self._login_fn = login_fn
        self._on_success = on_success
        self._on_failure = on_failure
        self._timeout = timeout_seconds
        self._code_timeout = code_timeout_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._codes = queue.Queue()
        self._attempt = 0
        self._state = {'status': self.IDLE, 'message': '', 'code_channel': None, 'started_at': None}
        # Every input() inside robin_stocks' login now asks the web page instead of the console
        auth_module.input = self._ask_for_code

    # ---------------- public API ----------------
    def start(self, username, password, mfa_code=None, expires_in=86400 * 30, prepare=lambda: None):
        """
        Begin a login in the background. Returns False if one is already in progress.
        prepare() runs in the login thread, right before the login.
        """
        with self._lock:
            if self._state['status'] in (self.PENDING, self.NEEDS_CODE) and not self._timed_out():
                return False
            self._attempt += 1
            attempt = self._attempt
            self._drain_codes()
            self._state = {
                'status': self.PENDING,
                'code_channel': None,
                'started_at': self._clock(),
                'message': 'Waiting for you to approve the login in the Robinhood app...',
            }
        thread = threading.Thread(
            target=self._run,
            args=(attempt, username, password, mfa_code, expires_in, prepare),
            daemon=True,
            name='robinhood-login',
        )
        thread.start()
        return True

    def submit_code(self, code):
        """Pass an SMS/email code to the waiting login. Returns False if no code is expected."""
        code = (code or '').strip()
        with self._lock:
            if self._state['status'] != self.NEEDS_CODE:
                return False
            self._state.update(status=self.PENDING, message='Checking the code with Robinhood...')
        self._codes.put(code)
        return True

    def status(self):
        with self._lock:
            if self._timed_out():
                self._state.update(
                    status=self.FAILED,
                    code_channel=None,
                    message='Timed out waiting for approval. Open the Robinhood app and try again.',
                )
            state = dict(self._state)
        started = state.pop('started_at')
        state['elapsed_seconds'] = int(self._clock() - started) if started else 0
        return state

    # ---------------- internals ----------------
    def _timed_out(self):
        s = self._state
        return (
            s['status'] in (self.PENDING, self.NEEDS_CODE)
            and s['started_at'] is not None
            and self._clock() - s['started_at'] > self._timeout
        )

    def _drain_codes(self):
        while not self._codes.empty():
            try:
                self._codes.get_nowait()
            except queue.Empty:
                break

    def _set(self, attempt, **changes):
        """Update state, unless a newer attempt has replaced this one."""
        with self._lock:
            if attempt == self._attempt:
                self._state.update(changes)

    def _ask_for_code(self, prompt=''):
        """Replacement for input() inside robin_stocks: wait for the user to type the code on the page."""
        text = str(prompt).lower()
        channel = 'email' if 'email' in text else 'sms' if 'sms' in text else 'code'
        with self._lock:
            attempt = self._attempt
            if self._state['status'] not in (self.PENDING, self.NEEDS_CODE):
                raise RuntimeError('Robinhood asked for input outside a login started from the dashboard')
            self._state.update(
                status=self.NEEDS_CODE,
                code_channel=channel,
                message=f'Robinhood sent a verification code by {"email" if channel == "email" else "text message"}. Enter it below.',
            )
        try:
            return self._codes.get(timeout=self._code_timeout)
        except queue.Empty:
            self._set(
                attempt,
                status=self.FAILED,
                code_channel=None,
                message='No code was entered in time. Try connecting again.',
            )
            raise TimeoutError('No verification code entered') from None

    def _run(self, attempt, username, password, mfa_code, expires_in, prepare):
        try:
            prepare()
            result = self._login_fn(
                username, password, store_session=True, expiresIn=expires_in, mfa_code=mfa_code or None
            )
        except Exception as e:  # robin_stocks raises on some network/API errors
            log.error(f'Robinhood login error: {e}')
            result = None
        if isinstance(result, dict) and result.get('access_token'):
            try:
                self._on_success()
            except Exception as e:
                log.warning(f'Logged in, but saving the session failed: {e}')
            self._set(attempt, status=self.SUCCESS, code_channel=None, message='Connected to Robinhood.')
        else:
            try:
                self._on_failure()
            except Exception as e:
                log.warning(f'Could not go back to the earlier login: {e}')
            with self._lock:
                current = self._state['status'] if attempt == self._attempt else None
            if current != self.FAILED:  # keep a more specific message (e.g. code timeout)
                self._set(
                    attempt,
                    status=self.FAILED,
                    code_channel=None,
                    message="Robinhood didn't complete the login. Check your email and password, "
                    'approve the notification in the Robinhood app, and try again.',
                )
