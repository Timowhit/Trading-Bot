"""Stocks and funds that suited a strategy: start a search, read its result. Changes no setting."""

from flask import Blueprint, jsonify, request

from .api import book_summary_now, merged_settings
from .auth import require_auth
from .context import S

bp = Blueprint('suggestions', __name__)


@bp.route('/api/suggestions')
@require_auth
def api_suggestions():
    """{'running', 'error', 'result'} of the last search since the program started."""
    return jsonify(S.finder.status())


@bp.route('/api/suggestions', methods=['POST'])
@require_auth
def api_suggestions_start():
    """
    Look for stocks that suit {"settings": {...}}: the form as it is filled in, saved or not.
    It takes up to a minute; the page polls the GET.
    """
    data = request.get_json(silent=True)
    incoming = data.get('settings', {}) if isinstance(data, dict) else None
    if not isinstance(incoming, dict):
        return jsonify({'success': False, 'message': 'settings must be an object'}), 400
    settings, _, error = merged_settings(S.settings.load(), incoming)
    if error:
        return jsonify({'success': False, 'message': error}), 400
    equity = book_summary_now(S.runner.book).get('equity')
    budget = equity * settings['max_cash_per_stock'] if equity else None
    problem = S.finder.start(settings, budget)
    if problem:
        return jsonify({'success': False, 'message': problem}), 409
    return jsonify({'success': True, 'message': 'Looking for stocks and funds'}), 202
