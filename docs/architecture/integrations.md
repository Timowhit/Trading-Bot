# Integrations

## Robinhood

- `robin_stocks` is an unofficial client: any answer can be late, partial, empty or a new shape. `tradingbot/broker.py` turns answers into plain numbers, and an unusable quote becomes `0.0`, which means "no price".
- The entry point hands `robin_stocks` to the broker, so tests pass a fake with the same shape. Nothing else calls it, except the history download in `tradingbot/backtest.py` and `scripts/generate_token.py`.
- `RobinhoodSession` restores a saved login and never triggers a phone prompt. Only the Connect page starts a login that may need one.
- `login_life()` says how long the login lasts without asking Robinhood: the end written in the token when it has one, else 30 days after it was saved, shown as "about". `LoginReminder` sends one message a day in the last 3 days, on the autopilot's rounds.
- Renewing a login that still works first sets its session file aside, because `robin_stocks` would otherwise reuse it. Prices are missing until the owner approves, so nothing is bought meanwhile; a failed renewal puts the old login back.
- This connection only reads: its `buy_limit` and `sell_limit` always raise `LiveTradingDisabled`. Real orders have their own connection, switched off today: [automated-trading.md](automated-trading.md).
- Real Robinhood cannot be reached from a development sandbox or CI. A change to a call needs the owner to check it with a real login; record that as an owner task and do not report it as verified.

## Notifications

- Channels (ntfy, Discord, Telegram, email) turn on with `NOTIFY_*` environment variables. Their URLs and tokens are secrets: only channel names reach the browser.
- Messages go out on a background thread. A failing channel is logged and does not stop the others or the trading loop.
- The same error is sent at most once every 30 minutes. Halts are always sent if that event is on.
- Only `https` addresses are accepted.

## Render

- The app is served by waitress (`tradingbot/web/server.py`) as one process with several threads. Never run several workers: each would run its own bot. The port opens before the bot starts.
- `render.yaml` deploys the `Stock_market` branch on every push to it, so merging is deploying.
- `AUTO_START_BOT` starts the bot after a deploy until the owner first presses Start or Stop; then that choice counts. A saved halt always wins.
- Without a disk, settings, journal, halt state and the paper portfolio are lost on each restart.

## Tests

`tests/test_bot_runner.py` (broker), `tests/test_notify.py`, `tests/test_rh_auth.py`, `tests/test_saved_session.py`, `tests/test_login_life.py`. `tests/conftest.py` blocks every connection that leaves the machine.
