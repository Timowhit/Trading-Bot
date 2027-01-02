"""
Robinhood Trading Bot with Web Dashboard - start here.

    python Trading_Bot_Dashboard.py

This file only wires the pieces together and starts the server:
    tradingbot/            trading logic (bot loop, strategy, risk, broker, storage...)
    tradingbot/web/        the Flask app: create_app() + blueprints (routes)
    templates/, static/    pages, CSS and JavaScript

Files it creates (never commit them):
    .env                   Robinhood username/password (local mode; the setup page writes it)
    bot_settings.json      your settings (stocks, strategy, risk); defaults in tradingbot/settings.py
    .bot_secrets.json      Robinhood session token, dashboard password hash, session key
    bot.log                what the bot did, with older parts in bot.log.1 to bot.log.4
    bot_data.sqlite3       trade journal, equity history, recent prices, paper portfolio

Cloud mode turns on when the host sets PORT (Render, Railway, ...). See README.md.
"""

import errno
import logging
import os
import secrets
import sys
import threading
import time
import webbrowser
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version

import robin_stocks.robinhood as rh
import robin_stocks.robinhood.authentication as rh_auth_module
import robin_stocks.robinhood.helper as rh_helper
from dotenv import load_dotenv

from tradingbot.activity import change_events
from tradingbot.autopilot import Autopilot
from tradingbot.autotest import StrategyTester
from tradingbot.bot import BotRunner
from tradingbot.broker import RobinhoodBroker
from tradingbot.comparison_keeper import ComparisonKeeper
from tradingbot.credentials import credentials_exist
from tradingbot.logs import LOG_FILE_NAME, log_robin_stocks, log_to_console, log_to_file
from tradingbot.market_clock import MarketClock  # noqa: F401  (tests use it through this module)
from tradingbot.notify import Notifier, channels_from_env
from tradingbot.paper import PaperPortfolio
from tradingbot.presets import MarketRegimeDetector
from tradingbot.price_history import PriceHistory
from tradingbot.rh_agent import RobinhoodAgent
from tradingbot.rh_agent_login import AgentLogin
from tradingbot.rh_auth import RobinhoodLogin
from tradingbot.rh_session import LoginReminder, RobinhoodSession, default_token_path, limit_request_time
from tradingbot.secret_store import SecretsFileError, SecretStore
from tradingbot.settings import SettingsFile
from tradingbot.stock_ideas import StockIdeas
from tradingbot.storage import Store
from tradingbot.suggestions import StockFinder
from tradingbot.web import Services, create_app
from tradingbot.web import auth as web_auth
from tradingbot.web.server import open_server
from tradingbot.web_security import LoginRateLimiter

log = logging.getLogger('tradingbot.main')

# Values in .env are read literally (passwords may contain $)
load_dotenv(interpolate=False)

# Cloud mode is on whenever the host sets PORT (Render, Railway, ...)
IS_CLOUD = os.getenv('PORT') is not None

# Robinhood credentials for local mode (same folder as this file)
ENV_FILE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')

# robin_stocks' session file
RH_TOKEN_PATH = default_token_path()

# A Robinhood request without an answer after this long counts as failed
REQUEST_SECONDS = 20

# Settings file. Override with SETTINGS_FILE to keep it on a persistent disk in the
# cloud (e.g. /var/data/bot_settings.json on Render). Secrets and the database sit next to it.
SETTINGS_FILE = os.getenv('SETTINGS_FILE', 'bot_settings.json')
_settings_dir = os.path.dirname(SETTINGS_FILE)
if _settings_dir:
    os.makedirs(_settings_dir, exist_ok=True)

LOG_FILE = os.getenv('LOG_FILE') or os.path.join(_settings_dir, LOG_FILE_NAME)

# Sensitive values live in a separate owner-only file, never in bot_settings.json
SECRETS = SecretStore.next_to(SETTINGS_FILE)


def _secrets_file_help(problem):
    """What to tell the owner when the secrets file can't be used: what happened and how to recover."""
    if IS_CLOUD:
        fix = (
            'Set the SECRETS_FILE environment variable to a new file name in the same folder and deploy again.\n'
            '   Check that DASHBOARD_PASSWORD is set, then use Connect Robinhood to log in again.'
        )
    else:
        fix = (
            'Restore the file from a backup, or rename it and start again. After renaming it the dashboard has\n'
            '   no password: set one straight away at /setup-password, then use Connect Robinhood to log in again.'
        )
    return (
        f'❌ The dashboard did not start: {problem}.\n'
        '   This file holds your dashboard password, so opening without it could let anyone in.\n'
        f'   {fix}'
    )


try:
    SECRETS.check()
except SecretsFileError as e:
    sys.exit(_secrets_file_help(e))
_moved_secrets = SECRETS.migrate_from_settings(SETTINGS_FILE)


def _load_secret_key():
    """FLASK_SECRET_KEY env var, else a key generated once and kept in the secret store."""
    key = os.getenv('FLASK_SECRET_KEY') or SECRETS.get('flask_secret_key')
    if not key:
        key = secrets.token_hex(32)
        SECRETS.set('flask_secret_key', key)
    return key


SETTINGS = SettingsFile(SETTINGS_FILE)
STORE = Store.next_to(SETTINGS_FILE)  # journal, equity history, prices, paper portfolio
PAPER = PaperPortfolio(STORE)
paper_lock = threading.Lock()

limit_request_time(rh_helper.SESSION, REQUEST_SECONDS)
log_robin_stocks(rh_helper, rh_auth_module)

# Robinhood: saved-session restore (never triggers 2FA) and the Connect page's background login
RH_SESSION = RobinhoodSession(rh, rh_helper, SECRETS, RH_TOKEN_PATH)
RH_LOGIN = RobinhoodLogin(
    rh.authentication.login, rh_auth_module, on_success=lambda: _on_robinhood_login(), on_failure=RH_SESSION.put_back
)  # defined below


def _on_robinhood_login():
    """Connect Robinhood succeeded: save the session and let a waiting bot carry on."""
    RH_SESSION.on_login()
    RUNNER.record_event('login', 'Connected to Robinhood')
    AUTOPILOT.retry_now()


def ensure_logged_in():
    """Logged in, or restored from a saved session. Never triggers 2FA."""
    return RH_SESSION.ensure_logged_in()


def _bot_login_check():
    """None when the bot can trade, else why not (shown on the dashboard)."""
    if not (os.getenv('ROBINHOOD_USERNAME') and os.getenv('ROBINHOOD_PASSWORD')):
        return 'Missing credentials'
    if not ensure_logged_in():
        return 'Not authenticated - go to /auth-robinhood to connect'
    return None


# Trade / halt / error / daily-summary messages; channels come from NOTIFY_* env vars
NOTIFIER = Notifier(channels_from_env(), settings_loader=SETTINGS.load)

BROKER = RobinhoodBroker(rh)  # reads prices and the account, never sends orders


def _live_order(key):
    """The bot's own record of one open real order, or None."""
    with paper_lock:
        return next((dict(order) for order in RUNNER.live.orders if order['key'] == key), None)


# Real orders. Refuses everything until ROBINHOOD_ALLOWS_THIS_PROGRAM; after that the owner still has to
# sign in on the Settings page and switch to the real account.
RH_AGENT = RobinhoodAgent(AgentLogin(SECRETS), _live_order)
RUNNER = BotRunner(
    BROKER,
    SETTINGS,
    STORE,
    PAPER,
    paper_lock,
    _bot_login_check,
    notifier=NOTIFIER,
    on_connection_lost=RH_SESSION.forget,
    order_connection=RH_AGENT,
)


def _record_settings_change(before, after, changed_by):
    for kind, detail in change_events(before, after, changed_by):
        RUNNER.record_event(kind, detail)


SETTINGS.on_change = _record_settings_change
AUTO_START_BOT = os.getenv('AUTO_START_BOT', '').lower() in ('1', 'true', 'yes')
AUTOPILOT = Autopilot(
    RUNNER,
    SETTINGS,
    enabled_by_default=AUTO_START_BOT,
    login_reminder=LoginReminder(RH_SESSION, STORE, RUNNER.record_event, NOTIFIER),
)
MARKET_REGIME = MarketRegimeDetector(BROKER, _bot_login_check)
PRICE_HISTORY = PriceHistory(BROKER, STORE, _bot_login_check)
COMPARISONS = ComparisonKeeper(STORE, SETTINGS, PRICE_HISTORY)  # strategies side by side on pretend money
# Re-tests the strategy after every trading day; the thread starts with the server
TESTER = StrategyTester(BROKER, SETTINGS, STORE, _bot_login_check, notifier=NOTIFIER, also=(COMPARISONS.update,))
FINDER = StockFinder(BROKER, _bot_login_check)  # suggests stocks to watch when the owner asks
IDEAS = StockIdeas(STORE, FINDER)  # one of them at a time, on Home

SERVICES = Services(
    is_cloud=IS_CLOUD,
    secrets=SECRETS,
    settings=SETTINGS,
    store=STORE,
    paper=PAPER,
    paper_lock=paper_lock,
    runner=RUNNER,
    broker=BROKER,
    regime=MARKET_REGIME,
    rh_session=RH_SESSION,
    rh_login=RH_LOGIN,
    login_limiter=LoginRateLimiter(max_failures=5, window_seconds=15 * 60),
    env_file_path=ENV_FILE_PATH,
    price_history=PRICE_HISTORY,
    comparisons=COMPARISONS,
    tester=TESTER,
    finder=FINDER,
    ideas=IDEAS,
    notifier=NOTIFIER,
    autopilot=AUTOPILOT,
    rh_agent=RH_AGENT,
)
app = create_app(SERVICES, secret_key=_load_secret_key())  # stable key: logins survive redeploys


# Shortcuts for scripts and tests
def load_settings():
    return SETTINGS.load()


def check_credentials_exist():
    return credentials_exist(SERVICES.env_file_path)


def set_dashboard_password(password):
    return web_auth.set_dashboard_password(SECRETS, password)


# ============================================================================
# MAIN ENTRY POINT
# ============================================================================

# Server port - uses PORT env variable for cloud platforms (Render, Railway, etc.)
PORT = int(os.getenv('PORT', 5000))


def open_browser():
    """
    Open the dashboard in the default web browser.

    Runs in a background thread with a short delay to give
    the server time to start.
    Only runs in local mode, not cloud.
    """
    if IS_CLOUD:
        return  # Don't open browser in cloud

    time.sleep(1.5)  # Wait for server to start
    webbrowser.open(f'http://127.0.0.1:{PORT}')


def log_old_robin_stocks():
    """robin-stocks before 3.1 crashes on Robinhood's device-approval login with KeyError: 'detail'."""
    try:
        version = package_version('robin-stocks')
        too_old = tuple(int(part) for part in version.split('.')[:2]) < (3, 1)
    except (PackageNotFoundError, ValueError):
        return
    if too_old:
        log.error(
            f"robin-stocks {version} is too old: Robinhood logins will fail with 'detail'. "
            'Run: pip install -r requirements.txt'
        )


def log_setup_problems():
    """What the owner still has to set up, and where the dashboard is."""
    if IS_CLOUD:
        log.info(f'Cloud mode: the dashboard is on port {PORT}, at the address your host gives it')
        if not os.getenv('ROBINHOOD_USERNAME') or not os.getenv('ROBINHOOD_PASSWORD'):
            log.warning('ROBINHOOD_USERNAME and ROBINHOOD_PASSWORD are not set: set both to enable trading')
        if not os.getenv('DASHBOARD_PASSWORD'):
            log.warning('DASHBOARD_PASSWORD is not set: the dashboard needs it in the cloud')
        return
    log.info(f'The dashboard opens in your browser: http://127.0.0.1:{PORT}')
    if not check_credentials_exist():
        log.warning(f'No Robinhood login saved yet: enter it at http://127.0.0.1:{PORT}/setup')
    log.info('Press Ctrl+C or close this window to stop the bot. Closing the browser tab does not stop it.')


if __name__ == '__main__':
    log_to_console()

    # Open the port before anything can trade: a second copy started by mistake stops here.
    # Locally, listen on this computer only; set HOST=0.0.0.0 to allow other devices
    # on your network. Cloud hosts need 0.0.0.0.
    host = os.getenv('HOST', '0.0.0.0' if IS_CLOUD else '127.0.0.1')
    try:
        server = open_server(app, host, PORT, is_cloud=IS_CLOUD)
    except OSError as e:
        if e.errno == errno.EADDRINUSE:
            log.error(f'Port {PORT} is already in use. The bot may already be running in another window.')
        else:
            log.error(f'Could not open {host}:{PORT}: {e}')
        sys.exit(1)
    log_to_file(LOG_FILE)  # only now: a second copy must not write to it
    log.info('Robinhood trading bot with dashboard')

    if _moved_secrets:
        log.info(f'Moved {len(_moved_secrets)} sensitive value(s) out of {SETTINGS_FILE} into the secret store')
    log_old_robin_stocks()
    log_setup_problems()
    if not RH_SESSION.restore_token():  # only puts the file back; the first request checks it
        log.warning('No saved Robinhood login: use Connect Robinhood on the dashboard')

    # Start browser opener in background thread (local mode only)
    if not IS_CLOUD:
        browser_thread = threading.Thread(target=open_browser, daemon=True)
        browser_thread.start()

    # Start the bot now if it was left on, and keep it running after errors
    AUTOPILOT.start_background()

    TESTER.start()

    server.run()  # answers requests until Ctrl+C
