"""HTML pages. Each renders a template from templates/; the data comes from api.py."""

from flask import Blueprint, abort, redirect, render_template, request

from ..activity import GROUPS
from ..credentials import credentials_exist
from ..presets import MARKET_PRESETS
from ..settings import SYMBOL
from .auth import cloud_locked_response, is_auth_enabled, is_authenticated, require_auth
from .context import S

bp = Blueprint('pages', __name__)


@bp.route('/')
def dashboard():
    """
    Main dashboard page.

    URL: http://127.0.0.1:5000/

    If credentials are not configured, redirects to the setup page.
    If authentication is enabled and not logged in, redirects to login.
    On first visit (session), redirects to strategy selection.
    Otherwise returns the dashboard HTML.
    """
    # In the cloud, never serve anything without a dashboard password
    if S.is_cloud and not is_auth_enabled():
        return cloud_locked_response()

    # Check if credentials exist, redirect to setup if not
    if not credentials_exist(S.env_file_path):
        return redirect('/setup')

    # Check authentication - if password is set, require login
    if is_auth_enabled() and not is_authenticated():
        return redirect('/login')

    # Check if user wants to skip strategy selection
    skip_strategy = request.args.get('skip_strategy', '0')

    # Check if this is a fresh session that should show strategy selection
    if not S.runner.snapshot().get('strategy_shown_this_session') and skip_strategy != '1':
        S.runner.set(strategy_shown_this_session=True)
        return redirect('/select-strategy')

    return render_template('dashboard.html')


@bp.route('/select-strategy')
@require_auth
def strategy_select_page():
    """
    Strategy selection page shown on startup.

    URL: http://127.0.0.1:5000/select-strategy
    Allows user to choose between saved strategy or market-based presets.
    """
    # Check if credentials exist, redirect to setup if not
    if not credentials_exist(S.env_file_path):
        return redirect('/setup')

    return render_template('select_strategy.html', presets=MARKET_PRESETS)


@bp.route('/settings')
@require_auth
def settings_page():
    """
    Settings configuration page.

    URL: http://127.0.0.1:5000/settings
    Returns the settings HTML which allows users to configure
    stocks to monitor and trading parameters.
    """
    # Check if credentials exist, redirect to setup if not
    if not credentials_exist(S.env_file_path):
        return redirect('/setup')

    return render_template('settings.html')


@bp.route('/symbol/<symbol>')
@require_auth
def symbol_page(symbol):
    """One stock: price chart with the bot's trades, and what would trigger the next one."""
    symbol = symbol.upper()
    if not SYMBOL.fullmatch(symbol):
        abort(404)
    return render_template('symbol.html', symbol=symbol, mode=S.trading_mode)


@bp.route('/journal')
@require_auth
def journal_page():
    """Every trade the bot made, with the reason and realized P/L."""
    return render_template('journal.html', mode=S.trading_mode)


@bp.route('/activity')
@require_auth
def activity_page():
    """Every settings change, start, stop, halt, account switch and real order."""
    return render_template('activity.html', groups=GROUPS)


@bp.route('/performance')
@require_auth
def performance_page():
    """Equity curve, daily P/L, win rate, drawdown and per-stock results."""
    return render_template('performance.html', mode=S.trading_mode)
