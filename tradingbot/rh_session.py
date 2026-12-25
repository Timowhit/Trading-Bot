"""
Robinhood session persistence: keep the bot logged in across restarts
without triggering 2FA.

robin_stocks keeps its session in ~/.tokens/robinhood.pickle. After a
successful login that file is copied (base64) into the secret store; on a new
host it can also come from the ROBINHOOD_TOKEN env var. Nothing here ever
starts a fresh login: that only happens from the Connect page (rh_auth.py).
"""

import base64
import datetime as dt
import json
import logging
import os
import pickle
import threading
import time

from .market_clock import ET, MarketClock

log = logging.getLogger(__name__)

LOGIN_DAYS = 30  # what the Connect page asks Robinhood for; used when the token doesn't say
REMIND_DAYS = 3  # remind the owner from this many days before the login ends
REMINDED_KEY = 'login_reminder'  # the last date a reminder was sent


def default_token_path():
    return os.path.join(os.path.expanduser('~'), '.tokens', 'robinhood.pickle')


def token_end(access_token):
    """When an access token ends, read from the token itself (a JWT's `exp`), or None when it doesn't say."""
    try:
        payload = access_token.split('.')[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
        return dt.datetime.fromtimestamp(claims['exp'], ET)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


def _day(moment):
    return f'{moment:%a %b} {moment.day}'


def limit_request_time(session, seconds):
    """Give every request a time limit: robin_stocks reads have none, so a dead connection would hang the bot."""
    send = session.request

    def request(method, url, **kwargs):
        kwargs.setdefault('timeout', seconds)
        return send(method, url, **kwargs)

    session.request = request


class RobinhoodSession:
    """
    Args:
        rh: robin_stocks.robinhood (needs rh.profiles.load_account_profile)
        rh_helper: robin_stocks.robinhood.helper (session headers and login state)
        secrets: tradingbot.secret_store.SecretStore
        token_path: robin_stocks' session file
    """

    def __init__(self, rh, rh_helper, secrets, token_path=None, sleep=time.sleep):
        self.rh = rh
        self.rh_helper = rh_helper
        self.secrets = secrets
        self.token_path = token_path or default_token_path()
        self.sleep = sleep
        self.logged_in = False  # cached: True once a check or login succeeded
        self._set_aside = None  # the session file's content while a new login replaces it
        self.lock = threading.Lock()

    # ---------------- saved token ----------------
    def save_token(self):
        """Copy robin_stocks' session file into the secret store (survives redeploys)."""
        try:
            if os.path.exists(self.token_path):
                with open(self.token_path, 'rb') as f:
                    token_b64 = base64.b64encode(f.read()).decode('utf-8')
                self.secrets.set('rh_token', token_b64)
                self.secrets.set('rh_token_saved_at', MarketClock.now().isoformat())
                log.info('Robinhood session token saved')
                return True
        except Exception as e:
            log.warning(f'Failed to save RH token: {e}')
        return False

    def _saved_tokens(self):
        """[(source, token)] to try in order. Connect Robinhood's is first: ROBINHOOD_TOKEN is pasted once and ages."""
        candidates = [
            ('secret store', self.secrets.get('rh_token')),
            ('environment variable', os.getenv('ROBINHOOD_TOKEN')),
        ]
        return [(source, token) for source, token in candidates if token]

    def _write_session_file(self, source, token_b64):
        """Write one saved token to robin_stocks' session file. Returns False (and logs) if it can't."""
        try:
            token_data = base64.b64decode(token_b64)
            os.makedirs(os.path.dirname(self.token_path), exist_ok=True)
            # robin_stocks' session file, readable by this user only
            fd = os.open(self.token_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'wb') as f:
                f.write(token_data)
            os.chmod(self.token_path, 0o600)  # tighten a file that already existed
            log.info(f'Robinhood session token restored from {source}')
            return True
        except Exception as e:
            log.warning(f'Failed to restore RH token: {e}')
        return False

    def restore_token(self):
        """Write the first saved token (secret store, then ROBINHOOD_TOKEN) to the session file, without checking it."""
        return any(self._write_session_file(source, token) for source, token in self._saved_tokens())

    def has_saved_token(self):
        return self.secrets.get('rh_token') is not None

    # ---------------- how long the login lasts ----------------
    def _saved_at(self):
        """When Connect Robinhood saved the session file in use, or None if it came from elsewhere."""
        saved_at, token = self.secrets.get('rh_token_saved_at'), self.secrets.get('rh_token')
        with open(self.token_path, 'rb') as f:
            if not (saved_at and token) or base64.b64decode(token) != f.read():
                return None
        return dt.datetime.fromisoformat(saved_at).astimezone(ET)  # without a zone: this computer's

    def login_life(self, now=None):
        """
        How long the login in use lasts, without asking Robinhood; None when unknown.

        Returns:
            {'since': 'Fri Dec 25' or None, 'ends': 'Sun Jan 24', 'exact': False when the end is an
            estimate, 'days_left': whole days, 0 on the last one, 'ends_soon': bool}
        """
        now = now or MarketClock.now()
        try:
            with open(self.token_path, 'rb') as f:
                end = token_end(pickle.load(f).get('access_token'))
            since = self._saved_at()
        except Exception as e:  # no file, or one that can't be read
            if not isinstance(e, FileNotFoundError):
                log.debug(f'The age of the Robinhood login is unknown: {type(e).__name__}')
            return None
        exact = end is not None
        if not exact:
            if since is None:
                return None
            end = since + dt.timedelta(days=LOGIN_DAYS)
        days_left = max(0, (end - now).days)
        return {
            'since': _day(since) if since else None,
            'ends': _day(end),
            'exact': exact,
            'days_left': days_left,
            'ends_soon': days_left < REMIND_DAYS,
        }

    # ---------------- login state ----------------
    def _profile_ok(self):
        profile = self.rh.profiles.load_account_profile()
        return bool(profile and profile.get('url'))

    def is_logged_in(self):
        """True if robin_stocks has a working session (checked with a harmless read)."""
        if self.logged_in:
            return True
        try:
            if self._profile_ok():
                self.logged_in = True
                return True
        except Exception:
            pass
        return False

    def forget(self):
        """Requests keep failing, so check the session again before trusting it."""
        self.logged_in = False

    def on_login(self):
        """Called by the background login once Robinhood approves."""
        self.logged_in = True
        self.sleep(0.5)  # let robin_stocks finish writing its session file
        self._set_aside = None
        self.save_token()
        log.info('Robinhood login successful! Session saved.')

    def set_aside(self):
        """
        Before replacing a login that still works: robin_stocks would find its session file and
        not log in again. Prices can't be read until the new login is approved or fails.
        """
        with self.lock:
            if os.path.exists(self.token_path):
                with open(self.token_path, 'rb') as f:
                    self._set_aside = f.read()
                os.remove(self.token_path)
            self.rh_helper.set_login_state(False)
            self.rh_helper.update_session('Authorization', None)
            self.logged_in = False

    def put_back(self):
        """The new login failed: use the one set aside again."""
        with self.lock:
            content, self._set_aside = self._set_aside, None
            if content and self._write_session_file('before', base64.b64encode(content).decode('utf-8')):
                self.try_restore()

    def activate_saved(self):
        """
        Load the session file into robin_stocks and check it works.

        Writing the file isn't enough: robin_stocks only reads it inside login(), and calling
        login() with an expired session starts a fresh login (a phone prompt). So the token is
        applied directly here and verified with a harmless read.
        """
        if not os.path.exists(self.token_path):
            return False
        try:
            with open(self.token_path, 'rb') as f:
                data = pickle.load(f)
            self.rh_helper.update_session('Authorization', f'{data["token_type"]} {data["access_token"]}')
            self.rh_helper.set_login_state(True)
            if self._profile_ok():
                return True
            log.warning('Saved Robinhood session was rejected (probably expired)')
        except Exception as e:
            log.warning(f"Saved Robinhood session couldn't be used: {e}")
        self.rh_helper.set_login_state(False)
        self.rh_helper.update_session('Authorization', None)
        return False

    def try_restore(self):
        """
        Restore a session WITHOUT triggering 2FA. Order: the session file already on disk
        (e.g. from Connect Robinhood), then each saved token, so an expired one can't hide a good one.
        """
        if self.logged_in:
            return True
        if self.activate_saved():
            log.info('Restored Robinhood session is valid')
            self.logged_in = True
            return True
        for source, token in self._saved_tokens():
            if self._write_session_file(source, token) and self.activate_saved():
                log.info('Robinhood session from saved token is valid')
                self.logged_in = True
                return True
        log.warning('No valid Robinhood session. Click Connect Robinhood to log in.')
        return False

    def ensure_logged_in(self):
        """Logged in, or restored from a saved session. Never triggers 2FA."""
        with self.lock:
            return self.is_logged_in() or self.try_restore()


class LoginReminder:
    """
    Tells the owner once a day that the Robinhood login ends soon, while there is still time to renew it.

    Args:
        session: RobinhoodSession
        store: tradingbot.storage.Store, so a restart doesn't repeat the message
        record_event: BotRunner.record_event
        notifier: tradingbot.notify.Notifier
        now: injectable for tests
    """

    def __init__(self, session, store, record_event, notifier, now=MarketClock.now):
        self.session = session
        self.store = store
        self.record_event = record_event
        self.notifier = notifier
        self.now = now

    def check(self):
        """Send today's reminder if one is due. A login that has already ended is reported by the bot itself."""
        now = self.now()
        life = self.session.login_life(now) if self.session.logged_in else None
        if not life or not life['ends_soon'] or self.store.get_json(REMINDED_KEY) == now.date().isoformat():
            return
        self.store.set_json(REMINDED_KEY, now.date().isoformat())
        message = f'Your Robinhood login ends {"on" if life["exact"] else "around"} {life["ends"]}'
        self.record_event('login', message)
        self.notifier.notify(
            'error',
            '⚠️ Robinhood login ends soon',
            f'{message}. The bot stops trading then. Open Connect Robinhood on the dashboard and log in again, '
            'best while the market is closed.',
            priority='high',
        )
