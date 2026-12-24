"""
Keeps sensitive values out of bot_settings.json.

bot_settings.json is user-editable, sent to the browser by the settings page
and (in this repo) tracked by git, so it must never hold the Robinhood session
token, the tokens for real orders, the dashboard password hash or the Flask session key. Those live in a
separate file next to it, `.bot_secrets.json`, readable only by the owner.

Old installs stored them in bot_settings.json; `migrate_from_settings()` moves
them across the first time it runs.
"""

import json
import os
import threading

SECRET_KEYS = ('rh_token', 'rh_token_saved_at', 'dashboard_password_hash', 'flask_secret_key', 'rh_agent')

_lock = threading.Lock()


class SecretStore:
    def __init__(self, path):
        self.path = path

    @classmethod
    def next_to(cls, settings_file):
        folder = os.path.dirname(os.path.abspath(settings_file))
        return cls(os.getenv('SECRETS_FILE', os.path.join(folder, '.bot_secrets.json')))

    def _read(self):
        try:
            with open(self.path) as f:
                return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def _write(self, data):
        folder = os.path.dirname(self.path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        tmp = self.path + '.tmp'
        # Create with owner-only permissions, then atomically replace
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, self.path)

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
        with open(settings_file, 'w') as f:
            json.dump(settings, f, indent=2)
        return moved
