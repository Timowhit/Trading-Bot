"""
Keeps sensitive values out of bot_settings.json.

bot_settings.json is user-editable, sent to the browser by the settings page
and (in this repo) tracked by git, so it must never hold the Robinhood session
token, the tokens for real orders, the dashboard password hash or the Flask session key. Those live in a
separate file next to it, `.bot_secrets.json`, readable only by the owner.

Old installs stored them in bot_settings.json; `migrate_from_settings()` moves
them across the first time it runs.

A missing file means a new install. A damaged one raises SecretsFileError: read as
empty, it would look like "no password set" and open the dashboard to anyone.
"""

import json
import os
import threading

SECRET_KEYS = ('rh_token', 'rh_token_saved_at', 'dashboard_password_hash', 'flask_secret_key', 'rh_agent')

_lock = threading.Lock()


class SecretsFileError(RuntimeError):
    """The secrets file exists but can't be used. The message names the file, never what is in it."""


def _replace_file(path, data):
    """Save data as JSON, readable only by the owner, in one step: a crash part way leaves the old file intact."""
    tmp = path + '.tmp'
    if os.path.exists(tmp):
        os.remove(tmp)  # left by a crash; reusing it would keep its permissions
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())  # or a power cut could leave the new name on an empty file
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


class SecretStore:
    """The secrets file. Every method raises SecretsFileError, and changes nothing, when it can't be read."""

    def __init__(self, path):
        self.path = path

    @classmethod
    def next_to(cls, settings_file):
        folder = os.path.dirname(os.path.abspath(settings_file))
        return cls(os.getenv('SECRETS_FILE', os.path.join(folder, '.bot_secrets.json')))

    def _read(self):
        # "from None": the original errors can quote the file
        try:
            with open(self.path) as f:
                data = json.load(f)
        except FileNotFoundError:
            return {}
        except OSError as e:
            raise SecretsFileError(f'{self.path} could not be opened ({type(e).__name__})') from None
        except (ValueError, RecursionError):  # ValueError covers broken JSON and bytes that aren't text
            raise SecretsFileError(f'{self.path} is damaged') from None
        if not isinstance(data, dict):
            raise SecretsFileError(f'{self.path} is damaged')
        if 'dashboard_password_hash' in data:
            password_hash = data['dashboard_password_hash']
            if not isinstance(password_hash, str) or not password_hash:
                raise SecretsFileError(f'{self.path} is damaged: the dashboard password in it is unusable')
        return data

    def check(self):
        """Raise SecretsFileError if the file exists but can't be used."""
        with _lock:
            self._read()

    def _write(self, data):
        folder = os.path.dirname(self.path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        _replace_file(self.path, data)

    def get(self, key, default=None):
        with _lock:
            return self._read().get(key, default)

    def set(self, key, value):
        with _lock:
            data = self._read()
            data[key] = value
            self._write(data)

    def delete(self, key):
        with _lock:
            data = self._read()
            if data.pop(key, None) is not None:
                self._write(data)

    def migrate_from_settings(self, settings_file):
        """Move secret keys out of bot_settings.json. Returns the keys moved."""
        try:
            with open(settings_file) as f:
                settings = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            return []
        moved = [k for k in SECRET_KEYS if k in settings]
        if not moved:
            return []
        with _lock:
            data = self._read()
            for key in moved:
                data.setdefault(key, settings[key])
            self._write(data)
        for key in moved:
            settings.pop(key)
        _replace_file(settings_file, settings)
        return moved
