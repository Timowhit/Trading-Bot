"""The layer rules in CLAUDE.md, checked by reading the source instead of trusting review."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / 'tradingbot'
SOURCES = sorted(PACKAGE.rglob('*.py'))
# Decisions and calculations: the same input always gives the same answer
PURE = ('strategy', 'engine', 'risk', 'performance', 'next_steps')
IMPURE_IMPORTS = {'flask', 'sqlite3', 'socket', 'urllib', 'requests', 'robin_stocks', 'os', 'random', 'time'}
# robin_stocks is handed in by the entry point; only the backtester's history download imports it
ROBIN_STOCKS_ALLOWED = {'backtest.py'}
# robin_stocks' order functions and Robinhood Agentic Trading's order tools; not the bot's own order list
ORDER_CALLS = ('order_buy', 'order_sell', 'rh.orders.', 'cancel_stock_order', '_equity_order')
BROKER_FILES = {'broker.py', 'rh_agent.py'}


def imported_modules(path):
    """Top-level names of every absolute import in a file, including ones inside functions."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
        if isinstance(node, ast.Import):
            found |= {alias.name.split('.')[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            found.add(node.module.split('.')[0])
    return found


def is_web(path):
    return (PACKAGE / 'web') in path.parents


def test_sources_are_found():
    assert len(SOURCES) > 20


def test_only_the_web_package_imports_flask():
    offenders = [p.name for p in SOURCES if not is_web(p) and 'flask' in imported_modules(p)]
    assert not offenders


def test_only_storage_talks_to_the_database():
    offenders = [p.name for p in SOURCES if p.name != 'storage.py' and 'sqlite3' in imported_modules(p)]
    assert not offenders


def test_robin_stocks_is_not_imported_outside_the_allowed_files():
    users = {p.name for p in SOURCES if 'robin_stocks' in imported_modules(p)}
    assert users <= ROBIN_STOCKS_ALLOWED


def test_orders_are_sent_only_from_the_broker_files():
    offenders = [
        p.name
        for p in [*SOURCES, ROOT / 'Trading_Bot_Dashboard.py']
        if p.name not in BROKER_FILES and any(call in p.read_text(encoding='utf-8') for call in ORDER_CALLS)
    ]
    assert not offenders


def test_decision_modules_stay_pure():
    for name in PURE:
        assert not imported_modules(PACKAGE / f'{name}.py') & IMPURE_IMPORTS, name


def test_settings_are_changed_only_through_update():
    """SettingsFile.save() after a separate load() can overwrite a halt saved in between."""
    offenders = [
        p.name
        for p in SOURCES
        if p.name != 'settings.py' and any(call in p.read_text(encoding='utf-8') for call in ('settings.save(',))
    ]
    assert not offenders
