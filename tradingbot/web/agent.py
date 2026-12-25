"""Connecting Robinhood Agentic Trading, where real orders go. Connecting alone never starts real trading."""

import logging
from urllib.parse import urlsplit

from flask import Blueprint, jsonify, redirect, request

from ..rh_agent import NOT_PERMITTED, AgentError, NoAccount
from ..rh_agent_login import EXPIRED, REFUSED, WRONG_ADDRESS, LoginUnavailable, NotConnected, SignInFailed
from .auth import require_auth
from .context import S

log = logging.getLogger(__name__)

bp = Blueprint('agent', __name__)

CALLBACK_PATH = '/robinhood-agent/callback'
# Robinhood sends the browser back to the dashboard. A hosted one uses its own https address, which
# Robinhood must first allow for the owner's account. One opened over the home network can't be reached
# that way: nothing answers at the address below, and the owner pastes it into the page instead.
ELSEWHERE_CALLBACK = f'http://127.0.0.1:47811{CALLBACK_PATH}'
TRY_LATER = 'Robinhood could not be reached. Try again in a few minutes.'
MAX_ADDRESS_LENGTH = 8000

ADDRESS_NOT_ALLOWED = 'Robinhood did not accept the connection. Ask its support to allow this address: {}'
NO_ACCOUNT = 'Connected, but Robinhood has not opened a separate account for the bot yet.'
UNREADABLE = "Connected, but the bot's account could not be read, so no orders can be placed."
NOT_APPROVED_TEXT = 'Robinhood did not approve the connection. Start again.'
SIGN_IN_PROBLEMS = {
    REFUSED: 'Robinhood did not accept the connection. Try again later.',
    EXPIRED: 'This sign-in has expired. Start it again.',
    WRONG_ADDRESS: 'That address does not belong to this sign-in. Copy the whole address and try again.',
}


def _sign_in_problem(error):
    """What to tell the owner. Never the exception's own text."""
    return SIGN_IN_PROBLEMS.get(error.args[0], NOT_APPROVED_TEXT)


def _refuse(message, status):
    return jsonify({'success': False, 'message': message}), status


@bp.route('/api/robinhood-agent')
@require_auth
def agent_status():
    """Whether real orders are connected, and what the account behind them looks like."""
    problem = S.rh_agent.problem()
    if problem:
        return jsonify({'connected': False, 'permitted': S.rh_agent.permitted, 'message': problem})
    try:
        return jsonify({'connected': True, **S.rh_agent.overview()})
    except NotConnected:
        return jsonify({'connected': False, 'permitted': True, 'message': S.rh_agent.problem()})
    except LoginUnavailable:
        return jsonify({'connected': True, 'message': TRY_LATER})
    except NoAccount:
        return jsonify({'connected': True, 'message': NO_ACCOUNT})
    except AgentError as e:
        log.warning(f'Could not read the account for real orders: {e}')
        return jsonify({'connected': True, 'message': UNREADABLE})


@bp.route('/api/robinhood-agent/connect', methods=['POST'])
@require_auth
def agent_connect():
    """Start a sign-in: {'url': where to sign in, 'paste': whether the owner has to paste the result}."""
    if not S.rh_agent.permitted:
        return _refuse(NOT_PERMITTED, 409)
    here = urlsplit(request.host_url)
    paste = False
    if S.is_cloud:
        callback = f'https://{here.netloc}{CALLBACK_PATH}'
    elif here.hostname == '127.0.0.1':
        callback = f'http://{here.netloc}{CALLBACK_PATH}'
    else:
        callback, paste = ELSEWHERE_CALLBACK, True
    try:
        url = S.rh_agent.login.begin(callback)
    except LoginUnavailable:
        return _refuse(TRY_LATER, 502)
    except SignInFailed as e:
        refused_here = S.is_cloud and e.args[0] == REFUSED
        return _refuse(ADDRESS_NOT_ALLOWED.format(callback) if refused_here else _sign_in_problem(e), 502)
    return jsonify({'success': True, 'url': url, 'paste': paste})


def _finish(address):
    """Complete a sign-in. Returns None or (message, status)."""
    if not S.rh_agent.permitted:
        return NOT_PERMITTED, 409
    try:
        S.rh_agent.login.finish(address)
    except LoginUnavailable:
        return TRY_LATER, 502
    except SignInFailed as e:
        return _sign_in_problem(e), 400
    S.runner.record_event('connect', 'Robinhood connected for real orders')
    if S.autopilot:
        S.autopilot.retry_now()
    return None


@bp.route(CALLBACK_PATH)
@require_auth
def agent_callback():
    """Where Robinhood sends the browser after the sign-in, unless the owner has to paste the address."""
    failed = _finish(request.full_path)
    return redirect('/settings?robinhood=failed#realOrders' if failed else '/settings#realOrders')


@bp.route('/api/robinhood-agent/finish', methods=['POST'])
@require_auth
def agent_finish():
    """Complete a sign-in with the address the owner copied from the browser: {'address': ...}."""
    data = request.get_json(silent=True)
    address = data.get('address') if isinstance(data, dict) else None
    if not isinstance(address, str) or not 0 < len(address) <= MAX_ADDRESS_LENGTH:
        return _refuse('Paste the whole address from your browser', 400)
    failed = _finish(address.strip())
    if failed:
        return _refuse(*failed)
    return jsonify({'success': True, 'message': 'Connected. The bot still trades on paper until you switch.'})


@bp.route('/api/robinhood-agent/disconnect', methods=['POST'])
@require_auth
def agent_disconnect():
    """Forget the connection. Refused while the bot could have orders at Robinhood."""
    with S.paper_lock:
        open_orders = bool(S.runner.live.orders)
    if open_orders or (S.runner.running and S.runner.mode == 'LIVE'):
        return _refuse('Stop the bot and let its open orders finish first', 409)
    S.rh_agent.login.disconnect()
    S.runner.record_event('connect', 'Robinhood disconnected from real orders')
    return jsonify({'success': True, 'message': 'Disconnected. No real orders can be placed.'})
