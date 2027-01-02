# Continuous backtesting

Re-tests the user's strategy after every trading day and recommends a change only when it holds up on
prices the choice had not seen.

| File | Role |
|---|---|
| `tradingbot/preferences.py` | Preferences, their validation, the setups they allow and the score that ranks results |
| `tradingbot/optimizer.py` | `evaluate(history, settings)`: the walk-forward test. Pure: no network, database or clock |
| `tradingbot/autotest.py` | `StrategyTester` (when to run, saving, notifying) and `apply_recommendation()` |
| `tradingbot/next_steps.py` | Suggests a recommendation that can still be applied, on Home |
| `tradingbot/web/backtests.py` | `/backtests` (Strategy: Recommended) and `/api/backtests`, `/run`, `/apply` |

## How a recommendation is judged

- **Goal** (`goal`): `ratio` ranks by yearly return divided by largest fall, with falls under 2% counted as 2% and a steep
  cut once the fall passes the owner's limit. `balance` is the older score: return minus a penalty for the fall.
- **Holding time** (`horizon`): `any` compares every variation of every style, also mid-term, long-term and buy and hold.
- **Core**: `core_trend` is compared only at a risk level with a core (0% Conservative, 0% Balanced, 50% Aggressive), and never
  for a real account.
- **How sure** (`confidence`, 0.9): `chance_better()` cuts the unseen days into the same random 21-day blocks for both
  strategies, 400 times. It is the share of those in which the new one scores higher, not a forecast.
- **Against buy and hold** the plain ratio is compared, so a fall past the limit never makes holding easier to beat.
- **How often** (`decide_every`, a quarter): tests run daily, but only a run with `counts` may switch or notify. The clock
  (`backtest_decided`) restarts when a test says to stay or a change is applied. A recommendation waiting for the owner
  leaves it alone, so the next test can withdraw it. The owner can apply any current recommendation at any time.
- Preferences saved before goals existed keep the owner's choices; a holding time and strategy list still at the old
  defaults move to the new ones (`upgrade_preferences()`, on load).

## Invariants

- **Same engine.** Every setup is replayed by `run_backtest`, so it uses `make_strategy()` and `decide()`.
- **Same rules.** `run_backtest` takes its default limits from `default_settings()`, applies `PDTGuard`, checks the
  daily loss limit once per check with every price, and never trades again after it trips (the bot waits for Resume).
  Unusable prices are skipped. With `spread_pct` at 0 it must make exactly the trades `BotRunner` makes.
- **No look-ahead.** A quarter is traded with the setup that scored best on the 504 days before it.
  Changing later prices must not change an earlier pick or result.
- **Costs are included**: `limit_offset_pct` and half of `DEFAULT_SPREAD_PCT` (0.05%, an assumption) on every order,
  plus a sell and rebuy when the pick changes.
- **Always next to a baseline**: buy and hold and the current strategy are measured over the same days.
- **Too little data gives no verdict**: at least 756 days are needed.
- **Repeatable.** A run saves its settings, preferences, date range, prices hash and `method_version`. Raise
  `METHOD_VERSION` when results change for the same input.
- **One way in.** Only `apply_recommendation()` writes a recommendation. It validates it, refuses it if the
  setup changed since the test, and marks the run as applied and by whom.
- **Automatic switching is for paper only** (owner's decision, 2026-12-24). It needs `trading_mode` to be exactly
  `paper` or unset, and never ends intraday trading or a `DAILY_STRATEGIES` style by itself. Those styles can be
  recommended, so on paper the bot may move into one, but leaving it waits for the owner. So does any other mode.
- It never touches `stocks`, the trading mode, a halt, the daily loss limit or the investment limits. It can change the stop-loss
  and the share of cash per buy, and the page lists those before they are applied.

## Suggested stocks (`tradingbot/suggestions.py`)

`suggest()` replays the chosen setup on each of `CANDIDATES` alone and `StockFinder` runs it in the background when the owner asks.

- The ranking uses everything but the last 252 days; those are only shown. Changing them must not change the ranking.
- It never writes a setting. The page fills in the list and the owner saves, which checks each new symbol with Robinhood.
- Every candidate is judged on the same days: one with a shorter or older history is left out, not guessed.
- `CANDIDATES` are companies that are large today, so their past is flattering. The page says so.
- Evidence that the ranking helps is thin: [notes/future/2026-12-26-long-styles.md](../../notes/future/2026-12-26-long-styles.md).

### The card on Home (`tradingbot/stock_ideas.py`)

- `pick_idea()` takes the first pick that is not on the list, not ignored in the last 90 days, has a correlation below 0.8 with
  every listed stock it can be compared with, and has a better return per fall than the average of everything compared.
- `StockIdeas` keeps the last search in the database. It searches weekly and when the setup changes, only while Home is
  open, and waits an hour after a failure. An idea found for another setup is never shown.
- Only `POST /api/stock-idea` with `add` changes the list, only for the idea on the card, and only once Robinhood confirms it can be traded.
- The card always gives the average beside the result, and says that choosing this way has not reliably beaten it.

## Strategies side by side (`tradingbot/comparison.py`)

On `/performance` the owner can start a comparison of two or three setups, each on its own pretend $10,000, next to buying and holding the same stocks. Nothing runs until they press Start.

- `freeze()` saves the setups, stocks, limits, costs, preferences, start day and `METHOD_VERSION` once; later settings don't change them. The first day is one whose close is still to come.
- `ComparisonKeeper.update()` runs in the strategy tester's thread and calculates everything again from closing prices after each trading day, through `run_backtest`. Days the program was off are therefore not lost. Like the backtests, it leaves out the pause on new buys at the fall limit.
- It reads prices and settings and writes only its own table. It never changes the strategy, the paper book or an order, and it doesn't count toward the conditions for real orders. It goes on while the bot is halted or live.
- A day counts only once every stock has a close. Until then the page names the day and the stock it waits for.
- "Too early to tell" until 60 trading days and 5 finished trades in every setup. Then the leader by the owner's goal needs to be as sure as their bar (90% by default) against each of the others. The result is looked at every day, so a lead that has only just passed the bar can still be luck.
- After a new `METHOD_VERSION` a running comparison stops with its last result, and the owner starts a new one.
- One runs at a time. Earlier ones stay in the database and on the page (the newest 20).

Tests: `tests/test_comparison.py`.

## Known limits

- The day-trade guard judges the simulated account's equity; the bot judges the real account's.
- A replay starts with no earlier day trades, trades whatever hours the prices cover, and sees one price per bar.
  Partial fills and orders that never fill are not modelled.
- Daily closes only: intraday strategies are reported as not testable, not guessed.
- Survivorship bias: today's list of stocks was chosen knowing how they did.
- On 300 sets of random prices (3 symbols, 5 years, RSI as the current strategy) 9 still produced a recommendation
  (2026-12-30, `METHOD_VERSION` 5). The checks reduce luck; they don't remove it.
- Picking the best of the last two years often picks badly. Why the bot trails buy and hold, with figures:
  [notes/future/2026-12-26-missed-profit-gap.md](../../notes/future/2026-12-26-missed-profit-gap.md).
- The daily loss limit is left out, as it can't trip with one decision a day.

## Tests

`tests/test_optimizer.py` (look-ahead, noise, costs of being wrong) and `tests/test_autotest.py` (schedule,
failures, applying, permissions). `tests/test_suggestions.py` and `tests/test_stock_ideas.py` cover the suggested stocks. `tests/test_backtest.py` runs the real bot loop and the backtest over the same
prices and compares every trade.
