"""
Flask app factory: create_app(services) builds the web app around the bot.

Layout (same idea as an Express app with routers):
    auth.py     /login, /setup-password, require_auth decorator
    connect.py  Robinhood credentials setup and the Connect Robinhood flow
    pages.py    HTML pages: dashboard, strategy, settings, journal, performance
    api.py      JSON endpoints under /api, plus /healthz
    pwa.py      manifest, service worker and icons (installable app)
"""

import os

from flask import Flask, jsonify, request
from werkzeug.middleware.proxy_fix import ProxyFix

from ..web_security import same_origin
from .context import EXTENSION_KEY, S, Services

__all__ = ["create_app", "Services", "S"]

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
        if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
            if not same_origin(request.headers.get('Origin'), request.headers.get('Referer'), request.host):
                return jsonify({'success': False, 'error': 'Cross-site request blocked'}), 403

    from . import api, auth, connect, pages, pwa
    for module in (auth, connect, pages, api, pwa):
        app.register_blueprint(module.bp)
    return app
