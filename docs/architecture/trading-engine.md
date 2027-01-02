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
| Risk rules | `tradingbot/risk.py` | Limit price, stop-loss and take-profit, `PDTGuard`, `DailyLossGuard`, `buy_room` |
| Loop | `tradingbot/bot.py` | `BotRunner`: one thread, one pass per interval (intraday) or per day (swing) |
| Execution | `tradingbot/execution.py` | `PaperExecutor` fills at once; `LiveExecutor` tracks real orders. See [automated-trading.md](automated-trading.md) |
| Day state | `tradingbot/day_state.py` | What must survive a restart until the day ends |
| Books | `tradingbot/paper.py` | Cash and positions, saved in the database: one book for paper, one for real |
| Backtest | `tradingbot/backtest.py` | Replays bars through the same strategy and `decide()` |
| Paper check | `tradingbot/paper_check.py` | Replays the days of the paper run and compares the trades |
| Side by side | `tradingbot/comparison.py`, `comparison_keeper.py` | Replays fixed setups on the days since the owner started a comparison |
| Figures | `tradingbot/performance.py` | Return, drawdown, win rate, daily profit and loss |

## Invariants

- One position per symbol: buy only when holding none, sell the whole position. Only `core_trend` differs (next line).
- `core_trend` has the signals of `trend_hold`. On a sell signal `decide()` keeps `core_pct` of the position, rounded down like any order, and on the next buy signal it buys back what is missing, within every limit. The book saves the size before the partial sale (`PaperPortfolio.full_shares`), so the core is not cut again the next day or after a restart. If a limit allows only part of the shares, what is then held becomes the full position. A stop-loss or take-profit sells the core too, and it returns only with the next buy signal. A stock taken off the list is never bought back.
- `core_trend` is for paper only (`core_style_problem()`): saving it, applying it or starting with it on a real account is refused.
- `trend_hold` is invested unless the price is `trend_buffer` below its slow average. A rebound of `trend_rebound` from the 63-price low, above the 20-price average, buys back below the slow average and outranks its sell signal.
- `mid_term` and `long_term` own a stock that costs more than it did 126 or 252 trading days ago and sell once it is 3% or 5% below that price. `buy_hold` always says BUY, so only an exit rule sells.
- Those three (`DAILY_STRATEGIES`) count days. `is_swing()` is true for them whatever `timeframe` says, and saving one with an intraday timeframe is refused. The default stop-loss is not loosened for them.
- Exits come before signals: a stop-loss sells even when the strategy says HOLD.
- After a stop-loss, or after the owner sold it by hand in the real account, that symbol is not bought again the same day, even after a restart.
- A price of zero or less means "no quote": no signal, no order.
- Paper fills happen at the limit price, which is worse than the last price by `limit_offset_pct` (at least one cent). A backtest also charges half of `spread_pct` on every order (0.05% by default, an assumption); the paper portfolio does not.
- At most `max_invested_pct` (80%) of the portfolio is invested, and at most `max_similar_pct` (80%) in stocks that move together (owner's decision, 2026-12-26; 50% before). At equal numbers the total limit is the one that holds; the second works again when it is set lower. `buy_room()` works out what is left and `decide()` makes the buy smaller or skips it. The limits hold back buys only: rising prices can carry a holding past them, and nothing is sold for that.
- Stocks move together when their daily returns had a correlation of at least 0.8 over the last 126 trading days, up to yesterday. A group includes stocks linked through another held one. Two stocks with fewer than 60 days in common, or whose prices can't be loaded, count as moving together, so missing data never allows a larger bet. One stock alone is a group too.
- Open real buy orders count as invested. Each stock's daily prices are fetched once a day, only when there is a buy signal while something is held.
- Shares are whole numbers, unless `fractional_shares` is on: then a buy is rounded down to 6 decimals, must be at least $1 and keeps 0.2% of the cash for the spread, and `min_shares_to_buy` is not used. It is off by default and for paper only: saving, the mode switch and the start refuse it for a real account, and `LiveExecutor.buy` refuses any fraction. A fraction already held is sold in full after it is switched off.
- Percentages are fractions (0.05 is 5%).
- The kill switch and the daily loss limit write `trading_halted`. `start()` refuses while it is set, and a halt in the middle of a pass stops the remaining symbols.
- At the largest fall the owner accepts (`drawdown_limit()`), measured from the portfolio's highest value, new buys pause (owner's decision, 2026-12-30). Signals, stop-losses and other sales go on. `FallState` in `tradingbot/fall_state.py` saves the best profit and the pause per account, so both survive restarts, settings saves and presets. Only `resume_buying()` ends a pause, and the next fall then counts from the value at the next check. Clearing a halt does not end it. It applies to paper and real accounts.
- Swing mode decides once per trading day, `swing_decision_lead_minutes` before the close, using completed daily closes plus the current price. Today's partial bar is excluded.

## Where a backtest differs from the live bot

Known differences, with those under "Known limits" in [continuous-backtesting.md](continuous-backtesting.md). Anything else is a defect.

| Difference | Effect |
|---|---|
| One price per bar instead of a check every `check_interval` seconds | Moves inside a bar are missed |
| No pause on new buys at the largest accepted fall, as nobody is there to press Resume buying | A test that falls past the limit goes on buying. It is refused as a recommendation for that fall |
| Similarity is judged on the bars in the test, not on six months of daily prices from the broker | A test of a few days of intraday bars treats all stocks as moving together, so it may buy less |
| No slippage beyond the limit offset and the assumed spread, no partial fills, no taxes | Results are optimistic, most of all for frequent trading |

Symbols chosen today for a test of past years already survived those years. Say so when reporting such a result.

## Judging a strategy

1. Split the history: tune on the earlier part, report on the later part you did not look at.
2. Compare with buy-and-hold for the same symbols and period, after costs.
3. Report return, maximum drawdown, trades, win rate, period, symbols, settings and data source.
4. Try neighbouring settings. A result that collapses when a window moves from 20 to 22 was fitted to noise.
5. A handful of trades proves nothing, however good they look.

## Tests

`tests/test_strategies.py` (signals), `tests/test_risk_engine.py` (decisions, guards), `tests/test_investment_limits.py`, `tests/test_fall_limit.py` (pause on new buys), `tests/test_swing.py` (parity and swing timing), `tests/test_backtest.py`, `tests/test_fractional_shares.py`, `tests/test_bot_runner.py`, `tests/test_journal_paper_loop.py` (the whole loop), `tests/test_failure_modes.py`.
