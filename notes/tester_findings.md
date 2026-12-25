# Tester findings

The single place where findings are described and classified. The work to fix one is a task in [actions.md](actions.md) that cites the finding ID; resolved findings move to [archive.notes.md](archive.notes.md).

- **Source:** Claude's code review of commit `f415a59` and the failure testing in pull request #16, 2026-12-24. "Reproduced" means a small script showed the behaviour that day; "read in the code" means it was not run.
- **Classification:** Defect (behaves wrongly), Improvement (works, worth making better), Enhancement (optional and new).

## 1. Unresolved defects

### QA-018: A crash just after a trade can lose its day-trade count

- **Defect.** Read in the code, not reproduced: day trades and symbols sold by a stop-loss are saved just after the trade, not with it. A crash in that moment leaves the trade in the journal, but the bot could miscount day trades or buy the stock again the same day. **Task:** CLD-022.

## 2. Improvements to check

### QA-010: The intraday settings may almost never trade

- **Improvement, P1.** Not measured. The saved settings need a price 3% away from its own 6-minute average, which is rare for funds like QQQ and SPY. Backtest on real prices to confirm. **Task:** REQ-002, ENG-002.
