"""Connecting Robinhood Agentic Trading, where real orders go. Connecting alone never starts real trading."""

from urllib.parse import urlsplit

from flask import Blueprint, jsonify, redirect, request

from ..rh_agent import NOT_PERMITTED, AgentError
from ..rh_agent_login import LoginUnavailable, NotConnected, SignInFailed
from .auth import require_auth
from .context import S

bp = Blueprint('agent', __name__)

CALLBACK_PATH = '/robinhood-agent/callback'
# Robinhood sends the browser back to an address on the owner's own computer. When the dashboard runs
# elsewhere nothing answers there, and the owner pastes the address into the page instead.
ELSEWHERE_CALLBACK = f'http://127.0.0.1:47811{CALLBACK_PATH}'
TRY_LATER = 'Robinhood could not be reached. Try again in a few minutes.'
MAX_ADDRESS_LENGTH = 8000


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
    except NotConnected as e:
        return jsonify({'connected': False, 'permitted': True, 'message': str(e)})
    except LoginUnavailable:
        return jsonify({'connected': True, 'message': TRY_LATER})
    except AgentError as e:  # written by the bot or by Robinhood for its users, with the account number hidden
        return jsonify({'connected': True, 'message': f'{e}.'})


@bp.route('/api/robinhood-agent/connect', methods=['POST'])
@require_auth
def agent_connect():
    """Start a sign-in: {'url': where to sign in, 'paste': whether the owner has to paste the result}."""
    if not S.rh_agent.permitted:
        return _refuse(NOT_PERMITTED, 409)
    here = urlsplit(request.host_url)
    on_this_computer = here.hostname == '127.0.0.1' and not S.is_cloud
    callback = f'http://{here.netloc}{CALLBACK_PATH}' if on_this_computer else ELSEWHERE_CALLBACK
    try:
        url = S.rh_agent.login.begin(callback)
    except LoginUnavailable:
        return _refuse(TRY_LATER, 502)
    except SignInFailed as e:
        return _refuse(str(e), 502)
    return jsonify({'success': True, 'url': url, 'paste': not on_this_computer})


def _finish(address):
    """Complete a sign-in. Returns None or (message, status)."""
    if not S.rh_agent.permitted:
        return NOT_PERMITTED, 409
    try:
        S.rh_agent.login.finish(address)
    except LoginUnavailable:
        return TRY_LATER, 502
    except SignInFailed as e:
        return str(e), 400
    S.runner.record_event('connect', 'Robinhood connected for real orders')
    if S.autopilot:
        S.autopilot.retry_now()
    return None


@bp.route(CALLBACK_PATH)
@require_auth
def agent_callback():
    """Where Robinhood sends the browser after the sign-in, when the dashboard runs on this computer."""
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
