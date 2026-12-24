"""Backtests page and its JSON endpoints: latest result, history, run now, apply."""

from flask import Blueprint, jsonify, redirect, render_template, request

from ..autotest import CannotApply, apply_recommendation, settings_hash
from ..credentials import credentials_exist
from ..preferences import HORIZONS, RISK_PROFILES, preferences_from
from ..strategy import STRATEGIES
from .auth import require_auth
from .context import S

bp = Blueprint('backtests', __name__)

HISTORY_ROWS = 30


@bp.route('/backtests')
@require_auth
def backtests_page():
    """How the strategy and its alternatives did, and the preferences that steer the tests."""
    if not credentials_exist(S.env_file_path):
        return redirect('/setup')
    return render_template(
        'backtests.html',
        risk_profiles=RISK_PROFILES,
        horizons=HORIZONS,
        strategies=STRATEGIES,
    )


@bp.route('/api/backtests')
@require_auth
def api_backtests():
    """The newest run in full, older ones in brief, and the preferences in use."""
    settings = S.settings.load()
    latest = S.store.latest_backtest()
    return jsonify(
        {
            'latest': latest,
            # False: the settings changed since that run, so it can't be applied any more
            'latest_is_current': bool(latest) and latest['settings_hash'] == settings_hash(settings),
            'history': S.store.backtest_history(HISTORY_ROWS),
            'preferences': preferences_from(settings),
            'auto_backtest': bool(settings.get('auto_backtest', True)),
            'auto_apply_backtest': bool(settings.get('auto_apply_backtest', True)),
            'status': S.tester.status(),
        }
    )


@bp.route('/api/backtests/run', methods=['POST'])
@require_auth
def api_backtests_run():
    """Start a test now. It takes a few seconds; the page polls /api/backtests."""
    if not S.tester.request():
        return jsonify({'success': False, 'message': 'A test is already running'}), 409
    return jsonify({'success': True, 'message': 'Test started'}), 202


@bp.route('/api/backtests/apply', methods=['POST'])
@require_auth
def api_backtests_apply():
    """Use a run's recommended strategy. The settings come from the saved run, never from the browser."""
    data = request.get_json(silent=True)
    run_id = data.get('run_id') if isinstance(data, dict) else None
    if isinstance(run_id, bool) or not isinstance(run_id, int):
        return jsonify({'success': False, 'message': 'run_id must be a whole number'}), 400
    run = S.store.backtest(run_id)
    if not run:
        return jsonify({'success': False, 'message': 'That test no longer exists'}), 404
    try:
        apply_recommendation(S.settings, S.store, run)
    except CannotApply as e:
        return jsonify({'success': False, 'message': str(e)}), 409
    return jsonify({'success': True, 'message': f'Now using: {run["recommendation"]["description"]}'})
