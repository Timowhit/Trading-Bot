"""
The objects every route needs (settings, store, bot runner, Robinhood session...),
built once by the entry point and attached to the Flask app.

Routes reach them through `S`, e.g. `S.runner.start()`, which is like
`req.app.locals` in Express.
"""

from dataclasses import dataclass
from typing import Any

from flask import current_app
from werkzeug.local import LocalProxy


@dataclass
class Services:
    is_cloud: bool
    secrets: Any  # tradingbot.secret_store.SecretStore
    settings: Any  # tradingbot.settings.SettingsFile
    store: Any  # tradingbot.storage.Store
    paper: Any  # tradingbot.paper.PaperPortfolio
    paper_lock: Any  # threading.Lock guarding `paper`
    runner: Any  # tradingbot.bot.BotRunner
    broker: Any  # tradingbot.broker.RobinhoodBroker
    regime: Any  # tradingbot.presets.MarketRegimeDetector
    rh_session: Any  # tradingbot.rh_session.RobinhoodSession
    rh_login: Any  # tradingbot.rh_auth.RobinhoodLogin
    login_limiter: Any  # tradingbot.web_security.LoginRateLimiter
    env_file_path: str  # local .env holding Robinhood credentials
    price_history: Any  # tradingbot.price_history.PriceHistory
    comparisons: Any  # tradingbot.comparison_keeper.ComparisonKeeper
    tester: Any  # tradingbot.autotest.StrategyTester
    finder: Any  # tradingbot.suggestions.StockFinder
    ideas: Any  # tradingbot.stock_ideas.StockIdeas
    notifier: Any = None  # tradingbot.notify.Notifier
    autopilot: Any = None  # tradingbot.autopilot.Autopilot
    rh_agent: Any = None  # tradingbot.rh_agent.RobinhoodAgent, real orders

    @property
    def trading_mode(self):
        """'PAPER' or 'LIVE', following the user's switch."""
        return self.runner.mode


EXTENSION_KEY = 'tradingbot'

S = LocalProxy(lambda: current_app.extensions[EXTENSION_KEY])
