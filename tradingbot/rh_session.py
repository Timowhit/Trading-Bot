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
import os
import pickle
import threading
import time


def default_token_path():
    return os.path.join(os.path.expanduser('~'), '.tokens', 'robinhood.pickle')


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

    def __init__(self, rh, rh_helper, secrets, token_path=None, log=print, sleep=time.sleep):
        self.rh = rh
        self.rh_helper = rh_helper
        self.secrets = secrets
        self.token_path = token_path or default_token_path()
        self.log = log
        self.sleep = sleep
        self.logged_in = False  # cached: True once a check or login succeeded
        self.lock = threading.Lock()

    # ---------------- saved token ----------------
    def save_token(self):
        """Copy robin_stocks' session file into the secret store (survives redeploys)."""
        try:
            if os.path.exists(self.token_path):
                with open(self.token_path, 'rb') as f:
                    token_b64 = base64.b64encode(f.read()).decode('utf-8')
                self.secrets.set('rh_token', token_b64)
                self.secrets.set('rh_token_saved_at', dt.datetime.now().isoformat())
                self.log('✅ Robinhood session token saved')
                return True
        except Exception as e:
            self.log(f'⚠️ Failed to save RH token: {e}')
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
            self.log(f'✅ Robinhood session token restored from {source}')
            return True
        except Exception as e:
            self.log(f'⚠️ Failed to restore RH token: {e}')
        return False

    def restore_token(self):
        """Write the first saved token (secret store, then ROBINHOOD_TOKEN) to the session file, without checking it."""
        for source, token in self._saved_tokens():
            if self._write_session_file(source, token):
                return True
        self.log('ℹ️ No saved Robinhood token found')
        return False

    def has_saved_token(self):
        return self.secrets.get('rh_token') is not None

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
        self.save_token()
        self.log('✅ Robinhood login successful! Session saved.')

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
            self.log('ℹ️ Saved Robinhood session was rejected (probably expired)')
        except Exception as e:
            self.log(f"ℹ️ Saved Robinhood session couldn't be used: {e}")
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
            self.log('✅ Restored Robinhood session is valid')
            self.logged_in = True
            return True
        for source, token in self._saved_tokens():
            if self._write_session_file(source, token) and self.activate_saved():
                self.log('✅ Robinhood session from saved token is valid')
                self.logged_in = True
                return True
        self.log('ℹ️ No valid Robinhood session. Click Connect Robinhood to log in.')
        return False

    def ensure_logged_in(self):
        """Logged in, or restored from a saved session. Never triggers 2FA."""
        with self.lock:
            return self.is_logged_in() or self.try_restore()
