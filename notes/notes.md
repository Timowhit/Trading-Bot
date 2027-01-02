# Project notes: goals, plans and decisions

This file owns **why** and **what next**; it does not track status. Task status lives only in [actions.md](actions.md) (refer to a task by ID), QA findings in [tester_findings.md](tester_findings.md), and finished work in [archive.notes.md](archive.notes.md).

## 1. Active project requests

From the owner, 2026-12-24 (part spoken): improve the trading strategies; backtest continuously and automatically, based on the owner's preferences; automate the trading; refresh the page's look; and work to the Wedding repository's standards for structure, testing and failure testing.

| Request | Task |
| --- | --- |
| Wedding's standards, skills and failure testing | REQ-001 |
| Better strategies through continuous, preference-driven backtesting | REQ-002 |
| Automated trading, paper by default with a real-account option | REQ-003 |
| New look for the pages | REQ-004 (done, archived) |
| Mid-term, long-term and buy-and-hold styles; suggested stocks and funds (2026-12-26) | REQ-005 |
| Fewer tabs and a simpler page with suggestions, "while still having the power and options" (2026-12-26) | REQ-006 |
| Choose strategies by the highest ratio of profit to loss within the owner's risk limit (2026-12-30) | REQ-007 |
| A list of ideas and plans, run through together, the owner approving decisions as they come | this list |

## 2. Plan

The order Claude proposes. Each step depends on the one before.

1. **Finish the goals in progress:** check REQ-002 and REQ-003 on the hosted bot (REQ-001 and REQ-004 are done).
2. **Close the P0 fixes:** CLD-002, CLD-003, CLD-004 and CLD-017 are fixed (archived).
3. **Collect evidence:** reconnect Robinhood (ENG-007), test on real prices (ENG-002), then run the paper trial (ENG-005) while the rest of the list is built.
4. **Consider real money:** meet the [five conditions](../docs/architecture/automated-trading.md#before-real-orders) (ENG-005, ENG-008, CLD-024); the owner then makes the switch (ENG-006).
5. **Consider selling it:** SHR-007, only once the bot has a record.

## 3. Current state (commit `6372f8b`, 2026-12-25)

- Paper trading only. The owner allowed the connection for real orders in the code on 2026-12-31; it has not been used. What the bot does and how it stays safe: [docs/architecture/](../docs/architecture/).
- **No evidence that the strategies beat the market.** On real daily prices from 1999 to 2018 (S&P 500, Nasdaq, Google; 54 overlapping runs) they made 1.7% a year on unseen prices against 5.8% for buy and hold, with a largest fall of 12% against 38%. Measured in pull request #21, before the changes in #27. Not yet tested on the owner's own stocks (ENG-002).
- Hosted on Render's Starter plan with a 1 GB disk. Checked on 2026-12-25 after #40: logged in to Robinhood since 12:22 PM Eastern, running on paper with RSI on daily prices for VTI, SPY, IWM, XLF and VB, and waiting for the market to open.

## 4. Important decisions

Most recent first. The owner's words are quoted.

- **2027-01-02, fractional shares (decision card, was SHR-010):** build it switched off, for paper only. The owner turns it on after the paper run (ENG-009).
- **2027-01-02, strategies side by side (decision card, was SHR-011):** approve way A, which replays only the days after the start and never touches the bot.
- **2026-12-31, when the paper run counts (decision card, was SHR-009):** at least 20 trading days and one buy with its sale, and every trade also appears in a backtest of the same days.
- **2026-12-30, largest fall (decision card):** when the portfolio has fallen as far as the owner accepts, the bot keeps its holdings, tells the owner and buys nothing new until they press Resume. Before, that limit only filtered backtests. Built as CLD-030.
- **2026-12-30, choosing strategies (decision card):** build the plan of REQ-007 on paper: the profit-to-loss goal, all styles, a 90% proof bar, a held core plus trend-following, and Add or Ignore suggestions. No approach tested reliably beat buy and hold.
- **2026-12-30, missing shares (decision card, was CLD-028):** keep the manual path. No button clears a missing-share hold; the owner buys back or sells by hand, and the bot buys nothing new until the account matches. Revisit before real orders.
- **2026-12-26, simpler page (decision card):** four sections (Home, Strategy, Results, Settings) instead of seven tabs, suggestions on Home, advanced options folded, and the app opens on Home instead of asking for a strategy. Nothing is deleted. Built as REQ-006.
- **2026-12-25, before real orders (decision card, was SHR-002):** the owner approved five conditions, listed in [automated-trading.md](../docs/architecture/automated-trading.md#before-real-orders). They replace Claude's earlier proposal of 3 months and 30 trades.
- **2026-12-26, Robinhood's written confirmation (Support, in the owner's email):** a rule-based program on the owner's own account needs no separate approval for personal use; the hosted redirect address was submitted to be allowlisted (not yet confirmed); unattended orders are allowed once the owner authorizes the connection, unless trade approvals are on in the Robinhood app. Real orders stay off; the five conditions still apply.
- **2026-12-24, Robinhood's written answer:** Robinhood Support emailed the owner that "a python program you run yourself can connect to the Trading MCP using your own Robinhood sign-in", with no separate approval, for personal, noncommercial use under its terms. A hosted program's redirect address must be allowed by Robinhood first (ENG-008). It replaces the support chat of the same day, which could not confirm this. It does not mention unattended orders. The owner keeps the email; it is not in this repository.
- **2026-12-26, more in similar stocks (decision card, was SHR-008):** raise the limit on stocks that move together from 50% to 80%, knowing that falls grow with it. Claude had recommended keeping 50%. The 80% limit in total stays.
- **2026-12-25, how much to invest (decision card):** at most 80% of the money in total, and 50% in stocks that move together. Built as CLD-007.
- **2026-12-24, real money:** "Default to paper trading, but always add the option for real account use."
- **2026-12-24, hosting (decision card, was SHR-001):** Render's paid Starter plan for the paper trial. The service is already on it.
- **2026-12-24, automatic strategy switches (decision card, was SHR-004):** automatic on paper, ask the owner first on a real account.
- **2026-12-24, real orders (decision card, was SHR-003):** Robinhood Agentic Trading, built only if Robinhood support confirms that a program without AI may use it. Claude had recommended Alpaca.
- **2026-12-24, how we work:** Claude carries out what it can alone; the owner reviews and approves decisions as they come up.
- **Strategy timeframe (old item A6):** "Yes, it should have as many possibilities as we can reliably make." Built as intraday or daily swing, for any preset (PR #13).
- **Project direction (old item A5):** "This is for personal use but I want it to reach a level of compliance for app distribution sales or commission on profit." See SHR-007.
- **Hosting (old item A3):** Render, on the free plan "until proven to do well". Replaced by the 2026-12-24 decision above.
- **Structure:** Python and Flask throughout, with no second Node server. Wedding is a model for standards, not for code.

## 5. Outstanding questions

The decisions waiting for the owner are the `SHR-` tasks in [actions.md](actions.md).
