# Automated trading

How the bot runs without anyone watching, and how it places orders on paper or in a real account.

## Keeping the bot running

`tradingbot/autopilot.py` holds the user's choice in the setting `automation_enabled`. Start turns it on; Stop, the kill switch and the daily loss limit turn it off. Until the user has chosen, `AUTO_START_BOT` decides.

While it is on, a background thread starts the bot whenever it isn't running. It waits 30 seconds after the first failure and doubles that up to 15 minutes. Reconnecting Robinhood ends the wait.

`BotRunner.run()` checks the login and then runs sessions. A session is one set of trading settings. Each pass re-reads the settings and starts a new session when one that affects trading has changed (`trading_settings()` in `settings.py`). Symbols dropped from the list stay watched while the bot holds them, and are never bought again.

After five failed checks in a row the bot stops, forgets the cached login and lets the autopilot start over with a verified one.

## What survives a restart

| State | Where |
|---|---|
| Halt, automation on or off, trading mode | `bot_settings.json` (protected keys) |
| Day's starting equity, symbols sold by a stop-loss or by the owner, daily swing decision | `kv` row `day:PAPER` or `day:LIVE` |
| Paper positions; real positions, open orders and which trades of each stock are already counted | `kv` rows `paper_portfolio`, `live_portfolio` |
| Every trade | table `trades`, saved together with the positions |
| Day trades | `kv` rows `pdt:PAPER`, `pdt:LIVE`. Until the first paper trade after an upgrade, the old setting `pdt_state` is read |
| Settings changes, starts, stops, halts, switches, orders | table `events` |

A trade, the cash and shares it moves, the day trade or stop-loss it must be remembered as and, for a real order, how much of it is filled are one database transaction (`book_fill` in `tradingbot/execution.py`, `PaperPortfolio.atomic`, `Store.transaction`). If the program dies or a write fails part way, none of it is saved and the bot's own copy goes back too: a paper trade did not happen, and a real fill is booked at the next look at the order. Never save one of them on its own. The day-trade guard and the day's state are read from the database each time, never kept in memory, so an undone trade leaves no trace in them.

A halt counts from the moment it is pressed, before it is in the settings file (`BotRunner.halted`). If the file can't be saved, the halt holds until the program restarts, and the owner is told so.

While the bot isn't running, for whatever reason, the same background thread looks for real orders it left open (`Autopilot.check_orders`, `BotRunner.clear_open_orders`). It books what filled and cancels the rest, never sends an order, and works during a halt and in paper mode. The bot can't start meanwhile, so a fill is booked once. An order leaves the book only when Robinhood confirms its end; until then the thread asks again, after 10 seconds at first and at most 5 minutes apart. The owner is told once that orders may still be open, with the advice to check the Robinhood app, and once that none are.

Resume clears the day's starting equity, so the loss limit counts again from that moment.

## Paper or real account

- Paper is the default. Only the exact value `live` in `trading_mode` means the real account.
- Only `POST /api/trading-mode` writes it. Switching to live needs an order connection, a stopped bot, a dashboard password, a daily loss limit, a spending limit and the typed confirmation.
- `LiveExecutor` checks the mode again before every order and otherwise raises `LiveTradingDisabled`.
- The real account has its own book. It records only what the bot bought, starts from the spending limit, and is what the loss limit watches. The bot never sells more of a stock than this book holds.
- Backtesting may change the strategy by itself on paper, and asks first on a real account (owner's decision, 2026-12-24).

## The connection for real orders

Real orders go through Robinhood Agentic Trading (owner's decision, SHR-003, 2026-12-24). `RobinhoodBroker` (robin_stocks) only reads: Robinhood [doesn't allow](https://robinhood.com/us/en/support/articles/third-party-connections/) trading APIs without written authorization.

**The switch in the code.** While `ROBINHOOD_ALLOWS_THIS_PROGRAM` in `tradingbot/rh_agent.py` is `False`, the bot can't sign in, call Robinhood's agent service or go live. Only the owner changes it, and set it to `True` on 2026-12-31. That alone trades nothing: the bot stays on paper until the owner has connected the account, switched under Trading account and pressed Start.

### Before real orders

The owner's five conditions (SHR-002, 2026-12-25). The bot stays on paper until the first three are met; the last two are proven with the first real orders. The owner's steps are in the [runbook](../../notes/live-trading-runbook.md).

1. Robinhood's written OK, including the hosted dashboard's redirect address. Robinhood said yes to the program on 2026-12-24, for personal, noncommercial use; the address is still open.
2. A paper run on the hosted bot that matches the backtests: at least 20 trading days and one buy with its sale, and every trade also appears in a backtest of the same days (owner's decision, SHR-009, 2026-12-31). The Performance page shows it: [Paper run against a backtest](#paper-run-against-a-backtest).
3. A kill-switch test, and no trade lost in a crash (QA-018, fixed). Automated: `tests/test_kill_switch_and_crashes.py`. Still open: the test on the hosted bot (CLD-024).
4. A first real order at a very small size, watched by the owner.
5. After a restart or a lost connection, holdings are compared with Robinhood before any new position. Built: `LiveExecutor` does it before every buy.

### Paper run against a backtest

`tradingbot/paper_check.py`, shown on `/performance`, one log line each time it is loaded.

- `BotRunner` saves every daily paper decision in `paper_days`: the settings a replay needs, the stocks, the cash and holdings just before, the prices it saw and why it did or didn't trade. A day that can't be saved is logged, and the decision is not repeated. Days before this was added were not saved, so they cannot count.
- `compare()` takes the newest days with the same stocks and settings and replays them with `run_backtest` on the official closes, from the cash and holdings the bot had on the first of them. Changing a stock or a setting that affects trades starts the count over. So does a paper reset, which also deletes the days.
- A trade matches on day, stock and side, with a size within 10% or one share (Claude's choice). A trade in only one of the two is a mismatch, also when only the backtest traded.
- Days the bot missed are shown and not traded by either side. They don't count towards the 20.
- The bot decides 15 minutes before the close that the backtest uses. A price that crosses a trigger in between is a real difference and is shown as one, with the price the bot saw.
- Only styles that decide once a day are compared. A stock split during the run shows up as a mismatch, because Robinhood adjusts old closes and the journal is not adjusted.

- A trade counts as the same size within 10% or one share; with `fractional_shares` on, within 10% only. Days saved before that setting existed count as off, so the upgrade doesn't restart the count; switching it does.

Tests: `tests/test_paper_check.py`, `tests/test_fractional_shares.py`.

### How it connects

- `rh_agent_login.py`: the owner signs in once in a browser (OAuth with PKCE). Tokens live in the secret store under `rh_agent`. A refresh token works once, so only one refresh runs at a time and the new token is saved at once.
- `rh_agent.py`: `RobinhoodAgent` implements `OrderConnection` from `execution.py`. It trades only the one account Robinhood marks as tradable by agents.
- `web/agent.py`: the Real orders card in Settings. Robinhood sends the browser back to the dashboard: `http://127.0.0.1` on the owner's computer, or a hosted dashboard's own `https` address, which Robinhood must first allow for the owner's account. A dashboard opened over the home network can't be reached that way, so there the owner pastes the address from the browser. Connecting never changes the trading mode.

| When this happens | The connection does this |
|---|---|
| No clear answer to an order (timeout, server error, 401, unreadable reply) | Reports it as unknown; never resends |
| Looking for a lost order | Robinhood lists orders under its own number, so it matches symbol, side, shares, limit and time. Two matches, an unreadable row or a list too long to read is an error, never "not found" |
| Trade approvals are on, or the setting can't be read | Sends nothing; tells the user |
| An order comes back waiting for approval | Withdraws it. If that can't be confirmed, the order stays open in the book and stops new positions |
| Access token expired | Renews it; reads are repeated once |
| Robinhood ends the login | No order; the user is asked to connect again |
| No tradable account, or more than one | Sends nothing |
| Cash differs from buying power | Uses the lower one, so it never borrows |
| An amount is missing | Error, never a guess |
| Order state the bot doesn't know | Treated as unread; no new positions |

## Real orders

`LiveExecutor` in `tradingbot/execution.py`:

1. Saves the order in the book, then sends a limit order that is good for the day.
2. Counts shares only when the brokerage reports them filled, at the reported price. The order's progress, the position and the journal entry are saved together.
3. Cancels an order that hasn't filled after 60 seconds, and every open order when the bot stops.
4. At every price check, looks for shares the owner sold in the Robinhood app (`reconcile`).

### Shares the owner sold by hand

The book is corrected only when two answers from Robinhood agree: the account holds fewer shares than the book, and orders the bot didn't place sold exactly that many. The sale is then booked at the price it really brought, as a journal entry with the reason "Sold by hand in Robinhood", and new positions are possible again in the same check. A partial sale leaves the rest with the bot, and its later sales use the corrected number.

To tell the owner's orders apart, the book remembers how much of every order for a stock it has already counted (`counted`): all of them just before it buys that stock, and its own as they fill. It doesn't rely on clocks.

The stock isn't bought again that day, as after a stop-loss. A sale on the day of the purchase counts as a day trade.

| When this happens | The bot does this |
|---|---|
| Order refused | Tells the user, waits 15 minutes before that symbol |
| No reply to an order | Never resends. Looks it up by its key; drops it only when a successful lookup after 3 minutes finds nothing |
| Crash after sending | Same, as soon as the program runs again, also while halted: the order is then cancelled |
| The state of an order can't be read when it should be cancelled | Cancels it anyway, and keeps it on record until its state can be read |
| Crash or failed write while booking a fill | Nothing is saved; the fill is booked once at the next look |
| Any order can't be checked | No new positions until it can |
| The owner sold the bot's shares by hand | Books the sale from Robinhood's order at the next check, then goes on |
| The account holds fewer shares than the bot's book, in any stock, and no sale explains it | No new positions until they match; tells the user once. Sells still go out, and an open one doesn't hide the gap |
| It holds more shares than the book of the stock to buy | That stock isn't bought: it could be a fill the bot never heard of |
| Holdings can't be read | No buy; tells the user once |
| Quote missing or over 5 minutes old, or stock halted | No buy |
| A held stock has no price | No new positions; values it at the last saved price, so a loss isn't hidden |
| Settings can't be read | No new positions; tells the user |
| Kill switch during a pass | No further orders in that pass, also not one being prepared; open ones cancelled, after the restart if the program dies first |
| Strategy buys too often | At most 20 buy orders a day. Sells are not capped |

## Limits to know about

- Real orders are tested only against simulations (`tests/fake_rh.py`, `tests/fake_agent_server.py`). Robinhood publishes no reference for its answers, so the second follows what independent clients recorded. Check the first real answers before relying on it.
- A sale that can't be checked with Robinhood first counts as refused, so a stop-loss waits 15 minutes.
- After a halt the bot holds its positions and no longer checks their stop-loss.
- In swing mode, stop-loss and take-profit are checked once a day.
- If a real order can't be cancelled and the owner then switches to paper and starts the bot, that order waits until the bot stops again.
- Shares that disappear without a sale (a transfer, a reverse split) still stop new positions, and only a matching account ends that (CLD-028).
- One copy of the bot per account: two would not know about each other's orders.

Tests: `tests/test_execution.py`, `tests/test_automation.py`, `tests/test_failure_modes.py`, `tests/test_kill_switch_and_crashes.py`, `tests/test_trade_atomicity.py`, `tests/test_rh_agent.py`.
