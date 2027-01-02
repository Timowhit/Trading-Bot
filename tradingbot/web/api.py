"""JSON endpoints the pages call: bot control, settings, strategy, journal, performance."""

import datetime as dt
import logging
import os
import threading
import time

from flask import Blueprint, Response, jsonify, request

from ..activity import GROUPS, KINDS, describe_settings_change, present
from ..day_state import DayState
from ..engine import next_levels
from ..market_clock import ET, MarketClock
from ..notify import DEFAULT_TOGGLES as NOTIFY_SETTINGS
from ..paper_check import compare, latest_run
from ..performance import compare_with_benchmark, round_trips, summarize, trades_by_day
from ..presets import MARKET_PRESETS, PRESET_KEYS, preset_changes, preview_notes
from ..price_history import BENCHMARK
from ..secret_store import SECRET_KEYS
from ..settings import (
    PROTECTED_SETTINGS,
    is_swing,
    make_market_clock,
    paper_only_problem,
    stocks_from,
    style_name,
    validate_risk_settings,
)
from .auth import is_auth_enabled, require_auth
from .context import S

log = logging.getLogger(__name__)

bp = Blueprint('api', __name__)

ACTIVITY_PAGE = 50
MAX_ACTIVITY_PAGE = 200
MAX_PERIOD_DAYS = 3650


@bp.route('/api/market-condition')
@require_auth
def get_market_condition():
    """
    API endpoint to detect and return current market condition.

    URL: http://127.0.0.1:5000/api/market-condition
    Analyzes SPY performance and volatility to determine market state.
    """
    condition = S.regime.detect()
    return jsonify(condition)


@bp.route('/api/apply-strategy', methods=['POST'])
@require_auth
def apply_strategy_api():
    """
    API endpoint to apply a trading strategy preset.

    URL: http://127.0.0.1:5000/api/apply-strategy (POST only)
    Accepts strategy name and applies the corresponding preset settings.
    """
    try:
        data = request.json
        strategy = data.get('strategy', 'stagnant')

        if strategy == 'saved':
            # Keep existing settings, just mark that user chose saved
            applied_at = dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            S.settings.update(strategy_source='saved', strategy_applied_at=applied_at)
            return jsonify({'success': True, 'message': 'Saved strategy applied'})

        elif strategy in MARKET_PRESETS:
            # Merge, so risk limits, a kill-switch halt and PDT history survive a preset change
            changes = preset_changes(strategy)
            S.settings.update(**changes)
            return jsonify({'success': True, 'message': f'{strategy} preset applied', 'settings': changes})

        else:
            return jsonify({'success': False, 'message': 'Unknown strategy'})

    except Exception as e:
        log.exception(f'Applying strategy failed: {e}')
        return jsonify({'success': False, 'message': 'Could not apply the strategy. See the server log for details.'})


@bp.route('/api/presets')
def get_presets():
    """
    API endpoint to get all available market presets.

    URL: http://127.0.0.1:5000/api/presets
    Returns all preset configurations for display in UI.
    """
    return jsonify(MARKET_PRESETS)


def merged_settings(before, incoming):
    """
    (settings, allowed, error): `before` with what the browser may change, validated.
    Secrets and bot-managed state can't be set from the browser.
    """
    allowed = {k: v for k, v in incoming.items() if k not in SECRET_KEYS and k not in PROTECTED_SETTINGS}
    settings = {**before, **allowed}
    return settings, allowed, validate_risk_settings(settings)


@bp.route('/api/settings/preview', methods=['POST'])
@require_auth
def preview_settings():
    """
    What would change, without saving: {"preset": "bullish"} or {"settings": {...}}.
    Returns {"changes": [line], "notes": [line]}.
    """
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    preset, incoming = data.get('preset'), data.get('settings')
    if isinstance(preset, str) and preset in MARKET_PRESETS:
        incoming = {k: v for k, v in preset_changes(preset).items() if k in PRESET_KEYS}
    if not isinstance(incoming, dict):
        return jsonify({'success': False, 'message': 'Unknown preset'}), 400
    before = S.settings.load()
    after, _, error = merged_settings(before, incoming)
    if error:
        return jsonify({'success': False, 'message': error}), 400
    with S.paper_lock:
        held = list(S.runner.book.positions)
    return jsonify(
        {
            'success': True,
            'changes': describe_settings_change(before, after),
            'notes': preview_notes(before, after, held),
        }
    )


def check_symbols(symbols):
    """
    Ask Robinhood about symbols that are new on the list. Returns (error, warning): an error when
    one doesn't exist or can't be bought, a warning when Robinhood couldn't be asked.
    """
    problems = []
    for i, symbol in enumerate(symbols):
        try:
            problem = S.broker.symbol_problem(symbol)
        except Exception as e:  # stop at the first failure: each further one could take as long as a timeout
            log.warning(f'Could not check {symbol}: {e}')
            unchecked = ', '.join(symbols[i:])
            warning = f"Robinhood couldn't be asked whether these can be traded, so check the spelling: {unchecked}"
            return ' '.join(problems) or None, warning
        if problem:
            problems.append(problem)
    return ' '.join(problems) or None, None


@bp.route('/api/status')
@require_auth
def get_status():
    """Everything the dashboard shows: bot state, paper portfolio, market clock, risk settings."""
    settings = S.settings.load()
    data = S.runner.snapshot()
    data['mode'] = S.trading_mode
    data['paper'] = book_summary_now(S.paper)
    data['live'] = live_summary_now()
    data['automation'] = {
        'enabled': S.autopilot.enabled,
        'retry_in_seconds': round(S.autopilot.retry_in()),
    }
    data['robinhood_login'] = S.rh_session.login_life() if S.rh_session.logged_in else None
    data['market'] = make_market_clock(settings).status()
    data['halted'] = S.runner.halted(settings)
    data['buying_paused'] = S.runner.buying_paused()
    data['timeframe'] = 'swing' if is_swing(settings) else 'intraday'
    data['style'] = style_name(settings)
    data['swing_lead_minutes'] = settings.get('swing_decision_lead_minutes', 15)
    data['risk'] = {
        k: settings.get(k)
        for k in ('stop_loss_pct', 'take_profit_pct', 'max_daily_loss_pct', 'limit_offset_pct', 'pdt_guard')
    }
    return jsonify(data)


@bp.route('/api/settings', methods=['GET', 'POST'])
@require_auth
def handle_settings():
    """GET: current settings (no secrets). POST: merge and save settings from a JSON object."""
    if request.method == 'GET':
        settings = S.settings.load()
        for key in SECRET_KEYS + PROTECTED_SETTINGS:
            settings.pop(key, None)
        return jsonify(settings)
    incoming = request.json
    if not isinstance(incoming, dict):
        return jsonify({'success': False, 'message': 'Expected a JSON object'}), 400
    before = S.settings.load()
    settings, allowed, error = merged_settings(before, incoming)
    warning = None
    if not error:
        known = stocks_from(before)
        error, warning = check_symbols([s for s in dict.fromkeys(settings['stocks']) if s not in known])
    if error:
        return jsonify({'success': False, 'message': error}), 400
    # Write only what this request changed, so a kill switch pressed meanwhile isn't overwritten
    S.settings.update(**{k: v for k, v in settings.items() if k in allowed or before.get(k) != v})
    return jsonify({'success': True, 'warning': warning})


@bp.route('/api/bot/start', methods=['POST'])
@require_auth
def start_bot():
    """Start the trading bot and keep it running, also after a restart or an error."""
    started, message = S.autopilot.enable()
    return jsonify({'success': started, 'message': message})


@bp.route('/api/bot/halt', methods=['POST'])
@require_auth
def halt_bot():
    """Kill switch endpoint. The bot cancels its own open orders as it stops."""
    try:
        S.runner.halt('Kill switch pressed on the dashboard')
    except Exception:  # halt() has logged why
        message = (
            'The bot is stopped, but the halt could not be saved: it may trade again if the program restarts. '
            'Check that the disk is not full, then press the kill switch again.'
        )
        return jsonify({'success': False, 'message': message}), 500
    return jsonify({'success': True, 'message': 'Trading halted'})


@bp.route('/api/bot/resume', methods=['POST'])
@require_auth
def resume_bot():
    """Clear a halt so the bot can be started again."""
    S.runner.resume()
    return jsonify({'success': True, 'message': 'Halt cleared. You can start the bot again.'})


@bp.route('/api/bot/resume-buying', methods=['POST'])
@require_auth
def resume_buying():
    """Let the bot buy again after the portfolio fell as far as the owner accepts. It clears no halt."""
    if not S.runner.resume_buying():
        return jsonify({'success': False, 'message': 'New buys are not paused.'}), 409
    message = 'The bot may buy again. The next fall is measured from the value at its next check.'
    return jsonify({'success': True, 'message': message})


def book_summary_now(book):
    """
    A portfolio valued at live prices while the bot runs; otherwise at the last
    saved price for each position (so a stopped bot still shows a sensible value).
    """
    with S.paper_lock:
        if not book.initialized:
            return {'initialized': False}
        symbols = list(book.positions)
    prices = dict(S.runner.snapshot().get('prices') or {})
    missing = [s for s in symbols if not prices.get(s)]
    if missing:
        prices.update(S.store.last_prices(missing))
    with S.paper_lock:
        return book.summary(prices)


def live_summary_now():
    """What the bot has bought in the real account, and its orders still open there."""
    summary = book_summary_now(S.runner.live)
    summary['available'] = S.runner.order_problem() is None
    with S.paper_lock:
        summary['orders'] = [
            {key: order[key] for key in ('side', 'symbol', 'shares', 'limit', 'filled', 'placed_at')}
            for order in S.runner.live.orders
        ]
    return summary


# Typed by the user to switch to the real account, so it can't happen by a stray click
REAL_MONEY_CONFIRMATION = 'REAL MONEY'
MAX_LIVE_CAPITAL = 1_000_000


@bp.route('/api/trading-mode', methods=['POST'])
@require_auth
def set_trading_mode():
    """
    Choose paper or the real account: {"mode": "paper"} or
    {"mode": "live", "confirm": "REAL MONEY", "max_capital": 500}. The only place that writes trading_mode.
    """

    def refuse(message, status=400):
        return jsonify({'success': False, 'message': message}), status

    data = request.get_json(silent=True)
    mode = data.get('mode') if isinstance(data, dict) else None
    if mode not in ('paper', 'live'):
        return refuse('mode must be "paper" or "live"')
    if S.runner.running:
        return refuse('Stop the bot before switching accounts', 409)

    if mode == 'paper':
        S.settings.update(trading_mode='paper')
        S.runner.record_event('mode', 'Paper trading')
        held = ', '.join(S.runner.live.positions)
        note = f' The bot no longer watches the shares it bought in your real account: {held}.' if held else ''
        return jsonify({'success': True, 'message': f'Now trading on paper.{note}'})

    problem = S.runner.order_problem()
    if problem:
        return refuse(problem, 409)
    if not is_auth_enabled():
        return refuse('Set a dashboard password before trading your real account', 403)
    if data.get('confirm') != REAL_MONEY_CONFIRMATION:
        return refuse(f'Type {REAL_MONEY_CONFIRMATION} to confirm')
    try:
        capital = float(data.get('max_capital'))
    except (TypeError, ValueError):
        return refuse('Enter how much real money the bot may use')
    if not 1 <= capital <= MAX_LIVE_CAPITAL:
        return refuse(f'The amount must be between $1 and ${MAX_LIVE_CAPITAL:,}')
    if not S.settings.load().get('max_daily_loss_pct'):
        return refuse('Set a daily loss limit in Settings before trading your real account')
    problem = paper_only_problem({**S.settings.load(), 'trading_mode': 'live'})
    if problem:
        return refuse(problem)

    with S.paper_lock:
        if capital != S.runner.live.starting_cash:
            S.runner.live.set_allocation(capital, MarketClock.now())
            DayState(S.store, 'LIVE').forget_equity()  # the loss limit is measured on this amount
    S.settings.update(trading_mode='live')
    S.runner.record_event('mode', f'Real account, up to ${capital:,.2f}')
    return jsonify(
        {
            'success': True,
            'message': f'Now set to your real account, using up to ${capital:,.2f}. Press Start to begin trading.',
        }
    )


@bp.route('/api/activity')
@require_auth
def api_activity():
    """
    The activity record, newest first: settings changes, starts, stops, halts, account switches
    and real orders. ?group= filters, ?before=<id> continues after the last event shown.
    """
    group = request.args.get('group')
    kinds = [kind for kind, (_, of) in KINDS.items() if of == group] if group in GROUPS else None
    limit = max(1, min(request.args.get('limit', ACTIVITY_PAGE, type=int), MAX_ACTIVITY_PAGE))
    before = request.args.get('before', type=int)
    events = S.store.events(limit=limit + 1, kinds=kinds, before_id=before)  # one extra: is there more?
    return jsonify({'events': [present(event) for event in events[:limit]], 'more': len(events) > limit})


def _journal_filters():
    try:
        limit = max(1, min(int(request.args.get('limit', 500)), 5000))
    except ValueError:
        limit = 500
    side = (request.args.get('side') or '').upper()
    return {
        'limit': limit,
        'symbol': (request.args.get('symbol') or '').strip().upper() or None,
        'side': side if side in ('BUY', 'SELL') else None,
    }


@bp.route('/api/journal')
@require_auth
def api_journal():
    return jsonify({'trades': S.store.trades(**_journal_filters())})


def _csv_cell(value):
    """Neutralize spreadsheet formulas (=, +, -, @) in exported text."""
    text = '' if value is None else str(value)
    if text and text[0] in '=+-@' and not text.replace('.', '', 1).lstrip('-').isdigit():
        return "'" + text
    return text


@bp.route('/api/journal.csv')
@require_auth
def api_journal_csv():
    import csv
    import io

    out = io.StringIO()
    writer = csv.writer(out)
    columns = ['ts', 'symbol', 'side', 'shares', 'price', 'pnl', 'avg_cost', 'reason', 'mode']
    writer.writerow(columns)
    for trade in reversed(S.store.trades(**{**_journal_filters(), 'limit': 100_000})):
        writer.writerow([_csv_cell(trade.get(c)) for c in columns])
    return Response(
        out.getvalue(), mimetype='text/csv', headers={'Content-Disposition': 'attachment; filename=trade_journal.csv'}
    )


CLOSED_TRADES_SHOWN = 50


def _performance_since():
    """When the period asked for with ?days= starts, or None for all time."""
    days = request.args.get('days', 0, type=int)
    return MarketClock.now() - dt.timedelta(days=days) if 0 < days <= MAX_PERIOD_DAYS else None


def _starting_cash():
    """What the book in use started with, or None if it hasn't."""
    with S.paper_lock:
        return S.runner.book.starting_cash if S.runner.book.initialized else None


@bp.route('/api/performance')
@require_auth
def api_performance():
    """Figures for one account and period: totals, equity curve, daily results and closed trades."""
    since = _performance_since()
    curve = S.store.equity_curve(S.trading_mode, since=since)
    journal = S.store.trades(limit=100_000, mode=S.trading_mode)
    trades = [t for t in journal if not since or dt.datetime.fromisoformat(t['ts']) >= since]
    closed, opened = round_trips(journal[::-1])
    closed = [t for t in closed if not since or dt.datetime.fromisoformat(t['closed']) >= since]
    summary = book_summary_now(S.runner.book)
    stats = summarize(trades, curve, starting_cash=None if since else _starting_cash())
    # Keep the chart light: at most ~600 points
    step = max(1, len(curve) // 600)
    points = curve[::step]
    if curve and points[-1] is not curve[-1]:
        points.append(curve[-1])
    return jsonify(
        {
            'mode': S.trading_mode,
            'stats': stats,
            'paper': summary,
            'equity_curve': [{'ts': r['ts'], 'equity': r['equity']} for r in points],
            'closed_trades': closed[::-1][:CLOSED_TRADES_SHOWN],
            'closed_total': len(closed),
            'opened': opened,
        }
    )


@bp.route('/api/performance/benchmark')
@require_auth
def api_performance_benchmark():
    """
    The bot next to the same money in SPY, day by day. Apart from /api/performance, because it may
    have to wait for Robinhood. `comparison` is null when there is nothing to compare; `message` says why.
    """
    closes = S.price_history.closes(BENCHMARK, S.settings.load().get('extra_market_holidays') or [])
    comparison = compare_with_benchmark(
        S.store.equity_curve(S.trading_mode), closes, _starting_cash(), since=_performance_since()
    )
    message = None
    if not closes:
        message = f'{BENCHMARK} prices could not be loaded. They need a working Robinhood connection.'
    elif not comparison:
        message = 'Nothing to compare yet. The first comparison appears after a finished trading day.'
    return jsonify({'symbol': BENCHMARK, 'comparison': comparison, 'message': message})


@bp.route('/api/performance/paper-check')
@require_auth
def api_paper_check():
    """The paper trades next to a backtest of the same days, stocks and settings. May wait for Robinhood."""
    holidays = S.settings.load().get('extra_market_holidays') or []
    days = S.store.paper_days()
    run = latest_run(days)
    closes = {symbol: S.price_history.closes(symbol, holidays) for symbol in (run[0][1]['stocks'] if run else [])}
    report = compare(days, S.store.trades(limit=100_000, mode='PAPER'), closes, MarketClock(extra_holidays=holidays))
    log.info(
        f'Paper run against backtest: {report["status"]}, {report["days"]} trading days '
        f'({report["first_day"]} to {report["last_day"]}), {report["paper_trades"]} paper trades, '
        f'{report["backtest_trades"]} in the backtest, {report["matched"]} in both'
    )
    return jsonify(report)


SYMBOL_TRADES_SHOWN = 200


def _symbol_trades(symbol, limit=SYMBOL_TRADES_SHOWN):
    return S.store.trades(limit=limit, symbol=symbol, mode=S.trading_mode)


def _is_known(symbol, settings):
    """On the list, held, or traded before: other symbols are not looked up, so a link can't fill the database."""
    with S.paper_lock:
        held = symbol in S.runner.book.positions
    return held or symbol in stocks_from(settings) or bool(_symbol_trades(symbol, 1))


def _unknown_symbol(symbol):
    return jsonify({'message': f"The bot doesn't watch {symbol} and has never traded it."}), 404


@bp.route('/api/symbol/<symbol>')
@require_auth
def api_symbol(symbol):
    """One stock: the bot's position, the prices it would act at, its last decision and its trades."""
    symbol = symbol.upper()
    settings = S.settings.load()
    if not _is_known(symbol, settings):
        return _unknown_symbol(symbol)
    state = S.runner.snapshot()
    newest = S.store.newest_price(symbol)
    price = newest['price'] if newest else None
    with S.paper_lock:
        shares, avg_cost = S.runner.book.shares(symbol), S.runner.book.avg_cost(symbol)
    trigger = (state.get('triggers') or {}).get(symbol)
    trades = _symbol_trades(symbol, 100_000)
    closed, opened = round_trips(trades[::-1])
    position = None
    if shares > 0:
        position = {
            'shares': shares,
            'avg_cost': avg_cost,
            'value': shares * price if price else None,
            'pnl': shares * (price - avg_cost) if price else None,
            'opened': opened.get(symbol),
        }
    return jsonify(
        {
            'symbol': symbol,
            'watched': symbol in stocks_from(settings),
            'running': S.runner.running,
            'price': newest,
            'last_check': state.get('last_tick'),
            'trigger': trigger,
            'decision': (state.get('decisions') or {}).get(symbol),
            'levels': next_levels(price, avg_cost if shares > 0 else None, trigger, settings),
            'position': position,
            'realized_pnl': round(sum(t['pnl'] or 0 for t in trades), 2),
            'closed_total': len(closed),
            'wins': sum(1 for t in closed if t['pnl'] > 0),
            'trades': trades[:SYMBOL_TRADES_SHOWN],
            'trades_total': len(trades),
        }
    )


@bp.route('/api/symbol/<symbol>/prices')
@require_auth
def api_symbol_prices(symbol):
    """
    The stock's daily closes, plus the newest price the bot saw if that is from a later day, and the
    bot's trades per day. Apart from /api/symbol, because it may have to wait for Robinhood.
    """
    symbol = symbol.upper()
    settings = S.settings.load()
    if not _is_known(symbol, settings):
        return _unknown_symbol(symbol)
    closes = S.price_history.closes(symbol, settings.get('extra_market_holidays') or [])
    points = [{'day': day.isoformat(), 'price': close} for day, close in closes]
    newest = S.store.newest_price(symbol)
    if points and newest:
        day = dt.datetime.fromisoformat(newest['ts']).astimezone(ET).date().isoformat()
        if day > points[-1]['day']:
            points.append({'day': day, 'price': newest['price']})
    message = None if points else 'Daily prices could not be loaded. They need a working Robinhood connection.'
    return jsonify({'points': points, 'marks': trades_by_day(_symbol_trades(symbol, 100_000)), 'message': message})


@bp.route('/api/paper/reset', methods=['POST'])
@require_auth
def api_paper_reset():
    """Start the paper portfolio over: clears paper trades and equity history."""
    if S.runner.running:
        return jsonify({'success': False, 'message': 'Stop the bot before resetting the paper portfolio'}), 409
    data = request.json or {}
    try:
        starting = float(data.get('starting_cash') or S.settings.load().get('paper_starting_cash') or 10_000)
    except (TypeError, ValueError):
        return jsonify({'success': False, 'message': 'starting_cash must be a number'}), 400
    if not 100 <= starting <= 100_000_000:
        return jsonify({'success': False, 'message': 'starting_cash must be between 100 and 100,000,000'}), 400
    with S.paper_lock:
        S.paper.reset(starting, MarketClock.now())
    S.runner.clear_paper_view()
    S.runner.record_event('reset', f'Started over with ${starting:,.2f}')
    return jsonify({'success': True, 'message': f'Paper portfolio reset to ${starting:,.2f}'})


@bp.route('/healthz')
def healthz():
    """Health check for hosting platforms and uptime monitors. No auth, no account data."""
    return jsonify({'status': 'ok', 'bot_running': S.runner.running})


@bp.route('/api/bot/stop', methods=['POST'])
@require_auth
def stop_bot():
    """Stop the bot after its current step, and keep it stopped."""
    sent, message = S.autopilot.disable()
    return jsonify({'success': sent, 'message': message})


@bp.route('/api/shutdown', methods=['POST'])
@require_auth
def shutdown_server():
    """
    Shut down the whole local server (stops the bot first).
    Disabled in the cloud, where the host manages the process.
    """
    if S.is_cloud:
        return jsonify({'success': False, 'message': 'Shutdown is disabled in cloud mode'}), 403
    S.runner.stop_event.set()

    def shutdown():
        time.sleep(0.5)  # Brief delay to allow response to be sent
        os._exit(0)  # Force exit the entire program

    threading.Thread(target=shutdown, daemon=True).start()
    return jsonify({'success': True, 'message': 'Server shutting down'})


@bp.route('/api/refresh')
@require_auth
def refresh_data():
    """
    Fetch the real account's cash, holdings, prices and options from Robinhood
    into the dashboard state. Works whether or not the bot is running.
    """
    try:
        if not (os.getenv('ROBINHOOD_USERNAME') and os.getenv('ROBINHOOD_PASSWORD')):
            return jsonify(
                {'success': False, 'error': 'Missing ROBINHOOD_USERNAME or ROBINHOOD_PASSWORD environment variables'}
            ), 400
        if not S.rh_session.ensure_logged_in():
            return jsonify(
                {
                    'success': False,
                    'error': 'Not logged into Robinhood. Click "Connect Robinhood" to authenticate.',
                    'needs_auth': True,
                }
            ), 401

        log.debug('Fetching account profile...')
        try:
            account = S.broker.account()
        except Exception as e:
            log.error(f'Robinhood refused the account request: {e}')
            S.rh_session.forget()  # probably expired: the next try checks, and Connect Robinhood works again
            return jsonify({'success': False, 'error': 'Failed to fetch account profile'}), 500

        configured_stocks = stocks_from(S.settings.load())
        holdings, holdings_info = S.broker.holdings_detail(configured_stocks)
        prices = S.broker.latest_prices(list(holdings))
        options_data = S.broker.options_positions()

        S.runner.update(
            holdings=holdings, prices=prices, cash=account['cash'], equity=account['equity'], options=options_data
        )
        S.runner.set(holdings_info=holdings_info, configured_stocks=configured_stocks)
        return jsonify({'success': True, 'message': f'Found {len(options_data)} options'})

    except Exception as e:
        log.exception(f'Refresh failed: {e}')
        return jsonify({'error': 'Could not refresh account data. See the server log for details.'}), 500


@bp.route('/api/notifications')
@require_auth
def notifications_status():
    """Which channels are configured (names only, never URLs or tokens) and which events are on."""
    settings = S.settings.load()
    return jsonify(
        {
            'channels': S.notifier.channel_names(),
            'events': {key: bool(settings.get(key, True)) for key in NOTIFY_SETTINGS},
            'last_result': S.notifier.last_result,
        }
    )


@bp.route('/api/notifications/test', methods=['POST'])
@require_auth
def notifications_test():
    """Send a test message to every configured channel right away."""
    if not S.notifier.enabled:
        return jsonify(
            {
                'success': False,
                'message': 'No notification channel is set up. '
                'Add NOTIFY_* environment variables (see .env.example) and restart.',
            }
        ), 400
    results = S.notifier.send_now('✅ Trading bot test', f'Notifications are working. Mode: {S.trading_mode}.')
    failed = [name for name, error in results if error]
    sent = [name for name, error in results if not error]
    if failed:
        return jsonify(
            {
                'success': False,
                'sent': sent,
                'failed': failed,
                'message': f'Failed: {", ".join(failed)}. See the server log for details.',
            }
        ), 502
    return jsonify({'success': True, 'sent': sent, 'message': f'Sent to {", ".join(sent)}'})
