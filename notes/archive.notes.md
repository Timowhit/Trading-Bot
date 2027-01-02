# Archive: completed and retired work

Permanent record. Open work lives in [actions.md](actions.md). Add new records at the end of their section; never rewrite an existing one, add a note under it. Each record gives source, owner, final status, date, evidence and outcome.

## 1. Completed tasks

### SHR-001: Where the bot runs

- **Source:** old item A3 and the hosting decision card. **Owner:** Engineer and Claude. **Final status:** Completed, 2026-12-24.
- **Evidence:** Render lists the service on the Starter plan with a 1 GB disk at `/var/data`.
- **Outcome:** the owner chose Starter; nothing had to change. The task had wrongly assumed the free plan, from the owner's earlier answer in A3.

### SHR-003: Which connection places real orders

- **Source:** the comparison in CLD-001 (pull request #18) and a decision card. **Owner:** Engineer and Claude. **Final status:** Completed, 2026-12-24.
- **Outcome:** Robinhood Agentic Trading, on condition that Robinhood support confirms a program without AI may use it (ENG-008). The connection is CLD-019. Reopens if the answer is no.

### SHR-004: Whether backtesting may switch the strategy by itself

- **Source:** decision card. **Owner:** Engineer and Claude. **Final status:** Completed, 2026-12-24.
- **Outcome:** automatic on paper, ask first on a real account. Built as part of REQ-002 and REQ-003.

### Findings fixed by pull request #16

- **Owner:** Claude. **Final status:** Fixed, merged 2026-12-24. **Evidence:** regression tests in `tests/test_failure_modes.py`, run in that pull request's checks.
- QA-002: A settings save can undo the kill switch
- QA-003: A damaged settings file stops settings from loading
- QA-012: A halt did not always stop trading at once
- QA-013: Impossible settings and prices were accepted

### REQ-001: Bring the Wedding repository's standards here

- **Source:** the owner's request, 2026-12-24. **Owner:** Claude. **Final status:** Done, in pull requests #16 (merged 2026-12-24) and #23 (this record is filed with it).
- **Evidence:** `scripts/check.sh` and the pull request checks pass; new tests `tests/test_failure_modes.py`, `tests/test_architecture.py`, `tests/test_route_access.py`, `tests/test_repo_hygiene.py` and `tests/test_claude_hooks.py`. Not run: real Robinhood, Windows, a Render deploy.
- **Outcome:** `CLAUDE.md`, `docs/architecture/`, ten skills, edit hooks, dependency and secret scans. Known gaps are in `docs/architecture/failure-modes.md`.

### Fixed by pull request #22: CLD-002, CLD-003, CLD-004 and the findings behind them

- **Source:** the code review of 2026-12-24. **Owner:** Claude. **Final status:** Fixed, 2026-12-24, in force once pull request #22 merges. **Evidence:** regression tests in `tests/test_automation.py`, run by `scripts/check.sh`. Tested only against a simulated Robinhood.
- QA-001 (CLD-002): One failed check skipped the whole day in swing mode. It is now retried.
- QA-004 (REQ-003): A restart reset the daily loss limit and the block on re-buying after a stop-loss. Both are now saved.
- QA-005 (REQ-003): Shares of a removed symbol were never sold. The bot now watches them until they are sold.
- QA-006 (CLD-003): A missing quote hid a loss. The last known price is used, and no new position opens.
- QA-007 (CLD-004): Paper and real equity records overwrote each other. They now have separate tables.
- QA-011 (REQ-003): An expired Robinhood login went unnoticed. The bot now says so, and carries on after reconnecting. Reconnecting the hosted bot is still ENG-007.

### CLD-006: Record the true reason for each trade (QA-009)

- **Source:** QA-009. **Owner:** Claude. **Final status:** Fixed in pull request #21, 2026-12-25.
- **Evidence:** `test_reason_names_the_strategy_that_signalled` in `tests/test_risk_engine.py`.
- **Outcome:** the journal names the strategy behind each signal. Trades already in the journal keep their old text.

### REQ-004: Redesign the look of the pages

- **Source:** the owner's request, 2026-12-24. **Owner:** Claude. **Final status:** Merged in pull request #20, 2026-12-25.
- **Evidence:** page tests in `tests/test_pages.py`. The owner's own look at every page is still open as ENG-003.
- **Outcome:** `docs/architecture/design.md` describes the look.

### CLD-020: Keep the Robinhood login after a restart (QA-016)

- **Source:** an old `ROBINHOOD_TOKEN` setting hid the login saved by **Connect Robinhood**, so each deploy lost it. **Owner:** Claude. **Final status:** Fixed in pull request #24, merged 2026-12-25.
- **Evidence:** `test_redeploy_tries_every_saved_session` in `tests/test_saved_session.py` failed before the fix. Not yet seen working with a real login: the owner has to reconnect first (ENG-007).

### CLD-021: The hosted bot's messages were missing from Render's log (QA-017)

- **Source:** a defect found in Render's log on 2026-12-25. After #19 no message from the bot appeared, only Render's own lines, so a login or trading problem could not be seen there. **Owner:** Claude. **Final status:** Fixed 2026-12-25, in the pull request that files this record.
- **Cause:** Python holds back printed text when it goes to a host's log. Flask's development server happened to push it out; the new server does not.
- **Evidence:** `test_program_serves_with_the_production_server` in `tests/test_server.py` failed before the fix, once it stopped inheriting `PYTHONUNBUFFERED`, which had hidden the problem. Check Render's log after the deploy.

### CLD-001: Compare the ways to place real orders

- **Owner:** Claude. **Final status:** Completed, merged with pull request #22 on 2026-12-25 (written in #18).
- **Outcome:** `notes/future/2026-12-24-real-order-connections.md`. It led to the decision in SHR-003.

### CLD-018: Refuse to start on a damaged secrets file (QA-015)

- **Source:** QA-015. **Owner:** Claude. **Final status:** Fixed in pull request #25, merged 2026-12-25.
- **Evidence:** the "secrets file" tests in `tests/test_failure_modes.py`, reported there as failing before the fix. Not run on Windows.
- **Outcome:** the dashboard refuses to start when the secrets file is damaged, and the file is saved in one step.

### Findings fixed after pull request #16

- QA-016: An old `ROBINHOOD_TOKEN` hides the login saved by Connect Robinhood (see CLD-020)
- QA-015: A damaged secrets file removes the dashboard password (see CLD-018)
- QA-017: The hosted bot's messages are missing from Render's log (see CLD-021)
- QA-014: A crash can lose the record of a trade (see CLD-017)
- QA-008: The backtest does not follow the bot's rules (see CLD-005)
- QA-018: A crash just after a trade can lose its day-trade count (see CLD-022)

### CLD-017: Save a trade and the portfolio change together (QA-014)

- **Source:** QA-014, found by reading the code. **Owner:** Claude. **Final status:** Fixed, 2026-12-25, in force once its pull request merges.
- **Evidence:** `tests/test_trade_atomicity.py` kills the program between the two steps, for buys and sells, on paper and on a simulated real account, and makes the database refuse each write. Not tested against a real broker.
- **Outcome:** the trade, the cash and shares, and a real order's progress are saved in one transaction or not at all. Resetting the paper portfolio is now all-or-nothing too. The day-trade count is still saved separately (QA-018).

### CLD-005: Make the backtest follow the bot's rules (QA-008)

- **Source:** QA-008, found by reading the code. **Owner:** Claude. **Final status:** Fixed in pull request #27, merged 2026-12-25.
- **Evidence:** `test_backtest_makes_exactly_the_trades_the_bot_makes` in `tests/test_backtest.py` compares the real bot loop with the backtest, trade by trade, on made-up prices. Not run on real prices (ENG-002).
- **Outcome:** the same default limits, a daily loss halt that lasts, the day-trade guard, and a cost for the gap between buying and selling prices (0.05%, an estimate, not measured).

### CLD-022: Save the day-trade count with the trade (QA-018)

- **Source:** QA-018, found by reading the code during CLD-017. **Owner:** Claude. **Final status:** Fixed, 2026-12-25, in force once its pull request (#35) merges.
- **Evidence:** the crash and failed-save tests in `tests/test_automation.py`, on paper and on a simulated real account, failed before the fix. Not tested against a real broker.
- **Outcome:** the day trade and the "sold by a stop-loss today" mark are saved with the trade or not at all. Paper day trades moved from the settings file to the database; the old ones still count.

### CLD-009: A record of every change, with a page to read it

- **Source:** the owner's list. **Owner:** Claude. **Final status:** Built, 2026-12-25, in force once its pull request merges.
- **Evidence:** `tests/test_activity.py`; the page checked in a browser at desktop and phone width.
- **Outcome:** the Activity page lists settings changes with old and new values, starts, stops with the reason, halts, account switches, Robinhood logins, paper resets and real orders. Hand edits of the settings file are not recorded.

### CLD-007: Limits on the total invested and on similar stocks

- **Source:** the owner's list; numbers chosen by the owner on 2026-12-25. **Owner:** Claude. **Final status:** Built, 2026-12-25, in force once its pull request merges.
- **Evidence:** `tests/test_investment_limits.py`, and `test_backtest_and_bot_apply_the_investment_limits_alike` in `tests/test_backtest.py`. Replayed with four strategies (default settings, crossover at 20/50 days) on daily prices of the S&P 500, Nasdaq (1999 to 2018) and Google (2004 to 2013): at 25% of cash per buy the limits changed almost nothing. At 35% the largest fall was lower in all 8 comparisons (by 0.6 to 6.5 points) and the yearly return was lower in 5, higher in 2 and equal in 1 (from 0.4 points lower to 0.7 higher). Not tested on the owner's stocks.
- **Outcome:** a buy is made smaller or skipped when it would pass 80% in total or 50% in stocks that move together. Both numbers are on the Settings page.

### CLD-013: A page for each stock

- **Source:** the owner's list. **Owner:** Claude. **Final status:** Built, 2026-12-25, in force once its pull request merges.
- **Evidence:** `tests/test_symbol_page.py`; the page checked in a browser with made-up prices and trades at desktop and phone width. Not run with real prices (ENG-007).
- **Outcome:** a price chart with the bot's buys and sells, how far the price is from the next buy or sell, and every trade in the stock. Opened by clicking a stock on the dashboard, journal or Performance page.

### QA-019: The Strategy page replaced your settings after 30 seconds

- **Defect, high.** Read in the code while building CLD-015, 2026-12-25. The page opens on the first visit after every restart or deploy. Left alone for 30 seconds, it applied the suggested preset, replacing the stock list, SMA settings, cash per stock and check interval. When Robinhood was unreachable the suggestion was always Sideways Income.
- **Final status:** Fixed with CLD-015, in force once its pull request merges. Now the dashboard opens and nothing changes. **Test:** `test_strategy_page_never_applies_a_preset_by_itself`.

### CLD-014: Check symbols when they are added

- **Source:** the owner's list. **Owner:** Claude. **Final status:** Built, 2026-12-25, in force once its pull request merges.
- **Evidence:** `tests/test_symbol_check.py`, against a simulated Robinhood. Not run against the real one (ENG-007).
- **Outcome:** saving refuses a new symbol that doesn't exist or can't be bought. If Robinhood can't be asked, it saves and names what was not checked.

### CLD-015: Show what will change before a preset is applied

- **Source:** the owner's list. **Owner:** Claude. **Final status:** Built, 2026-12-25, in force once its pull request merges.
- **Evidence:** `tests/test_presets.py`; both pages checked in a browser at desktop and phone width.
- **Outcome:** the Strategy and Settings pages list each change, stocks the bot still holds, and settings the chosen strategy doesn't use. Fixes QA-019.

### CLD-016: Refresh the README

- **Source:** the owner's list. **Owner:** Claude. **Final status:** Done, 2026-12-25. Pages, endpoints, files, limits and strategies were compared with the code.

### CLD-012: Performance page against SPY, profit calendar and time held

- **Source:** the owner's list. **Owner:** Claude. **Final status:** Built, 2026-12-25, in force once its pull request merges.
- **Evidence:** `tests/test_performance_page.py`; the page checked in a browser with made-up results, at desktop and phone width. Not run with real SPY prices, which need the Robinhood connection (ENG-007).
- **Outcome:** a chart and a figure compare the bot with the same money in SPY, a calendar shows each day's profit, and a table lists closed trades with how long each was held.

### SHR-002: What must be true before real orders

- **Source:** the owner's decision card. **Owner:** Engineer and Claude. **Final status:** Decided, 2026-12-25.
- **Outcome:** five conditions, kept in `docs/architecture/automated-trading.md` under "Before real orders". Still open: ENG-008 (1), ENG-005 (2), CLD-024 (3) and ENG-006 (4).
- **Condition 5 is built:** the bot compares its holdings with Robinhood before every buy. **Evidence:** tests in `tests/test_execution.py` and `tests/test_rh_agent.py`, against a simulated Robinhood only.

### CLD-011: Proper logging instead of `print`

- **Source:** the owner's list. **Owner:** Claude. **Final status:** Built, 2026-12-25, in force once its pull request merges.
- **Evidence:** `tests/test_logs.py`, `tests/test_server.py` (the real program writes the file; a second copy does not). Started by hand in cloud and local mode. Not run on Windows.
- **Outcome:** every message has an Eastern time, a level and its source, on the console and in `bot.log`, which stays under about 10 MB. Logins, tokens and account numbers are hidden, also in what `robin_stocks` prints. Market-closed messages appear once instead of every minute.

### CLD-010: Warn before the Robinhood login ends

- **Source:** the owner's list. **Owner:** Claude. **Final status:** Built, 2026-12-25, in force once its pull request merges.
- **Evidence:** `tests/test_login_life.py`, against a simulated Robinhood; both pages checked in a browser with made-up dates. Renewing has not been tried with a real login.
- **Outcome:** the dashboard and the Connect page show when the login ends, a warning and a daily message come in the last 3 days, and **Log in again now** renews it early. Before, a working login could not be renewed.

### CLD-025: Look for strategies that miss less of a climb

- **Source:** the owner, 2026-12-26: "There is still a large gap of missed out profit." **Owner:** Claude. **Final status:** Built, 2026-12-26, in force once its pull request merges.
- **Evidence:** [the study](future/2026-12-26-missed-profit-gap.md); `tests/test_strategies.py`, `tests/test_swing.py` (live equals backtest). Not run on the owner's own funds.
- **Outcome:** a new strategy, `trend_hold`, joins the ones the backtester tries. It beat RSI in two of three unseen periods and lost in one, so it is not a proven replacement. The gap can't be closed without larger falls. Follow-up: SHR-008.

### SHR-008: Raise the limit on stocks that move together

- **Source:** the owner's decision card. **Owner:** Engineer and Claude. **Final status:** Decided and built, 2026-12-26, in force once its pull request merges.
- **Evidence:** `tests/test_investment_limits.py`; figures in [the study](future/2026-12-26-missed-profit-gap.md).
- **Outcome:** the default is 80% instead of 50%. A settings file that already holds 50% keeps it until the owner changes it on the Settings page.

### CLD-023: Go on trading after the owner sells the bot's shares by hand

- **Source:** the holdings check in pull request #41. **Owner:** Claude. **Final status:** Built, 2026-12-26, in force once its pull request merges.
- **Evidence:** `tests/test_execution.py`, `tests/test_automation.py` and `tests/test_rh_agent.py`, against a simulated Robinhood. Whether Robinhood lists orders placed by hand the same way has not been checked (CLD-019).
- **Outcome:** a sale by hand, full or partial, is booked from Robinhood's own order at the next price check and buying resumes. Nothing is guessed: missing shares without a matching sale still stop new positions. Follow-up: CLD-028.

### CLD-026: Test the kill switch and crashes, and fix what the tests found (QA-020)

- **Source:** condition 3 of SHR-002, asked for on 2026-12-26. **Owner:** Claude. **Final status:** Fixed, 2026-12-26, in force once its pull request merges.
- **Finding QA-020 (defect, reproduced):** the kill switch could come too late in three cases. A buy the bot was preparing was still placed; an automatic start in the instant before the halt was saved could trade once more; and if the halt could not be saved (disk full), the bot started again by itself.
- **Evidence:** `tests/test_kill_switch_and_crashes.py`: 9 of its 28 tests failed before the fix. The crash tests, which kill the whole program right after a buy, a sale, a sent order and a halt, passed without a change. Paper and a simulated real account only; not tried on Render (CLD-024) or against a real broker.
- **Outcome:** a halt counts from the moment it is pressed and is checked again right before every order. If it can't be saved, the bot stays stopped, and the page and a notification say that a restart would end it. Found and left open: QA-021 (CLD-027).

### CLD-008: Serve the dashboard with a production web server, on Windows too (QA-022)

- **Source:** the owner's list. **Owner:** Claude. **Final status:** Done, 2026-12-26. Merged in pull request #19 and live on Render since 2026-12-25; run on Windows in pull request #48.
- **Evidence:** the `windows` job in `.github/workflows/tests.yml` runs every test on Windows, starts the dashboard with `run_dashboard.bat` (`scripts/check_windows_launch.ps1`), and checks that waitress answers and a second copy stops. It runs on GitHub's Windows machine, not on the owner's computer.
- **Finding QA-022 (defect in the tests, reproduced):** on Windows the tests used the real home folder, so running them there wrote over the saved Robinhood login in `.tokens\robinhood.pickle`. The bot itself was not affected. Fixed in #48 with `test_app_tests_never_use_the_owners_session_file` in `tests/test_saved_session.py`, which failed before the fix.
- **Outcome:** every pull request is checked on Windows as well as Linux.

### CLD-027: Cancel real orders left open while the bot is halted or stopped (QA-021)

- **Source:** QA-021, found by the crash tests of CLD-026. **Owner:** Claude. **Final status:** Fixed, 2026-12-26, in force once its pull request merges.
- **Finding QA-021 (defect, P0, reproduced on 2026-12-26 with a simulated Robinhood):** the program died right after sending an order while trading was halted, and after the restart nobody cancelled the order. The bot looked at open orders only while it ran, and a halt keeps it from running.
- **Evidence:** `tests/test_kill_switch_and_crashes.py`, section "a real order left open". Simulated Robinhood only; not tried on Render or against a real broker.
- **Outcome:** while the bot isn't running, the background thread books what filled and cancels the rest, repeats a failed cancellation and tells the owner. The activity record now says "Order cancelled" when Robinhood confirms it, not when the bot asks. Left open: the two known gaps on open orders in `docs/architecture/failure-modes.md`.

### CLD-029: Keep missing shares from being hidden by the bot's own sale (QA-023)

- **Source:** the check of CLD-028 against the code, 2026-12-26. **Owner:** Claude. **Final status:** Fixed, 2026-12-26, in force once its pull request merges.
- **Finding QA-023 (defect, reproduced with a simulated Robinhood):** shares of a stock were missing without a sale, so the bot rightly bought nothing. When it then sold that stock, the open sale was taken as the reason for the gap, and the bot could buy another stock.
- **Evidence:** `test_selling_the_rest_does_not_hide_missing_shares` in `tests/test_execution.py` failed in all 4 cases before the fix, and `test_live_bot_buys_nothing_while_shares_are_missing_without_a_sale` in `tests/test_automation.py` runs the whole loop. Simulated Robinhood only.
- **Outcome:** a sale placed while shares are already missing is marked in the saved order and never explains the gap, also after a restart. Left open: CLD-028 (a way for the owner to settle the gap) and a known gap in `docs/architecture/failure-modes.md`, shares that vanish while a sale is already open.

### CLD-030: Pause new buys at the largest fall the owner accepts

- **Source:** the owner's decision card, 2026-12-30 (REQ-007). **Owner:** Claude. **Final status:** Built 2026-12-30, in force once its pull request merges.
- **Evidence:** `tests/test_fall_limit.py`: the exact limit, stop-losses during a pause, restarts, settings saves, a pause that can't be saved, both accounts, and the page. Simulated prices only; not tried on the hosted bot.
- **Outcome:** the "Largest fall you accept" preference, which only filtered backtests, now also pauses new buys on the running bot. A portfolio older than this rule is measured from its saved history.

### CLD-031: Judge strategies by profit to loss, with a 90% bar

- **Source:** the owner's decision card, 2026-12-30 (REQ-007). **Owner:** Claude. **Final status:** Built 2026-12-30, in force once its pull request merges.
- **Evidence:** `tests/test_optimizer.py` and `tests/test_autotest.py`: the ranking, the confidence, the ratio against buy and hold, one decision a quarter, preferences saved earlier. 9 false alarms on 300 random price sets. Not run on the owner's stocks.
- **Outcome:** tests rank by yearly return divided by largest fall, compare every holding style and may switch on paper once a quarter when at least 90% sure. The owner can change each of these in Strategy, Your preferences. Mid-term, long-term and buy and hold can now be recommended, and still end only with the owner's approval.

### CLD-032: Hold a core, follow the trend with the rest

- **Source:** the owner's decision card, 2026-12-30 (REQ-007). **Owner:** Claude. **Final status:** Built 2026-12-30, in force once its pull request merges.
- **Evidence:** `tests/test_core_style.py` and `test_backtest_and_bot_keep_the_same_core`: partial sales, buying back, limits, stop-loss, restarts, refusal on a real account. Results on real prices are in [strategy-approaches](future/2026-12-30-strategy-approaches.md). Not run on the owner's stocks.
- **Outcome:** a new strategy, `core_trend`, for paper only. The automatic test compares it at the Aggressive risk level, with a 50% core.

### CLD-033: Suggest one stock or fund at a time on Home

- **Source:** the owner's decision card, 2026-12-30 (REQ-007). **Owner:** Claude. **Final status:** Built 2026-12-30, in force once its pull request merges.
- **Evidence:** `tests/test_stock_ideas.py`: which one is picked, the 90 days, restarts, failures, and that only the owner's Add changes the list. Home checked in a browser at 1200 and 390 px with made-up prices. Not tried with real Robinhood prices.
- **Outcome:** a card with Add and Ignore, the past result beside the average, and how closely it moves with the owner's stocks. Off with `suggest_stocks`.

### SHR-009: When the paper run matches the backtests

- **Source:** the check of the five conditions, pull request #63. **Owner:** Engineer and Claude. **Final status:** Decided, 2026-12-31 (decision card).
- **Outcome:** at least 20 trading days and one buy with its sale, and every trade also appears in a backtest of the same days. Kept in `docs/architecture/automated-trading.md` under "Before real orders". The run is ENG-005, the comparison CLD-034.

### CLD-035: Adapt the tests that expected real orders to be switched off

- **Source:** pull request #63. **Owner:** Claude. **Final status:** Done 2026-12-31, in force once its pull request merges.
- **Evidence:** the owner's change of `ROBINHOOD_ALLOWS_THIS_PROGRAM` made three tests fail on `Stock_market`. They now switch the connection off themselves and check the same refusals.
- **Outcome:** a new case checks that with real orders allowed in the code, the app still starts on paper and refuses the real account until the owner connects it.

### CLD-036: Test sizing positions by how much a stock moves

- **Source:** the owner's request of 2027-01-01 to go on with the ideas three at a time; idea "Size positions by how much a stock moves". **Owner:** Claude. **Final status:** Tested 2027-01-01, pass mark not met, not built.
- **Evidence:** [2027-01-01-size-by-movement.md](future/2027-01-01-size-by-movement.md). Past prices only, without the owner's own list of stocks.
- **Outcome:** a better ratio for RSI in 2 of 5 price sets and in 8 of 20 pairs, 1.66 points a year less return, and worse than a flat cut in most pairs. No code or setting changed.

### CLD-037: Test a trailing stop-loss

- **Source:** the owner's request of 2027-01-01 to go on with the ideas three at a time; idea "Trailing stop-loss". **Owner:** Claude. **Final status:** Tested 2027-01-01, pass mark not met, not built.
- **Evidence:** [2027-01-01-trailing-stop.md](future/2027-01-01-trailing-stop.md). Past prices only, without the owner's own list of stocks.
- **Outcome:** a better ratio for RSI in 4 of 5 price sets but in only 8 of 20 pairs, and 1.02 points a year less return. No code or setting changed.

### CLD-038: Test the market-mood rules on past prices

- **Source:** the owner's request of 2027-01-01 to go on with the ideas three at a time; idea "Pick the market preset automatically". **Owner:** Claude. **Final status:** Tested 2027-01-01, pass mark not met, not built.
- **Evidence:** [2027-01-01-market-mood.md](future/2027-01-01-market-mood.md). Past prices only, without the owner's own list of stocks.
- **Outcome:** three of four checks failed in every period; only "volatile" was followed by what it says. No code or setting changed.

### CLD-039: Test buying and selling in steps

- **Source:** the owner's approval of 2027-01-02 to work through the future notes. **Owner:** Claude. **Final status:** Tested 2027-01-02, pass mark not met, not built.
- **Evidence:** [2027-01-02-trade-in-steps.md](future/2027-01-02-trade-in-steps.md).
- **Outcome:** a better ratio for RSI in 2 of 5 price sets and in 9 of 20 pairs. A slower version looked better, then failed its own check on 15 other stocks. No code or setting changed.

### CLD-040: Test fractional shares

- **Source:** the owner's approval of 2027-01-02 to work through the future notes. **Owner:** Claude. **Final status:** Tested 2027-01-02, pass mark met, not built.
- **Evidence:** [2027-01-02-fractional-shares.md](future/2027-01-02-fractional-shares.md).
- **Outcome:** 0.53 points a year more at $10,000, from investing more of the money, and far more for small accounts. Building it is the owner's decision, SHR-010. No code or setting changed.

### CLD-041: Plan a side-by-side strategy comparison

- **Source:** the owner's approval of 2027-01-02 to work through the future notes. **Owner:** Claude. **Final status:** Plan written 2027-01-02, not built.
- **Evidence:** [2027-01-02-side-by-side-plan.md](future/2027-01-02-side-by-side-plan.md).
- **Outcome:** the plan replays only the days after a fixed start, so the bot's loop and the paper run stay untouched. Building it is the owner's decision, SHR-011.

### SHR-010: Build fractional shares

- **Source:** decision card, 2027-01-02, "Build it, switched off". **Owner:** the owner decided, Claude built. **Final status:** Built 2027-01-02, off by default and for paper only.
- **Evidence:** `tests/test_fractional_shares.py`: sizes, limits, $1 minimum, the real account refused in four places, the real bot loop against the backtest, and the paper count not restarted by the update.
- **Outcome:** the setting `fractional_shares`, a checkbox in Settings. Found on the way and fixed: the switch to the real account accepted the paper-only style `core_trend`, and only the start of the bot refused it. Now the switch refuses it too. Turning the setting on is ENG-009.

### SHR-011: Build strategies side by side

- **Source:** decision card, 2027-01-02, "Approve and build" (way A). **Owner:** the owner decided, Claude built. **Final status:** Built 2027-01-02; nothing runs until the owner starts one.
- **Evidence:** `tests/test_comparison.py`: equals `run_backtest`, fixed settings, missing closes, restarts, failures, and the bot's book, journal and settings unchanged. Page checked with simulated prices at phone and desktop width, dark and light. Not yet run on Robinhood's prices.
- **Outcome:** a section on the Performance page and the table `comparisons`. Different from the plan: after an update that changes the calculation, the owner starts the new comparison instead of the bot. Starting one is ENG-010.

### CLD-042: Measure live page updates

- **Source:** the owner's approval of 2027-01-02 to work through the future notes. **Owner:** Claude. **Final status:** Measured 2027-01-02, not worth building.
- **Evidence:** [2027-01-02-live-updates.md](future/2027-01-02-live-updates.md).
- **Outcome:** an open page costs about 0.5 MB and a quarter of a second of work an hour. Eight open connections would keep the kill switch from answering. No code changed.

### CLD-043: Plan a second login step

- **Source:** the owner's approval of 2027-01-02 to work through the future notes. **Owner:** Claude. **Final status:** Plan written 2027-01-02, not built.
- **Evidence:** [2027-01-02-second-login-step.md](future/2027-01-02-second-login-step.md).
- **Outcome:** a code from an authenticator app, with recovery codes and no new dependency. Building it is the owner's decision, SHR-012.

### CLD-044: Study options income

- **Source:** the owner's approval of 2027-01-02 to work through the future notes. **Owner:** Claude. **Final status:** Studied 2027-01-02, not built.
- **Evidence:** [2027-01-02-options-income.md](future/2027-01-02-options-income.md).
- **Outcome:** one contract does not fit a $10,000 account, and the published indexes show no clear edge. Claude's own test had too few years and only estimated option prices, so it decides nothing. No code or setting changed.

## 2. Work finished before this list (moved from `Action.md`, 2026-12-24)

"Owner" items were ticked by the owner and not re-checked. `Action.md` itself is in git history at commit `f415a59`.

| Old item | What it was | Outcome |
| --- | --- | --- |
| A1 | Merge the first merge pull request | Done, PR #4, 2026-11-29 |
| A2 | Delete the SwingTrader repository | Owner: done |
| A3 | Move hosting from Railway to Render | Owner: done. On the Starter plan when checked on 2026-12-24 (SHR-001) |
| A4 | Approve the roadmap | Approved 2026-11-29 |
| A5 | Personal tool or product? | Answered; recorded in [notes.md](notes.md). Follow-up: SHR-007 |
| A6 | Strategy timeframe | Answered; both styles built, PR #13, 2026-12-01 |
| A7 | Stop tracking `bot_settings.json` | Resolved differently: secrets moved to `.bot_secrets.json`, 2026-11-29 |
| A8, A9 | Rotate the Robinhood token, reset the dashboard password | Owner: done |
| A10 | Backtest on real history | Owner: ticked, but no results were recorded. Follow-up: ENG-002 |
| A11, A12 | Reinstall requirements, check Render settings | Owner: done |
| A13 | Let the paper portfolio run for a week | Owner: ticked, but no results were recorded. Follow-up: ENG-005 |
| A14 | Review and merge PR #14 | Merged. The page check continues as ENG-003 |

Still open and renumbered: A15 is SHR-006, A16 is ENG-001, A17 is ENG-002, A18 is ENG-004.
