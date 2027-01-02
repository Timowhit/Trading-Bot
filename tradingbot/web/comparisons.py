"""JSON endpoints of the strategies side by side on the Performance page."""

from flask import Blueprint, jsonify, request

from .auth import require_auth
from .context import S

bp = Blueprint('comparisons', __name__)


@bp.route('/api/comparisons')
@require_auth
def api_comparisons():
    """The running comparison, earlier ones and the strategies a new one can use."""
    return jsonify(S.comparisons.report())


@bp.route('/api/comparisons', methods=['POST'])
@require_auth
def api_comparisons_start():
    """Start a comparison. Only ids come from the browser; `replace` ends the one that is running."""
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    problem = S.comparisons.start(data.get('strategies'), replace=data.get('replace') is True)
    if problem:
        return jsonify({'success': False, 'message': problem}), 400
    return jsonify({'success': True, 'message': 'The comparison has started.'})
