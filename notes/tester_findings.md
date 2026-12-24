# Tester findings

The single place where findings are described and classified. The work to fix one is a task in [actions.md](actions.md) that cites the finding ID; resolved findings move to [archive.notes.md](archive.notes.md).

- **Source:** Claude's code review of commit `f415a59`, 2026-12-24. "Reproduced" means a small script showed the behaviour that day; "read in the code" means it was not run.
- **Classification:** Defect (behaves wrongly), Improvement (works, worth making better), Enhancement (optional and new).

## 1. Unresolved defects

### QA-001: One failed check skips the whole day in swing mode

- **Defect, P0.** Reproduced. **Task:** CLD-002.
- **Steps:** swing mode, decision time, and one failed account request.
- **Expected:** try again before the close. **Actual:** the day is marked as decided before the attempt, so nothing is retried, and stop-losses are not checked until the next trading day.

### QA-002: A settings save can undo the kill switch

- **Defect, P0.** Reproduced by interleaving two saves by hand. **Task:** REQ-001.
- **Steps:** the bot loads settings, the kill switch saves a halt, the bot saves its older copy.
- **Expected:** the halt stays. **Actual:** the halt is gone from the file, so the bot could start again after a restart.

### QA-003: A damaged settings file stops settings from loading

- **Defect, P1.** Reproduced with a half-written file (`JSONDecodeError`). Saves write straight over the file, so a crash mid-save can cause it. **Task:** REQ-001.

### QA-004: A restart resets the daily loss limit

- **Defect, P0.** Reproduced for the loss limit: 9% down trips a 5% limit, but a new guard at the same equity does not trip. The block on buying again after a stop-loss is also kept only in memory (read in the code). **Task:** REQ-003.

### QA-005: Shares of a removed symbol are never sold

- **Defect, P0.** Reproduced: a held symbol missing from the watchlist is not checked, so its stop-loss never runs. Applying a preset replaces the watchlist, so this is easy to cause. **Task:** REQ-003.

### QA-006: A missing quote hides a loss

- **Defect, P0.** Reproduced: 90 shares bought at $100 and now worth $50 count as $100 each when the quote is missing, so equity reads $10,000 instead of $5,500 and the daily loss limit sees nothing. **Task:** CLD-003.

### QA-007: Paper and real equity records overwrite each other

- **Defect, P0 once real trading exists.** Reproduced: a real record in the same second replaces the paper one, because time alone is the key. **Task:** CLD-004.

### QA-008: The backtest does not follow the bot's rules

- **Defect, P1.** Read in the code. After a daily loss limit the backtest resumes the next day, while the bot stays halted until someone presses Resume. The backtest also ignores the day-trade guard, and it starts with stop-loss and the daily loss limit off while the bot uses 5% for both. **Task:** CLD-005.

### QA-009: Trades give the wrong reason

- **Defect, P1.** Reproduced: an RSI buy is recorded as "Price below SMA band". **Task:** CLD-006.

### QA-011: An expired Robinhood login goes unnoticed and stops all trading

- **Defect, P0.** Seen on the hosted bot, 2026-12-24. **Task:** REQ-003 (the bot), ENG-007 (reconnecting now).
- **Evidence:** Render's logs show `401 Unauthorized` from Robinhood, then `Error in iteration: 'NoneType' object is not subscriptable`, repeated from 2026-12-17 (the oldest line kept) to 2026-12-24.
- **Cause (read in the code):** the login is checked only when the bot starts, and `RobinhoodSession.logged_in` stays true once set, so an expired login is never noticed. For the same reason **Connect Robinhood** answers "Already logged in" until the app restarts (`_start_robinhood_login` in `tradingbot/web/connect.py`).
- **Expected:** the bot sees the refused login, says so on the dashboard and in a notification, pauses, and carries on after reconnecting.

### QA-012: A halt did not always stop trading at once

- **Defect, P0.** Reported by the failure testing in pull request #16, which fixes it: a halt during a check did not stop the remaining symbols, and a halt landing while the bot started could be cleared. **Task:** REQ-001.

### QA-013: Impossible settings and prices were accepted

- **Defect, P1.** Reported by the failure testing in pull request #16, which fixes it: a check interval of 0, a stock list given as text, and prices that are not real numbers. **Task:** REQ-001.

### QA-014: A crash can lose the record of a trade

- **Defect, P1.** Read in the code: a trade changes the paper portfolio first and is written to the journal after, so a crash in between leaves shares with no trade record. **Task:** CLD-017.

### QA-015: A damaged secrets file removes the dashboard password

- **Defect, P1.** Reproduced that a half-written `.bot_secrets.json` reads as empty. In local mode the dashboard then stops asking for its password (read in the code); the hosted dashboard locks itself instead. **Task:** CLD-018.

## 2. Improvements to check

### QA-010: The intraday settings may almost never trade

- **Improvement, P1.** Not measured. The saved settings need a price 3% away from its own 6-minute average, which is rare for funds like QQQ and SPY. Backtest on real prices to confirm. **Task:** REQ-002, ENG-002.
