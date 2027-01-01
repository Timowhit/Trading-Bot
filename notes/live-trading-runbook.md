# Runbook: switching to your real account

For the owner. It takes you from paper trading to a first, very small real order, and tells you how to stop. The conditions are yours, from 2026-12-25; their wording is in [automated-trading.md](../docs/architecture/automated-trading.md#before-real-orders). Whether a task is done is recorded only in [actions.md](actions.md).

**Where it stands (checked 2026-12-31, commit `7c26b7a`): not ready.** The code for the safety checks is built and passes its tests, against a simulated Robinhood only. The paper run has not started: the hosted bot stopped on 2026-12-25 and has not run on a single trading day since. Start with step 1.

No strategy tested here has reliably beaten buying and holding ([evidence](future/2026-12-30-strategy-approaches.md)). A small first order tests the machinery, not whether the strategy makes money.

## The five conditions, checked against the code

| # | Condition | In the code | Still to prove | Tasks |
|---|---|---|---|---|
| 1 | Robinhood's written OK and the hosted address allowed | The bot signs in with `https://<your dashboard>/robinhood-agent/callback` and names that address if Robinhood refuses it (`tradingbot/web/agent.py`) | You reported the address is allowed; nobody has seen Robinhood's confirmation. Connecting (step 7) proves it | ENG-008 |
| 2 | A paper run on the hosted bot that matches the backtests | Both use the same strategy and order rules (`make_strategy()`, `decide()`) | Everything: no trading day so far. **Performance > Paper trades against a backtest** compares the two once the bot runs | ENG-005, CLD-034 |
| 3 | A kill-switch test, with QA-018 fixed | Both done. QA-018 is fixed: the day-trade count is saved with the trade (`tests/test_automation.py`). The switch is tested in `tests/test_kill_switch_and_crashes.py` | The test on the hosted bot while it trades. The press on 2026-12-30 doesn't count: the bot was already stopped | CLD-024 |
| 4 | A very small first real order, watched by you | Whole shares only; a spending limit; at most 20 buys a day; unfilled orders cancelled after about a minute | Everything: no real order has ever been sent | ENG-006, CLD-019 |
| 5 | Holdings compared with Robinhood after a restart or lost connection, before any new position | Done before every buy, not only after a restart (`LiveExecutor._check_holdings`). If they differ or can't be read, nothing is bought (`tests/test_execution.py`) | Whether Robinhood's real answers look like the simulated ones | CLD-019 |

## Who does what

Steps marked **You** are yours alone: Claude never signs in to Robinhood, moves money, changes the switch in the code or turns on the real account.

## Before the switch

### 1. Start the paper run (You)

1. Open **Home**. If it says "Trading halted", press **Resume**. The kill switch was pressed on 2026-12-30, and only Resume clears that.
2. Press **Start**. Resume alone does not start the bot.
3. Check that Home says the bot is running and the badge says **Paper**. It then starts by itself after every restart.

### 2. Turn on alerts (You)

Set up a notification channel and press **Settings > Alerts > Send test notification** (ENG-001). Without it you only hear about a refused order or a halt by opening the page. Not one of your five conditions, but don't go further without it.

### 3. Let the paper run prove itself (You and Claude)

1. It counts after at least 20 trading days and one buy with its sale, if every trade also appears in a backtest of the same days (your decision, 2026-12-31).
2. Leave the bot running, and don't change stocks, strategy or limits. If you do, or the automatic test switches the strategy, the count starts over: each set of settings is compared separately.
3. Open **Performance > Paper trades against a backtest**. It counts the days and trades, lists every difference, and says when the run matches (CLD-034). Only days the bot ran with the version that has this section count. Don't run `python -m tradingbot.backtest --symbols ...` in Render's shell for this: it starts its own Robinhood login beside the running bot.

### 4. Test the kill switch on the hosted bot (You, Claude reads the log)

Do this on a trading day, with the bot running on paper.

1. Press **Kill switch** on Home and confirm.
2. Home must say "Trading halted" and **Start** must be greyed out.
3. In Render, restart the service. Home must still say "Trading halted".
4. Leave it past the next decision. A style that decides once a day does so 15 minutes before the close, normally 3:45 PM Eastern.
5. Check **Activity** and the trade journal: no start and no trade since the halt.
6. Press **Resume**, then **Start**, and tell Claude the time you pressed the switch.

### 5. Settle what is left (You)

- **Robinhood's confirmation (ENG-008):** find the message that says your dashboard's exact callback address is allowed.
- **Trade approvals:** in the Robinhood app, keep them off for the bot's account. While they are on the bot sends nothing.
- **Missing shares (CLD-028):** you chose to look at this again before real orders. Today, if shares disappear without a sale (a transfer, a reverse split), the bot buys nothing until the account matches its records.
- **Day-trade rule (SHR-005):** leave the guard on.

## Making the switch

### 6. Allow real orders in the code (You): done 2026-12-31

You set `ROBINHOOD_ALLOWS_THIS_PROGRAM` in `tradingbot/rh_agent.py` to `True` on 2026-12-31, and the hosted bot runs with it. This alone trades nothing: the bot stays on paper. It did remove one of the locks on the real account, so the switch in step 9 is now the one that matters.

Render deploys every change on `Stock_market` within seconds, without waiting for the checks. Make changes in a pull request and merge when the checks are green.

### 7. Connect the bot's account (You)

You can do this now, during the paper run: connecting doesn't trade.

1. In **Settings > Real orders**, press **Connect Robinhood**, sign in and approve within 15 minutes.
2. If it says Robinhood did not accept the connection, the address is not allowed yet: send Robinhood the address in that message. Condition 1 is proven only when this works.
3. The card must show the last four digits of the separate account, its cash and its total. Compare all three with the Robinhood app. **If anything differs, press Disconnect and tell Claude.**
4. Move only the spending limit you choose in step 8 into that account. The bot works with the smaller of that limit and the cash in the account, so less money there can mean no order at all.

### 8. Choose the smallest first order (You)

The bot has no "buy one share now" button. It buys whole shares, when the strategy says so, for at most the smaller of:

- **Maximum Cash Per Stock** (0.25 = 25%) times the money it may use;
- **Most Invested in Total** and **Most in Stocks That Move Together** (80% each) of that money.

So for one share, with 25% per stock:

1. Under **Settings > Stocks and ETFs to watch**, keep one low-priced stock or fund that was in the paper run. Every stock on the list can place an order of its own.
2. Make the spending limit in step 9 a little over **4 times** its price, and well under 8 times. At $50 a share: $220. If the limit is too low, the bot buys nothing and Home says the budget buys fewer than the minimum shares.
3. Keep a **Daily Loss Limit** above 0. Without one the switch is refused.
4. The strategy "Always hold a core, follow the trend with the rest" is for paper only and is refused too.

### 9. Switch to the real account (You)

**Only when conditions 1, 2 and 3 are met.**

1. With the bot stopped, go to **Settings > Trading account**. Enter the spending limit, type `REAL MONEY` and press **Switch to real account**.
2. The badge on every page must say **Real account**.
3. Press **Start** at a time you can watch. **From then on the bot trades by itself, and starts again by itself after a restart or deploy**, until you press Stop or the kill switch. Merge nothing in the meantime.

### 10. Watch the first order (You)

You can't choose the day: the strategy may not buy for weeks. With a once-a-day style, be there from 3:40 PM Eastern until the close, with Home and the Robinhood app open. **Press Stop on days you can't watch**, until the first order is done.

When it buys, compare the bot with the Robinhood app:

- one order, a limit order, good for the day, in the bot's separate account;
- the same stock, number of shares and price in both;
- an unfilled order disappears about a minute later;
- the trade journal has the trade once.

Then press **Stop** and send Claude the time and what you saw, without account numbers. **If anything differs, press the kill switch.** Don't place the order again by hand.

### 11. Prove the holdings check on the real account (You, Claude reads the log)

1. With one share held, press **Start**, then restart the service in Render.
2. Home must show the same share, and the Robinhood app too.
3. No "Order problem" alert may say that the records and the brokerage differ, or that holdings could not be compared. The comparison runs only when the bot wants to buy, so silence proves nothing until the next buy goes through.
4. Until a second buy has gone through after a restart, count condition 5 as built but not proven on the real account.

Raise the spending limit only after steps 10 and 11, one step at a time. Stop the bot first; changing the amount means going through step 9 again, from paper.

## Stopping

| You want to | Do this | What happens |
|---|---|---|
| Stop everything now | **Kill switch** on Home | No further orders; open ones are cancelled. It lasts through restarts until you press Resume |
| Stop for today | **Stop** on Home | The same, without the halt |
| Be sure nothing is open | Look at the orders in the Robinhood app and cancel them there | Needed when the bot can't reach Robinhood, or says orders may still be open |
| Go back to paper | **Stop**, then **Settings > Trading account > Switch to paper trading** | The bot no longer watches its real shares. Sell them first if you don't want to keep them |
| Cut the connection | Check that no order is open, then **Settings > Real orders > Disconnect** | The bot can't place or cancel anything |

**A stopped or halted bot does not check the stop-loss.** Shares it holds stay as they are until you sell them in the Robinhood app.

Set `ROBINHOOD_ALLOWS_THIS_PROGRAM` back to `False` only when no real order is open: the bot can't cancel orders after that.

## Not clear yet

- **Whether the address is really allowed.** Connecting (step 7) shows it.
- **How Robinhood really answers.** It publishes no reference, so the simulated Robinhood follows what other programs recorded.
- **Why the bot stopped on 2026-12-25 at 8:46 PM Eastern.** The log shows a clean stop and no error, which fits the Stop button. **Activity** shows what happened then.
