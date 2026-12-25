# Data, settings and time

## Files the app writes

| File | Holds | Rules |
|---|---|---|
| `bot_settings.json` | Stocks, strategy, risk limits, halt state, day-trade history | Sent to the browser, so no secrets. Replaced in one step |
| `.bot_secrets.json` | Robinhood session, password hash, session key | Owner-only permissions. Never sent, logged or committed |
| `bot_data.sqlite3` | Trades, equity, recent prices, paper portfolio | One connection behind one lock (`Store`) |
| `.env` | Robinhood credentials in local mode | Written by the setup page with owner-only permissions |

`SETTINGS_FILE` moves the settings, and the other two data files follow it (`SECRETS_FILE` and `DB_FILE` override). On Render they sit on the disk at `/var/data`.

## Settings

- `SettingsFile.load()` merges the file over `default_settings()`, so a key missing from an old file gets its default. It raises `ValueError` when the file is not valid JSON: falling back to defaults would drop a halt and the owner's limits.
- `SettingsFile.update(**changes)` locks load, change and save together. A value of `None` removes the key. Use it for every change.
- `validate_risk_settings()` checks ranges and normalizes in place. `/api/settings` runs it on the merged result and then writes only what changed.
- `PROTECTED_SETTINGS` (halt, day trades, trading mode, automation on or off) and `SECRET_KEYS` are ignored when they come from the browser.
- Applying a preset changes only `PRESET_KEYS`.
- The running bot re-reads its settings on every pass and starts a new session when one that affects trading changed (`trading_settings()`). A halt takes effect at once.

## Secrets

`SecretStore` treats a missing file as a new install. A file that exists but cannot be used raises `SecretsFileError` and is never overwritten: read as empty, it would look like "no password set". The error names the file, never its contents.

## Database

- Tables: `trades`, `equity` (paper), `equity_live`, `events` (what the bot was told to do and its orders), `prices`, `backtest_runs` (newest 250 kept), `kv`. All SQL is in `tradingbot/storage.py`, with `?` parameters.
- The schema runs with `CREATE TABLE IF NOT EXISTS` at every start. That does not add a column to a table that exists: a new column needs a guarded `ALTER TABLE` and a test that opens an old database with rows in it.
- Never drop, rename or rewrite a column or journal row. Only an explicit paper reset deletes trades, and only paper ones.
- Timestamps are ISO text with a timezone. Naive datetimes are refused.

## Market time

- `MarketClock` answers every "is it open", "which day" and "how many trading days" question in Eastern time, whatever the server's zone.
- It knows weekends, NYSE holidays and early closes. Unscheduled closures go in `extra_market_holidays`.
- `MarketClock.now()` is the trading "now". The server's local time is only for log lines and labels.

## Tests

`tests/test_storage_paper.py`, `tests/test_bot_runner.py` (settings), `tests/test_market_clock.py`, `tests/test_failure_modes.py`.
