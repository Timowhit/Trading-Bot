"""
Small web-security helpers with no extra dependencies.

- LoginRateLimiter: blocks an IP after repeated failed logins
- same_origin:      rejects cross-site POSTs (CSRF) by checking Origin/Referer
"""

import threading
import time
from urllib.parse import urlparse


class LoginRateLimiter:
    def __init__(self, max_failures=5, window_seconds=900):
        self.max_failures = max_failures
        self.window = window_seconds
        self._failures = {}
        self._lock = threading.Lock()

    def _recent(self, key, now):
        return [t for t in self._failures.get(key, []) if now - t < self.window]

    def retry_after(self, key, now=None):
        """Seconds until `key` may try again, or 0 if it's allowed now."""
        now = time.time() if now is None else now
        with self._lock:
            recent = self._recent(key, now)
            self._failures[key] = recent
            if len(recent) < self.max_failures:
                return 0
            return int(self.window - (now - recent[0])) + 1

    def record_failure(self, key, now=None):
        now = time.time() if now is None else now
        with self._lock:
            recent = self._recent(key, now)
            recent.append(now)
            self._failures[key] = recent

    def reset(self, key):
        with self._lock:
            self._failures.pop(key, None)


def same_origin(origin_header, referer_header, host):
    """
    True unless the request clearly came from another site.

    Browsers send Origin on cross-site POSTs; when it (or the Referer) names a
    different host than the one serving the app, the request is rejected.
    Requests with neither header (curl, scripts) are allowed, since CSRF
    needs a victim's browser, which always sends one of them.
    """
    if origin_header == 'null':      # sandboxed / privacy-redirected cross-site request
        return False
    source = origin_header or referer_header
    if not source:
        return True
    return urlparse(source).netloc.lower() == (host or '').lower()
