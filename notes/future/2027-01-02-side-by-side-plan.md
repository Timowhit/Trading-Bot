# Plan: compare strategies side by side

Plan for CLD-041, 2027-01-02. **Approved by the owner on 2027-01-02 and built (SHR-011).** How it works now: [continuous-backtesting.md](../../docs/architecture/continuous-backtesting.md#strategies-side-by-side-tradingbotcomparisonpy).

## What you would get

A section on the Performance page with up to three strategies, each starting with the same pretend money on the same day, next to buy and hold. Every strategy and its settings are fixed on day one. That is the point: nobody, the bot included, could have picked them knowing what came next.

## Recommended way: replay only the days since the start

Once a day after the close, run each fixed setup through `run_backtest()` on the closing prices since the start day.

| | A. Replay the new days (recommended) | B. Several live paper portfolios |
|---|---|---|
| Changes to the bot's loop | None | It would decide for several portfolios every day |
| Can it disturb the paper run or a real order? | No: it never sees the bot's book, settings or orders | Possible, needs new guards |
| Bot stopped or restarted | No gap: the missed days are replayed | Missing days |
| Price used | Official close | The price about 15 minutes before the close |
| Work | Small: reuses the engine, saved prices and the charts | Large |

A's weakness is the price difference. The paper check (CLD-034) already measures how much that matters on the real paper run.

## How it would work

- **Start:** the owner picks two or three setups and presses Start comparison. The setups, stocks, limits, costs, start day and $10,000 each are saved and never edited. Changing anything means a new comparison; old ones stay visible.
- **Each day:** in the background thread that already runs the backtests, after the closes are final, using the prices the bot already saves.
- **Storage:** one new table, `comparisons`. Existing tables are not touched.
- **Shown:** return, largest fall, ratio, trades and days so far, with buy and hold, and a line chart. On the page and in text, not by color alone.
- **Honest wording:** "Too early to tell" until there are at least 60 trading days and 5 finished trades in each setup. After that it shows how sure the lead is, with the same 90% bar as the backtests. The 60 and the 5 are Claude's proposal.
- **Never:** switches the strategy, places an order, or counts toward the conditions for real orders.

## Suggested first comparison

RSI 21, 35, 65 (the paper setup), `core_trend` and long-term, on the owner's own stocks. They behave differently: dip buying, a held core, and a slow trend.

Expect slow answers. RSI finished about two to six trades a year in the past-price tests, so a fair verdict may take a year or more.

## What can go wrong, and the safe outcome

| Failure | Outcome |
|---|---|
| Robinhood can't be reached, or a close is missing | That day waits; the page says through which day it counts |
| A stock splits | Prices are fetched again as a whole, so both sides stay comparable |
| A later version changes the engine's results | The version is saved with each comparison; the page says so and starts a new one instead of rewriting history |
| The bot is halted or on the real account | The comparison goes on, because it trades nothing |
| Saving fails or the program restarts | The day is calculated again; the result is the same |

## Building it

1. The calculation (`tradingbot/comparison.py`, no network or database) with tests: same result as `run_backtest`, fixed settings, no day before the start, missing closes, holidays.
2. Storage and the daily job, with tests for restarts, failures and that the paper book, settings and orders are unchanged.
3. The page, checked at phone width and in both themes.

One pull request, off until the owner presses Start comparison. No new dependency. It can be built while the paper run goes on.

## Decisions for the owner

1. Approve way A. **Recommended.**
2. The three setups above, or others. This can wait until the page is there.
