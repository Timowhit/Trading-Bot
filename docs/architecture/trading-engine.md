# Trading engine

Covers strategies, decisions, risk rules, the loop, the paper portfolio and backtests.

## Flow

```text
broker prices -> strategy signal -> decide() -> PDT guard -> executor fill and journal (saved together) -> notification, dashboard
                 BUY/SELL/HOLD/WAIT  sizing, exits            execution.py     Store
```

| Part | File | Role |
|---|---|---|
| Strategies | `tradingbot/strategy.py` | Turn a price history into a signal. They never see cash, positions or the broker, and never place orders |
| Decision | `tradingbot/engine.py` | `decide()`: exits first, then sizing. Returns a `Decision` with a reason in plain words |
| Risk rules | `tradingbot/risk.py` | Limit price, stop-loss and take-profit, `PDTGuard`, `DailyLossGuard` |
| Loop | `tradingbot/bot.py` | `BotRunner`: one thread, one pass per interval (intraday) or per day (swing) |
| Execution | `tradingbot/execution.py` | `PaperExecutor` fills at once; `LiveExecutor` tracks real orders (switched off). See [automated-trading.md](automated-trading.md) |
| Day state | `tradingbot/day_state.py` | What must survive a restart until the day ends |
| Books | `tradingbot/paper.py` | Cash and positions, saved in the database: one book for paper, one for real |
| Backtest | `tradingbot/backtest.py` | Replays bars through the same strategy and `decide()` |
| Figures | `tradingbot/performance.py` | Return, drawdown, win rate, daily profit and loss |

## Invariants

- One position per symbol: buy only when holding none, sell the whole position.
- Exits come before signals: a stop-loss sells even when the strategy says HOLD.
- After a stop-loss, that symbol is not bought again the same day, even after a restart.
- A price of zero or less means "no quote": no signal, no order.
- Paper fills happen at the limit price, which is worse than the last price by `limit_offset_pct` (at least one cent). That is the only trading cost modelled.
- Shares are whole numbers. Percentages are fractions (0.05 is 5%).
- The kill switch and the daily loss limit write `trading_halted`. `start()` refuses while it is set, and a halt in the middle of a pass stops the remaining symbols.
- Swing mode decides once per trading day, `swing_decision_lead_minutes` before the close, using completed daily closes plus the current price. Today's partial bar is excluded.

## Where a backtest differs from the live bot

Known differences. Anything else is a defect.

| Difference | Effect |
|---|---|
| Risk defaults: the backtester starts with stop-loss and daily loss limit off, the bot with both at 5% | Pass the live values with `--set` or `--settings` to compare like with like |
| A daily-loss halt ends at the next day in a backtest, but lasts until Resume in the bot | A backtest trades on after a bad day that would have stopped the bot |
| The PDT guard is not modelled | A backtest may sell on a day the bot would have been held back |
| One price per bar instead of a check every `check_interval` seconds | Moves inside a bar are missed |
| No slippage beyond the limit offset, no partial fills, no taxes | Results are optimistic, most of all for frequent trading |

Symbols chosen today for a test of past years already survived those years. Say so when reporting such a result.

## Judging a strategy

1. Split the history: tune on the earlier part, report on the later part you did not look at.
2. Compare with buy-and-hold for the same symbols and period, after costs.
3. Report return, maximum drawdown, trades, win rate, period, symbols, settings and data source.
4. Try neighbouring settings. A result that collapses when a window moves from 20 to 22 was fitted to noise.
5. A handful of trades proves nothing, however good they look.

## Tests

`tests/test_strategies.py` (signals), `tests/test_risk_engine.py` (decisions, guards), `tests/test_swing.py` (parity and swing timing), `tests/test_backtest.py`, `tests/test_bot_runner.py`, `tests/test_journal_paper_loop.py` (the whole loop), `tests/test_failure_modes.py`.
