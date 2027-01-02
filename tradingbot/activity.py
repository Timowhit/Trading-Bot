"""
The activity record in words: what each kind of event is called and what a settings change did.

Events are stored by Store.record_event(). Settings changes arrive through SettingsFile.on_change,
so every change made with SettingsFile.update() is recorded, whoever made it.
"""

from .preferences import DECISION_PERIODS, GOALS, HORIZONS, RISK_PROFILES
from .settings import PROTECTED_SETTINGS
from .strategy import STRATEGIES

# kind: (title for the user, group for the filter on the Activity page)
KINDS = {
    'settings': ('Settings changed', 'settings'),
    'auto_on': ('Automatic trading turned on', 'bot'),
    'auto_off': ('Automatic trading turned off', 'bot'),
    'start': ('Bot started', 'bot'),
    'stop': ('Bot stopped', 'bot'),
    'problem': ('Bot could not start', 'bot'),
    'halt': ('Trading halted', 'bot'),
    'resume': ('Halt cleared', 'bot'),
    'pause_buys': ('New buys paused', 'bot'),
    'resume_buys': ('New buys allowed again', 'bot'),
    'mode': ('Account switched', 'account'),
    'login': ('Robinhood login', 'account'),
    'connect': ('Real orders connection', 'account'),
    'reset': ('Paper portfolio reset', 'account'),
    'order': ('Order sent', 'orders'),
    'cancel': ('Order cancelled', 'orders'),
    'refused': ('Order refused', 'orders'),
    'reconciled': ('Shares sold by hand', 'orders'),
}

GROUPS = {'settings': 'Settings', 'bot': 'Starts, stops and halts', 'account': 'Accounts', 'orders': 'Real orders'}

MAX_VALUE_LENGTH = 60  # a longer text value is cut

EMPTY = (None, '', [], {})  # all mean "nothing chosen"; the page sends {} the first time it saves

# Recorded as their own event, or a side effect of another change
NOT_DESCRIBED = PROTECTED_SETTINGS + ('strategy_source', 'strategy_applied_at', 'preset_applied_at', 'password_skipped')


def _plain(value):
    if isinstance(value, bool):
        return 'on' if value else 'off'
    if value is None or value == '':
        return 'none'
    text = f'{value:g}' if isinstance(value, float) else str(value)
    return text if len(text) <= MAX_VALUE_LENGTH else text[: MAX_VALUE_LENGTH - 1] + '…'


def _percent(value):
    return f'{value * 100:.4g}%'


def _percent_or_off(value):
    return _percent(value) if value else 'off'


def _drawdown(value):
    return "the risk preference's own limit" if value is None else _percent(value)


def _seconds(value):
    return f'{value:g} seconds'


def _strategy(value):
    return STRATEGIES.get(value, _plain(value))


def _strategies(value):
    return 'all' if value is None else ', '.join(_strategy(name) for name in value) or 'none'


# key: (label, how to show the value). A key that is missing here is recorded by name, without its value.
LABELS = {
    'trading_buffer': ('Trading buffer', _percent),
    'sma_window': ('SMA window', _plain),
    'max_cash_per_stock': ('Maximum cash per stock', _percent),
    'min_shares_to_buy': ('Minimum shares to buy', _plain),
    'fractional_shares': ('Fractional shares', _plain),
    'check_interval': ('Check interval', _seconds),
    'auto_refresh': ('Dashboard refresh', _plain),
    'refresh_interval': ('Dashboard refresh interval', _seconds),
    'market_open_hour': ('Market open hour', _plain),
    'market_open_minute': ('Market open minute', _plain),
    'market_close_hour': ('Market close hour', _plain),
    'market_close_minute': ('Market close minute', _plain),
    'save_graphs': ('Save graphs', _plain),
    'verbose_logging': ('Detailed logging', _plain),
    'limit_offset_pct': ('Limit order offset', _percent),
    'stop_loss_pct': ('Stop-loss', _percent_or_off),
    'take_profit_pct': ('Take-profit', _percent_or_off),
    'max_invested_pct': ('Most invested in total', _percent),
    'max_similar_pct': ('Most in stocks that move together', _percent),
    'max_daily_loss_pct': ('Daily loss limit', _percent_or_off),
    'pdt_guard': ('Day-trade guard', _plain),
    'paper_starting_cash': ('Paper starting cash', _plain),
    'strategy': ('Strategy', _strategy),
    'rsi_period': ('RSI period', _plain),
    'rsi_buy_below': ('Buy when RSI below', _plain),
    'rsi_sell_above': ('Sell when RSI above', _plain),
    'bb_period': ('Band period', _plain),
    'bb_std': ('Band width', _plain),
    'cross_fast': ('Fast average', _plain),
    'cross_slow': ('Slow average', _plain),
    'macd_fast': ('MACD fast EMA', _plain),
    'macd_slow': ('MACD slow EMA', _plain),
    'macd_signal': ('MACD signal line', _plain),
    'trend_slow': ('Slow average (stay invested)', _plain),
    'trend_buffer': ('Sell this far below the slow average', _percent),
    'trend_rebound': ('Buy back after a rebound of', _percent_or_off),
    'core_pct': ('Core always held', _percent),
    'mid_term_days': ('Mid-term comparison days', _plain),
    'mid_term_buffer': ('Mid-term sell buffer', _percent),
    'long_term_days': ('Long-term comparison days', _plain),
    'long_term_buffer': ('Long-term sell buffer', _percent),
    'timeframe': ('Trading style', _plain),
    'swing_sma_days': ('Swing SMA days', _plain),
    'swing_buffer': ('Swing buffer', _percent),
    'swing_decision_lead_minutes': ('Minutes before the close to decide', _plain),
    'notify_trades': ('Notify about trades', _plain),
    'notify_halts': ('Notify about halts', _plain),
    'notify_errors': ('Notify about errors', _plain),
    'notify_daily_summary': ('Notify with a daily summary', _plain),
    'notify_strategy': ('Notify about strategy changes', _plain),
    'suggest_stocks': ('Suggest stocks on Home', _plain),
    'auto_backtest': ('Automatic backtests', _plain),
    'auto_apply_backtest': ('Switch strategy after a backtest', _plain),
    'preset_applied': ('Preset', _plain),
}

PREFERENCE_LABELS = {
    'goal': ('Goal preference', lambda value: GOALS[value]),
    'risk_tolerance': ('Risk preference', lambda value: RISK_PROFILES[value]['label']),
    'horizon': ('Holding time preference', lambda value: HORIZONS[value]['label']),
    'max_drawdown_pct': ('Largest fall accepted', _drawdown),
    'strategies': ('Strategies to consider', _strategies),
    'confidence': ('How sure before switching', _percent),
    'decide_every': ('How often to consider a switch', lambda value: DECISION_PERIODS[value][0]),
}


def _change(label, show, old, new):
    try:
        return f'{label}: {show(old)} to {show(new)}'
    except (AttributeError, KeyError, TypeError, ValueError):  # a value edited by hand into something odd
        return f'{label} changed'


def _membership(label, old, new):
    """'Stocks: added A, B; removed C', or None when only the order changed."""
    added = [_plain(item) for item in new if item not in old]
    removed = [_plain(item) for item in old if item not in new]
    parts = [f'{word} {", ".join(items)}' for word, items in (('added', added), ('removed', removed)) if items]
    return f'{label}: {" and ".join(parts)}' if parts else None


def _presets(old, new):
    names = {key: str(preset.get('name', key)) for key, preset in {**(old or {}), **(new or {})}.items()}
    old, new = old or {}, new or {}
    moved = _membership('Your presets', [names[k] for k in old], [names[k] for k in new])
    edited = [_plain(names[k]) for k in new if k in old and old[k] != new[k]]
    return ', '.join(filter(None, [moved, f'Preset edited: {", ".join(edited)}' if edited else None]))


def describe_settings_change(before, after):
    """One line per setting that differs between two full settings dicts; bot-managed keys are left out."""
    lines = []
    for key in {**before, **after}:
        old, new = before.get(key), after.get(key)
        if old == new or (old in EMPTY and new in EMPTY) or key in NOT_DESCRIBED:
            continue
        try:
            if key == 'stocks':
                lines.append(_membership('Stocks', old or [], new or []) or 'Stocks: new order')
            elif key == 'extra_market_holidays':
                lines.append(_membership('Extra market holidays', old or [], new or []) or 'Holidays: new order')
            elif key == 'custom_presets':
                lines.append(_presets(old, new) or 'Your presets changed')
            elif key == 'preferences':
                lines += [
                    _change(label, show, old.get(name), new.get(name))
                    for name, (label, show) in PREFERENCE_LABELS.items()
                    if old.get(name) != new.get(name)
                ]
            elif key in LABELS:
                lines.append(_change(*LABELS[key], old, new))
            else:
                lines.append(f'{_plain(key)} changed')
        except (AttributeError, TypeError):
            lines.append(f'{_plain(key)} changed')
    return lines


def change_events(before, after, changed_by=''):
    """
    The events that one settings update amounts to.

    Halts and account switches record themselves, with their reason or amount.

    Args:
        before, after: full settings, defaults included
        changed_by: who made the change when it was not the user on the Settings page

    Returns:
        [(kind, detail)], empty when nothing worth recording changed
    """
    events = []
    halted_now = after.get('trading_halted') and not before.get('trading_halted')
    automation = after.get('automation_enabled')
    if automation != before.get('automation_enabled') and automation is not None and not halted_now:
        events.append(('auto_on' if automation else 'auto_off', ''))
    lines = describe_settings_change(before, after)
    if lines:
        by = f'{changed_by}. ' if changed_by else ''
        events.append(('settings', by + '; '.join(lines)))
    return events


def present(event):
    """A stored event with its title and group added, for the browser."""
    title, group = KINDS.get(event['kind'], (event['kind'], ''))
    return {**event, 'title': title, 'group': group}
