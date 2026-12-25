# Tester findings

The single place where findings are described and classified. The work to fix one is a task in [actions.md](actions.md) that cites the finding ID; resolved findings move to [archive.notes.md](archive.notes.md).

- **Source:** Claude's code review of commit `f415a59` and the failure testing in pull request #16, 2026-12-24. "Reproduced" means a small script showed the behaviour that day; "read in the code" means it was not run.
- **Classification:** Defect (behaves wrongly), Improvement (works, worth making better), Enhancement (optional and new).

## 1. Unresolved defects

### QA-008: The backtest does not follow the bot's rules

- **Defect, P1.** Read in the code. After a daily loss limit the backtest resumes the next day, while the bot stays halted until someone presses Resume. The backtest also ignores the day-trade guard, and it starts with stop-loss and the daily loss limit off while the bot uses 5% for both. **Task:** CLD-005.

### QA-009: Trades give the wrong reason

- **Defect, P1.** Reproduced: an RSI buy is recorded as "Price below SMA band". **Task:** CLD-006.

### QA-014: A crash can lose the record of a trade

- **Defect, P1.** Read in the code: a trade changes the paper portfolio first and is written to the journal after, so a crash in between leaves shares with no trade record. **Task:** CLD-017.

### QA-015: A damaged secrets file removes the dashboard password

- **Defect, P1.** Reproduced that a half-written `.bot_secrets.json` reads as empty. In local mode the dashboard then stops asking for its password (read in the code); the hosted dashboard locks itself instead. **Task:** CLD-018.

### QA-016: An old `ROBINHOOD_TOKEN` hides the login saved by Connect Robinhood

- **Defect, P0.** Reproduced by a test. **Task:** CLD-020, ENG-007.
- **Expected:** after a deploy or restart the bot uses the login saved by **Connect Robinhood**. **Actual:** it tried only the `ROBINHOOD_TOKEN` setting when that was present, so an expired token meant connecting again after every deploy. Render's log shows the hosted bot starting from that setting on 2026-12-24.

## 2. Improvements to check

### QA-010: The intraday settings may almost never trade

- **Improvement, P1.** Not measured. The saved settings need a price 3% away from its own 6-minute average, which is rare for funds like QQQ and SPY. Backtest on real prices to confirm. **Task:** REQ-002, ENG-002.
