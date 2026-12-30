# Feature impact matrix

Find what you are changing on the left, then check what else it reaches. Skip rows that do not apply.

## If you change this, check that

| Change | Also check |
|---|---|
| A strategy, or its parameters | `STRATEGIES` and `make_strategy()`; `default_settings()`, `STRATEGY_NUMBERS` and cross-field checks; `DEFAULTS` in `tradingbot/backtest.py`; the Settings page and its script; `get_status()` text on the dashboard; live-equals-backtest parity (`tests/test_swing.py`); README strategy table |
| Sizing, investment limits, stop-loss, take-profit, limit price | `decide()` is used by live, swing and backtest; journal `reason` text (the loop recognises a stop-loss by the `Stop-loss` prefix); the re-entry block; range checks; dashboard risk summary |
| Daily loss limit, kill switch, start, stop | `trading_halted` in settings; restarts and `AUTO_START_BOT`; swing mode; notifications; the dashboard's halted state; [failure-modes.md](failure-modes.md) |
| Largest fall accepted (`preferences`) | The live pause on new buys (`tradingbot/fall_state.py`), read at every check without restarting the strategy; the score and checks in `optimizer.py`; the pause banner on Home |
| The loop (`tradingbot/bot.py`) | Both timeframes; `/api/status` fields read by `static/js/dashboard.js`; locks; prices saved for warm-up; daily summary; behavior after an exception part way through |
| Broker calls | Fakes in the tests; missing or partial answers; the market-regime detector; `/api/refresh`; request rate at the shortest `check_interval` |
| Trading mode (paper or live) | Every place that defaults to `'PAPER'`; journal and equity `mode`; the badge on every page; settings and presets must not change it; [failure-modes.md](failure-modes.md) |
| A setting | Default, validation, its name in `LABELS` (`tradingbot/activity.py`), the Settings page (load and save), README configuration table, presets (`PRESET_KEYS`), old settings files that lack the key |
| The database schema | An existing `bot_data.sqlite3` must open and keep its rows; journal page, CSV export, performance page, paper reset |
| Money or performance figures | `tradingbot/performance.py` and `tradingbot/paper.py` feed the dashboard, performance page, CSV, daily summary and backtest report |
| Market hours, holidays, dates | Pattern Day Trader window, swing decision time, daily loss reset, daily summary, DST weeks |
| A route | Login or the reviewed public list (`tests/test_route_access.py`); POST for changes; the page script that calls it; README endpoint table |
| A page, script or style | CSP, labels, both themes, phone width; the header `sections`; links into folded sections; the service worker cache; `tests/test_pages.py` |
| Login, credentials, secrets | Cloud and local mode; first run; the rate limit; file permissions; nothing in logs or responses |
| An environment variable | `.env.example`, `render.yaml`, README; the app still starts without it if optional |
| A dependency | `requirements.txt` pin, Windows and Python 3.10 support, `pip-audit` |

## Questions for every change

1. Can this place, size or block an order differently? Then it is a trading change: use the `/strategy-change` skill.
2. What happens if it fails half way, or runs twice, or runs while the kill switch is pressed?
3. Does an owner with last month's settings file and database still get a working bot?
4. Does the backtester see the same behavior as the live loop?
