"""Dashboard password: login/logout, first-time password setup, and the require_auth decorator."""

import hmac
import os
from functools import wraps

from flask import Blueprint, jsonify, redirect, render_template, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from .context import S

bp = Blueprint('auth', __name__)


def get_dashboard_password(secrets=None):
    """
    Get the dashboard access password from environment or settings.
    
    Returns:
        str or None: The hashed password, or None if not set
    """
    # Check environment variable first
    password = os.getenv('DASHBOARD_PASSWORD')
    if password:
        return password
    
    # Check the secret store
    return (secrets or S.secrets).get('dashboard_password_hash')


def set_dashboard_password(secrets, password):
    """
    Set a new dashboard password.
    
    Args:
        password: Plain text password to hash and store
    """
    # Hash the password (salted, slow hash - safe against brute force)
    password_hash = generate_password_hash(password)
    
    # Save to the secret store
    secrets.set('dashboard_password_hash', password_hash)
    return password_hash


def verify_password(password):
    """
    Verify a password against the stored hash.
    
    Args:
        password: Plain text password to verify
        
    Returns:
        bool: True if password matches
    """
    stored_hash = get_dashboard_password()
    if not stored_hash:
        return False
    
    # Hashes created by set_dashboard_password() look like "scrypt:..." or "pbkdf2:..."
    if stored_hash.startswith(('scrypt:', 'pbkdf2:')):
        return check_password_hash(stored_hash, password)
    
    # Legacy unsalted SHA-256 hashes (older versions) are no longer accepted
    if len(stored_hash) == 64 and all(c in '0123456789abcdef' for c in stored_hash):
        print("⚠️ Dashboard password uses an outdated hash format and can't be verified.")
        print("   Set the DASHBOARD_PASSWORD env var, or remove 'dashboard_password_hash'")
        print("   from bot_settings.json and set a new password at /setup-password.")
        return False
    
    # Otherwise it's a plain text password from the DASHBOARD_PASSWORD env var
    return hmac.compare_digest(password.encode(), stored_hash.encode())


def is_authenticated():
    """Check if the current session is authenticated."""
    return session.get('authenticated', False)


def require_auth(f):
    """Decorator to require authentication for a route."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        # Check if auth is enabled
        if not is_auth_enabled():
            # In the cloud, a dashboard without a password is open to the whole internet
            if S.is_cloud:
                return cloud_locked_response()
            return f(*args, **kwargs)
        
        # Check if authenticated
        if not is_authenticated():
            if request.is_json or request.path.startswith('/api/'):
                return jsonify({'error': 'Authentication required', 'authenticated': False}), 401
            return redirect('/login')
        
        return f(*args, **kwargs)
    return decorated_function


def cloud_locked_response():
    """Response for every protected route when a cloud deploy has no password."""
    if request.is_json or request.path.startswith('/api/'):
        return jsonify({'error': 'Set the DASHBOARD_PASSWORD environment variable to unlock this dashboard',
                        'locked': True}), 503
    return render_template('cloud_locked.html'), 503


def is_auth_enabled():
    """Check if authentication is enabled (password is set)."""
    # Check for DASHBOARD_PASSWORD in env or settings
    password = get_dashboard_password()
    return password is not None and password != ''


@bp.route('/login')
def login_page():
    """Login page for authenticated access."""
    if is_authenticated():
        return redirect('/')
    return render_template('login.html')


@bp.route('/api/login', methods=['POST'])
def api_login():
    """API endpoint to authenticate user."""
    client = request.remote_addr or 'unknown'
    wait = S.login_limiter.retry_after(client)
    if wait:
        return jsonify({'success': False,
                        'message': f'Too many failed attempts. Try again in {wait // 60 + 1} minutes.'}), 429
    
    data = request.json or {}
    password = data.get('password', '')
    
    if verify_password(password):
        S.login_limiter.reset(client)
        session['authenticated'] = True
        session.permanent = True
        return jsonify({'success': True})
    else:
        S.login_limiter.record_failure(client)
        return jsonify({'success': False, 'message': 'Invalid password'})


@bp.route('/api/logout', methods=['POST'])
def api_logout():
    """API endpoint to log out."""
    session.clear()
    return jsonify({'success': True})


@bp.route('/setup-password')
def setup_password_page():
    """Page to set up dashboard password."""
    # Only show if no password is set
    if is_auth_enabled():
        return redirect('/login')
    # In the cloud, the first stranger to find the URL must not get to pick the password
    if S.is_cloud:
        return cloud_locked_response()
    return render_template('setup_password.html')


@bp.route('/api/setup-password', methods=['POST'])
def api_setup_password():
    """API endpoint to set dashboard password."""
    # Don't allow overwriting an existing password without being logged in
    if is_auth_enabled() and not is_authenticated():
        return jsonify({'success': False, 'message': 'A password is already set'}), 403
    # In the cloud the password comes from the DASHBOARD_PASSWORD env var
    if S.is_cloud and not is_auth_enabled():
        return cloud_locked_response()
    
    data = request.json
    password = data.get('password', '')
    
    if len(password) < 6:
        return jsonify({'success': False, 'message': 'Password too short'})
    
    set_dashboard_password(S.secrets, password)
    session['authenticated'] = True
    session.permanent = True
    
    return jsonify({'success': True})


@bp.route('/api/skip-password', methods=['POST'])
def api_skip_password():
    """API endpoint to skip password setup (local use only)."""
    # Skipping is only possible when no password exists, and never in cloud mode
    if is_auth_enabled() or S.is_cloud:
        return jsonify({'success': False, 'message': 'Password setup cannot be skipped'}), 403
    settings = S.settings.load()
    settings['password_skipped'] = True
    S.settings.save(settings)
    session['authenticated'] = True
    return jsonify({'success': True})
