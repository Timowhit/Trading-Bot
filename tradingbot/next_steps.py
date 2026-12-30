"""
What the owner could do next, for the Home page. Pure: it reads settings and results that already exist.

A step only links to the page where the owner decides. Nothing here changes a setting or trades.
"""

from .settings import DAILY_STRATEGIES, stocks_from

MAX_STEPS = 3
# Below this the money sits in very few companies. The longer styles are left alone: one fund is a normal choice there.
FEW_STOCKS = 3


def _better_strategy(run):
    """The text for a recommended strategy: its yearly return next to the current one and buy and hold."""

    def a_year(part):
        stats = (run.get(part) or {}).get('stats')
        return f'{stats["annual_return"]:.1%}' if stats else None

    tested, current, held = a_year('tested'), a_year('current'), a_year('buy_and_hold')
    if not tested:
        return 'See the results and what would change.'
    compared = [f'{figure} {name}' for figure, name in ((current, 'for yours'), (held, 'for buy and hold')) if figure]
    against = f', against {" and ".join(compared)}' if compared else ''
    return f'On prices it had not seen it made {tested} a year{against}.'


def next_steps(settings, run, run_is_current, channels):
    """
    Args:
        settings: the settings in use
        run: the newest strategy test, or None
        run_is_current: False when the settings changed since that test, so it can't be applied
        channels: names of the notification channels that are set up

    Returns:
        At most MAX_STEPS dicts, most useful first: {'title', 'text', 'action': link text, 'href'}
    """
    steps = []
    if run and run.get('verdict') == 'switch' and run_is_current and run.get('counts', True):
        steps.append(
            {
                'title': 'A tested strategy fits your preferences better',
                'text': _better_strategy(run),
                'action': 'Review the change',
                'href': '/backtests',
            }
        )
    if not settings.get('max_daily_loss_pct'):
        steps.append(
            {
                'title': 'The daily loss limit is off',
                'text': 'With a limit, a bad day halts the bot until you press Resume.',
                'action': 'Set a limit',
                'href': '/settings#limits',
            }
        )
    if not channels:
        steps.append(
            {
                'title': 'Alerts are off',
                'text': 'Get a message when the bot trades, stops or hits a limit.',
                'action': 'Set up alerts',
                'href': '/settings#alerts',
            }
        )
    if not settings.get('auto_backtest', True):
        steps.append(
            {
                'title': 'Automatic strategy tests are off',
                'text': 'The bot can test your strategy against others after every trading day.',
                'action': 'Turn them on',
                'href': '/backtests#preferences',
            }
        )
    watched = len(stocks_from(settings))
    if watched < FEW_STOCKS and settings.get('strategy') not in DAILY_STRATEGIES:
        steps.append(
            {
                'title': f'The bot watches only {watched} {"stock" if watched == 1 else "stocks"}',
                'text': 'More stocks spread the risk. The bot can list some that suited your strategy.',
                'action': 'Find stocks and funds',
                'href': '/settings#watch',
            }
        )
    return steps[:MAX_STEPS]
