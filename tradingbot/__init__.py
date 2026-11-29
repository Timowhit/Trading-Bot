"""
Core trading logic, kept separate from the Flask dashboard so it can be
unit-tested and backtested on its own.

Modules:
    market_clock  - US market hours in Eastern time, weekends, NYSE holidays
    strategy      - SMA mean-reversion signal generator
    risk          - limit prices, stop-loss/take-profit, PDT guard, daily loss limit
    engine        - turns a signal + account state into a concrete order decision
    backtest      - replays historical prices through the same engine
    secret_store  - keeps tokens and password hashes out of bot_settings.json
    web_security  - login rate limiting and cross-site request checks
"""
