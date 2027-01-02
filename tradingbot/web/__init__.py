"""
Flask app factory: create_app(services) builds the web app around the bot.

Layout (same idea as an Express app with routers):
    auth.py     /login, /setup-password, require_auth decorator
    connect.py  Robinhood credentials setup and the Connect Robinhood flow
    agent.py    signing in to Robinhood Agentic Trading, for real orders
    pages.py    HTML pages: dashboard, strategy, settings, journal, performance
    api.py      JSON endpoints under /api, plus /healthz
    backtests.py  strategy tests under Strategy, the suggested next steps, and their endpoints
    suggestions.py  stocks and funds that suit a strategy
    pwa.py      manifest, service worker and icons (installable app)
"""

import hashlib
import os

from flask import Flask, jsonify, request, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from ..web_security import same_origin
from .context import EXTENSION_KEY, S, Services

__all__ = ['create_app', 'Services', 'S']

# No inline <script>, on*="" handlers or style="" anywhere: scripts and styles come from static/
# (tests/test_pages.py checks every page). The service worker and manifest are same-origin too.
CONTENT_SECURITY_POLICY = '; '.join(
    [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self' data:",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)

SECURITY_HEADERS = {
    'Content-Security-Policy': CONTENT_SECURITY_POLICY,
    'X-Content-Type-Options': 'nosniff',
    'Referrer-Policy': 'same-origin',
    'X-Frame-Options': 'DENY',
}

_asset_hashes = {}


def asset_url(app, filename):
    """
    /static/<filename>?v=<hash of the file>. The hash changes when the file does, so browsers
    and the offline service worker never pair a new page with an old stylesheet or script.
    """
    path = os.path.join(app.static_folder, filename)
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return url_for('static', filename=filename)
    cached = _asset_hashes.get(path)
    if not cached or cached[0] != mtime:
        with open(path, 'rb') as f:
            cached = (mtime, hashlib.sha256(f.read()).hexdigest()[:10])
        _asset_hashes[path] = cached
    return url_for('static', filename=filename, v=cached[1])


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def create_app(services, secret_key):
    """Build the Flask app. templates/ and static/ live at the project root."""
    app = Flask('Trading_Bot_Dashboard', root_path=PROJECT_ROOT)
    app.extensions[EXTENSION_KEY] = services
    app.secret_key = secret_key

    # Behind a cloud proxy, trust one hop of X-Forwarded-For/Proto for client IP and https
    if services.is_cloud:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

    app.config['SESSION_COOKIE_SECURE'] = services.is_cloud  # Cloud hosts serve https
    app.config['SESSION_COOKIE_HTTPONLY'] = True
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
    app.config['PERMANENT_SESSION_LIFETIME'] = 86400  # 24 hours

    @app.before_request
    def reject_cross_site_writes():
        """CSRF protection: state-changing requests must come from this site's own pages."""
        if request.method in ('POST', 'PUT', 'PATCH', 'DELETE') and not same_origin(
            request.headers.get('Origin'), request.headers.get('Referer'), request.host
        ):
            return jsonify({'success': False, 'error': 'Cross-site request blocked'}), 403

    @app.after_request
    def security_headers(response):
        """Strict browser policy: only this site's own files may run or style a page."""
        for header, value in SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)
        return response

    @app.context_processor
    def template_helpers():
        from .auth import is_auth_enabled

        return {
            'asset': lambda filename: asset_url(app, filename),
            'trading_mode': services.trading_mode,
            'auth_enabled': is_auth_enabled(),
        }

    from . import agent, api, auth, backtests, comparisons, connect, pages, pwa, suggestions

    for module in (auth, connect, agent, pages, api, backtests, comparisons, suggestions, pwa):
        app.register_blueprint(module.bp)
    return app
