"""Robinhood credentials (.env setup page) and the Connect Robinhood login flow."""

import logging
import os

from flask import Blueprint, jsonify, redirect, render_template, request

from ..credentials import credentials_exist, save_credentials
from ..rh_auth import RobinhoodLogin
from .auth import cloud_locked_response, is_auth_enabled, is_authenticated, require_auth
from .context import S

log = logging.getLogger(__name__)

bp = Blueprint('connect', __name__)


@bp.route('/setup')
def setup_page():
    """
    Setup page for entering Robinhood credentials.

    URL: http://127.0.0.1:5000/setup
    Shown when .env file is missing or incomplete.
    """
    blocked = credential_setup_blocked()
    if blocked:
        return blocked
    return render_template('setup.html')


def credential_setup_blocked():
    """
    Who may write Robinhood credentials to .env:
    - locally: anyone before credentials exist (first run), afterwards only a logged-in user
    - cloud: nobody - credentials come from the host's environment variables
    Returns an error response, or None if allowed.
    """
    if S.is_cloud:
        if not is_auth_enabled():
            return cloud_locked_response()
        return jsonify(
            {
                'success': False,
                'message': 'In cloud mode, set ROBINHOOD_USERNAME and ROBINHOOD_PASSWORD '
                "in your host's environment variables",
            }
        ), 403
    if credentials_exist(S.env_file_path) and is_auth_enabled() and not is_authenticated():
        if request.path.startswith('/api/'):
            return jsonify({'success': False, 'message': 'Log in to change credentials'}), 401
        return redirect('/login')
    return None


@bp.route('/api/setup/credentials', methods=['POST'])
def save_credentials_api():
    """
    API endpoint to save Robinhood credentials.

    URL: http://127.0.0.1:5000/api/setup/credentials (POST only)
    Receives username and password from the setup form and saves to .env file.
    """
    blocked = credential_setup_blocked()
    if blocked:
        return blocked

    try:
        data = request.json or {}
        username = str(data.get('username', '')).strip()
        password = str(data.get('password', ''))

        # Line breaks or other control characters would let a value add extra lines
        # (e.g. DASHBOARD_PASSWORD=...) to the .env file
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in username + password):
            return jsonify({'success': False, 'message': 'Credentials contain invalid characters'}), 400

        if not username or not password:
            return jsonify({'success': False, 'message': 'Username and password are required'})

        # Save credentials to .env file
        save_credentials(S.env_file_path, username, password)

        return jsonify({'success': True, 'message': 'Credentials saved successfully'})

    except Exception as e:
        log.exception(f'Failed to save credentials: {e}')
        return jsonify({'success': False, 'message': 'Could not save credentials. See the server log.'}), 500


@bp.route('/api/check-credentials')
def check_credentials_api():
    """
    API endpoint to check if credentials are configured.

    URL: http://127.0.0.1:5000/api/check-credentials
    Returns JSON indicating whether .env file exists with valid credentials.
    """
    return jsonify({'configured': credentials_exist(S.env_file_path)})


@bp.route('/auth-robinhood')
@require_auth
def auth_robinhood_page():
    """Page to authenticate with Robinhood (approve on phone)."""
    return render_template('auth_robinhood.html')


def _start_robinhood_login(renew=False):
    """
    Start (or report on) the background Robinhood login. Shared by both connect buttons.

    Args:
        renew: replace a login that still works, before it ends
    """
    username = os.getenv('ROBINHOOD_USERNAME')
    password = os.getenv('ROBINHOOD_PASSWORD')
    if not username or not password:
        return jsonify(
            {'success': False, 'error': 'ROBINHOOD_USERNAME and ROBINHOOD_PASSWORD environment variables are required'}
        ), 400
    if not renew and S.rh_session.is_logged_in():
        return jsonify({'success': True, 'message': 'Already logged in to Robinhood'})

    log.info('Robinhood login started: waiting for approval in the Robinhood app or a code on the Connect page')
    # Optional authenticator-app (TOTP) code; SMS/email codes are entered on the page instead
    mfa_code = os.getenv('ROBINHOOD_MFA_CODE', '').strip() or None
    prepare = {'prepare': S.rh_session.set_aside} if renew else {}
    S.rh_login.start(username, password, mfa_code=mfa_code, **prepare)
    return jsonify({'success': False, 'pending': True, 'login': S.rh_login.status()})


@bp.route('/api/auth-robinhood', methods=['POST'])
@require_auth
def api_auth_robinhood():
    """
    Start a Robinhood login in the background. The Connect page then polls
    /api/auth-status until it succeeds, fails, or asks for a code. {"renew": true} replaces
    a login that still works.
    """
    data = request.get_json(silent=True)
    return _start_robinhood_login(renew=isinstance(data, dict) and data.get('renew') is True)


@bp.route('/api/auth-robinhood-sms', methods=['POST'])
@require_auth
def api_auth_robinhood_sms():
    """
    Kept for older pages. Robinhood decides whether it sends an app prompt, a text or an
    email, so this starts the same login; a code box appears if Robinhood sends a code.
    """
    return _start_robinhood_login()


@bp.route('/api/auth-robinhood-sms-verify', methods=['POST'])
@require_auth
def api_auth_robinhood_sms_verify():
    """Hand the SMS/email code the user typed to the waiting login."""
    data = request.json or {}
    code = str(data.get('code', '')).strip()

    if not code.isdigit() or not 4 <= len(code) <= 8:
        return jsonify({'success': False, 'error': 'Please enter the numeric code Robinhood sent you'}), 400

    if not S.rh_login.submit_code(code):
        return jsonify(
            {'success': False, 'error': 'Robinhood is not waiting for a code right now. Click Connect to start again.'}
        ), 409
    log.info('Verification code submitted')
    return jsonify({'success': True, 'pending': True, 'login': S.rh_login.status()})


@bp.route('/api/auth-status')
@require_auth
def api_auth_status():
    """Check if we're authenticated with Robinhood."""
    login = S.rh_login.status()
    # While a login is in progress, don't hit Robinhood's API on every poll
    if login['status'] in (RobinhoodLogin.PENDING, RobinhoodLogin.NEEDS_CODE):
        logged_in = False
    else:
        logged_in = S.rh_session.is_logged_in()

    # Also check if token exists
    has_token = os.getenv('ROBINHOOD_TOKEN') is not None
    has_saved_token = S.rh_session.has_saved_token()

    return jsonify(
        {
            'logged_in': logged_in,
            'has_env_token': has_token,
            'has_saved_token': has_saved_token,
            'session': S.rh_session.login_life() if logged_in else None,
            # Progress of a login started from the Connect page (pending / needs_code / success / failed)
            'login': login,
        }
    )
