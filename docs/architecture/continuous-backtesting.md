# Continuous backtesting

Re-tests the user's strategy after every trading day and recommends a change only when it holds up on
prices the choice had not seen.

| File | Role |
|---|---|
| `tradingbot/preferences.py` | Preferences, their validation, the setups they allow and the score that ranks results |
| `tradingbot/optimizer.py` | `evaluate(history, settings)`: the walk-forward test. Pure: no network, database or clock |
| `tradingbot/autotest.py` | `StrategyTester` (when to run, saving, notifying) and `apply_recommendation()` |
| `tradingbot/web/backtests.py` | `/backtests` and `/api/backtests`, `/run`, `/apply` |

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
  `paper` or unset, and never ends intraday trading by itself. Any other mode waits for the owner.
- It never touches `stocks`, the trading mode, a halt, the daily loss limit or the investment limits. It can change the stop-loss
  and the share of cash per buy, and the page lists those before they are applied.

## Known limits

- The day-trade guard judges the simulated account's equity; the bot judges the real account's.
- A replay starts with no earlier day trades, trades whatever hours the prices cover, and sees one price per bar.
  Partial fills and orders that never fill are not modelled.
- Daily closes only: intraday strategies are reported as not testable, not guessed.
- Survivorship bias: today's list of stocks was chosen knowing how they did.
- On 100 sets of random prices (3 symbols, 5 years) 12 still produced a recommendation. A second
  100 sets gave 20, and 22 once the spread was charged (2026-12-25). The checks reduce luck; they don't remove it.
- Picking the best of the last two years often picks badly. Why the bot trails buy and hold, with figures:
  [notes/future/2026-12-26-missed-profit-gap.md](../../notes/future/2026-12-26-missed-profit-gap.md).
- The daily loss limit is left out, as it can't trip with one decision a day.

## Tests

`tests/test_optimizer.py` (look-ahead, noise, costs of being wrong) and `tests/test_autotest.py` (schedule,
failures, applying, permissions). `tests/test_backtest.py` runs the real bot loop and the backtest over the same
prices and compares every trade.
