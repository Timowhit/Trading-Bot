"""Stocks and funds that suited a strategy: the search on the Settings page and the card on Home."""

from flask import Blueprint, jsonify, request

from ..settings import stocks_from
from ..stock_ideas import IGNORED_DAYS
from .api import book_summary_now, check_symbols, merged_settings
from .auth import require_auth
from .context import S

CHANGED_BY = 'Added from the suggestion on Home'

bp = Blueprint('suggestions', __name__)


def _budget(settings):
    """The most dollars one purchase may cost now, or None when the portfolio's value isn't known or the
    bot buys parts of a share, so that no price is too high."""
    if settings.get('fractional_shares'):
        return None
    equity = book_summary_now(S.runner.book).get('equity')
    return equity * settings['max_cash_per_stock'] if equity else None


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
    problem = S.finder.start(settings, _budget(settings))
    if problem:
        return jsonify({'success': False, 'message': problem}), 409
    return jsonify({'success': True, 'message': 'Looking for stocks and funds'}), 202


@bp.route('/api/stock-idea')
@require_auth
def api_stock_idea():
    """{'idea': one stock or fund to add, or None, 'due': whether POST /api/stock-idea/look would search}."""
    return jsonify(S.ideas.current(S.settings.load()))


@bp.route('/api/stock-idea/look', methods=['POST'])
@require_auth
def api_stock_idea_look():
    """Look for ideas in the background with the saved settings, if that is due. It changes no setting."""
    settings = S.settings.load()
    return jsonify({'success': True, 'started': S.ideas.look(settings, _budget(settings))}), 202


@bp.route('/api/stock-idea', methods=['POST'])
@require_auth
def api_stock_idea_answer():
    """
    The owner's answer to the idea on the card: {"symbol": "GLD", "action": "add" or "ignore"}.
    Only the idea shown now can be added, and Robinhood is asked first whether it can be traded.
    """

    def refuse(message, status):
        return jsonify({'success': False, 'message': message}), status

    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    symbol, action = data.get('symbol'), data.get('action')
    if not isinstance(symbol, str) or action not in ('add', 'ignore'):
        return refuse('Send a symbol, and add or ignore', 400)
    idea = S.ideas.current(S.settings.load())['idea']
    if not idea or idea['symbol'] != symbol:
        return refuse('That suggestion is out of date. Reload the page.', 409)
    if action == 'ignore':
        S.ideas.ignore(symbol)
        return jsonify({'success': True, 'message': f'{symbol} will not be suggested for {IGNORED_DAYS} days.'})
    error, warning = check_symbols([symbol])
    if error or warning:  # the owner didn't type it, so don't add it unchecked
        return refuse(error or "Robinhood couldn't be asked whether it can be traded. Try again later.", 409)
    # The list as saved at that moment, so a change made meanwhile isn't lost
    S.settings.update(CHANGED_BY, stocks=lambda saved: list(dict.fromkeys([*stocks_from({'stocks': saved}), symbol])))
    return jsonify({'success': True, 'message': f'{symbol} is on your list. The bot buys it only on a buy signal.'})
