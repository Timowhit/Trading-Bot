# Data, settings and time

## Files the app writes

| File | Holds | Rules |
|---|---|---|
| `bot_settings.json` | Stocks, strategy, risk limits, halt state | Sent to the browser, so no secrets. Replaced in one step |
| `.bot_secrets.json` | Robinhood session, password hash, session key | Owner-only permissions. Never sent, logged or committed |
| `bot_data.sqlite3` | Trades, equity, recent prices, paper portfolio | One connection behind one lock (`Store`) |
| `bot.log`, `bot.log.1` to `.4` | What the bot did | Owner-only permissions, at most about 10 MB. Never sent or committed |
| `.env` | Robinhood credentials in local mode | Written by the setup page with owner-only permissions |

`SETTINGS_FILE` moves the settings, and the other data files follow it (`SECRETS_FILE`, `DB_FILE` and `LOG_FILE` override). On Render they sit on the disk at `/var/data`.

## Settings

- `SettingsFile.load()` merges the file over `default_settings()`, so a key missing from an old file gets its default. It raises `ValueError` when the file is not valid JSON: falling back to defaults would drop a halt and the owner's limits.
- `SettingsFile.update(**changes)` locks load, change and save together. A value of `None` removes the key. Use it for every change.
- `validate_risk_settings()` checks ranges and normalizes in place. `/api/settings` runs it on the merged result and then writes only what changed.
- `PROTECTED_SETTINGS` (halt, day trades, trading mode, automation on or off) and `SECRET_KEYS` are ignored when they come from the browser.
- Applying a preset changes only `PRESET_KEYS`. Nothing applies one without the owner pressing a button, and the page first lists what would change (`/api/settings/preview`, same words as the activity record).
- `MARKET_PRESETS` is the only copy of the presets; pages read it from the server.
- `/api/settings` asks Robinhood about symbols that are new on the list, before anything is saved. Only a clear answer refuses one; no answer saves the list and says which were not checked. Symbols already on the list are not asked about again.
- The running bot re-reads its settings on every pass and starts a new session when one that affects trading changed (`trading_settings()`). A halt takes effect at once.

## Log

- `tradingbot/logs.py` sets it up; modules only call `logging.getLogger(__name__)`. The console (Render's log) gets everything. The file leaves out `debug`: the lines of every price check, which would push out older events within days.
- Every line passes `hide_secrets()`, tracebacks included: it hides the values of `SECRET_VARIABLES` and anything matching `SECRET_PATTERNS`, such as the account number in a Robinhood address. It is a safety net, not permission to log a secret. Add a new secret variable to the list.
- What `robin_stocks` prints goes through the log too, because it prints failed addresses.
- The file is opened only after the port, so a second copy never writes to it. When it can't be written or renamed, the bot carries on.

## Activity record

- `SettingsFile.on_change` reports every saved `update()` to `change_events()` in `tradingbot/activity.py`, which writes it as text for the `events` table: old and new value per setting. A halt and an account switch record themselves, with the reason or amount.
- Give a new setting a name in `LABELS`; a test fails without one. A setting without a name is recorded by its key only, never its value, because the browser can send any key.
- Pass who made the change as the first argument of `update()` when it was not the user on the Settings page.
- A new kind of event needs a title in `KINDS`. The Activity page and the list on the Settings page both use it.
- A record that can't be written never undoes a settings change or hides a halt. The exception is a real order: it is not sent if its record can't be written.
- Not recorded: edits made to `bot_settings.json` by hand, and dashboard logins.

## Secrets

`SecretStore` treats a missing file as a new install. A file that exists but cannot be used raises `SecretsFileError` and is never overwritten: read as empty, it would look like "no password set". The error names the file, never its contents.

## Database

- Tables: `trades`, `equity` (paper), `equity_live`, `events` (the activity record, see below), `prices`, `backtest_runs` (newest 250 kept), `paper_days` (one row per daily paper decision, see [automated-trading.md](automated-trading.md#paper-run-against-a-backtest)), `comparisons` (fixed setup and latest result, see [continuous-backtesting.md](continuous-backtesting.md#strategies-side-by-side-tradingbotcomparisonpy)), `kv`. All SQL is in `tradingbot/storage.py`, with `?` parameters.
- The schema runs with `CREATE TABLE IF NOT EXISTS` at every start. That does not add a column to a table that exists: a new column needs a guarded `ALTER TABLE` and a test that opens an old database with rows in it.
- Never drop, rename or rewrite a column or journal row. Only an explicit paper reset deletes trades, and only paper ones.
- Timestamps are ISO text with a timezone. Naive datetimes are refused.

## Performance figures

- `tradingbot/performance.py` calculates every figure from the journal and the equity snapshots. The page only shows them.
- **Against SPY:** both start equal at the end of the last day before the period and are compared at each day's end, on finished trading days only. SPY's dividends are left out, so SPY looks slightly worse than it was. Days on which the bot saved nothing have no point.
- Daily closes for the pages come from `tradingbot/price_history.py`, saved in `kv` as `closes:<symbol>` and fetched at most once per finished trading day. Only SPY and stocks the bot watches, holds or has traded are looked up.
- **One stock's page:** the levels come from `next_levels()` in `engine.py`: the strategy's numbers at the last check, and the stop-loss and take-profit from `exit_levels()` beside `exit_reason()`. They explain the rules and never decide. Robinhood adjusts old closes for splits, but a saved trade keeps its price, so a mark from before a split is off the line.
- **Time held** runs from the first share bought to the last one sold, nights and weekends included.

## Market time

- `MarketClock` answers every "is it open", "which day" and "how many trading days" question in Eastern time, whatever the server's zone.
- It knows weekends, NYSE holidays and early closes. Unscheduled closures go in `extra_market_holidays`.
- `MarketClock.now()` is the trading "now". The server's local time is only for log lines and labels.

## Tests

`tests/test_activity.py`, `tests/test_logs.py`, `tests/test_performance_page.py`, `tests/test_symbol_page.py`, `tests/test_storage_paper.py`, `tests/test_bot_runner.py` (settings), `tests/test_market_clock.py`, `tests/test_failure_modes.py`.
