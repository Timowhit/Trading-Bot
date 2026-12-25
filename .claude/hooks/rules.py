"""
Pure rules for this repository's Claude Code hooks (.claude/settings.json), kept free of side
effects so tests/test_claude_hooks.py can check them. See docs/architecture/quality-gates.md.
"""

import os
import re

PRIVATE = re.compile(r'(^|/)(\.env(\.(?!example$)[^/]*)?|\.bot_secrets\.json.*)$|\.(sqlite3?|pickle)(-\w+)?$')

REMINDERS = (
    (
        r'^tradingbot/(strategy|engine|risk|backtest)\.py$',
        'Trading rules: the live loop, swing mode and backtests must stay the same (tests/test_swing.py). '
        'Differences are listed in docs/architecture/trading-engine.md.',
    ),
    (
        r'^tradingbot/bot\.py$',
        'Trading loop: no order while halted or without a real price. Cover the failure in '
        'tests/test_failure_modes.py (docs/architecture/failure-modes.md).',
    ),
    (
        r'^tradingbot/broker\.py$',
        'Broker: paper stays the default and only the owner turns on real orders. Treat every answer as possibly '
        'missing or malformed (docs/architecture/integrations.md).',
    ),
    (
        r'^tradingbot/settings\.py$',
        'Settings: each value needs a default, a range check, the Settings page and the README table; old files must '
        'still load. Change settings only through SettingsFile.update().',
    ),
    (
        r'^tradingbot/storage\.py$',
        "Database: the owner's file outlives every release. Schema changes are additive, safe to run twice and tested "
        'on an old database (docs/architecture/data-and-settings.md).',
    ),
    (
        r'^tradingbot/web/.*\.py$',
        'Routes: @require_auth or the reviewed list in tests/test_route_access.py; POST for changes; no exception '
        'text in answers (docs/architecture/web-and-security.md).',
    ),
    (
        r'^tradingbot/web/pwa\.py$',
        'Service worker: change CACHE_NAME when cached content changes meaning.',
    ),
    (
        r'^(templates/|static/)',
        'Pages: no inline script, handler or style; theme tokens only; labels on every control; check both themes and '
        'phone width.',
    ),
    (r'^(render\.yaml|\.env\.example)$', 'Environment variables: keep .env.example, render.yaml and README in step.'),
)


def project_path(project_dir, file_path):
    """The edited file relative to the project with forward slashes, or None when it is outside."""
    if not project_dir or not file_path:
        return None
    try:
        relative = os.path.relpath(os.path.join(project_dir, file_path), project_dir)
    except ValueError:  # another drive on Windows
        return None
    relative = relative.replace(os.sep, '/')
    return None if relative == '.' or relative.startswith('..') else relative


def edit_refusal(file):
    """Why this file must not be edited, or None."""
    if PRIVATE.search(file):
        return (
            f"{file} holds the owner's private data (credentials, session or trading history). "
            'Change the code that writes it, or ask the owner; tests use a temporary folder.'
        )
    if file == 'package-lock.json':
        return 'package-lock.json is written by npm: change package.json and run npm install.'
    return None


def edit_reminders(file):
    """Short reminders for a file whose changes reach other systems."""
    return [text for pattern, text in REMINDERS if re.search(pattern, file)]
