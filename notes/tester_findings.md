# Tester findings

The single place where findings are described and classified. The work to fix one is a task in [actions.md](actions.md) that cites the finding ID; resolved findings move to [archive.notes.md](archive.notes.md).

- **Source:** Claude's code review of commit `f415a59` and the failure testing in pull request #16, 2026-12-24. "Reproduced" means a small script showed the behaviour that day; "read in the code" means it was not run.
- **Classification:** Defect (behaves wrongly), Improvement (works, worth making better), Enhancement (optional and new).

## 1. Unresolved defects

### QA-021: A real order left open by a crash is not cancelled while trading is halted

- **Defect, P0** (real orders only, which are switched off). Reproduced on 2026-12-26 with a simulated Robinhood: the program died right after sending an order, trading was halted, and after the restart the order was still open. The bot looks at open orders only while it runs, and a halt keeps it from running. The same is expected when Robinhood can't be reached at the moment of the halt; that was read in the code. The order can fill until the end of the day. **Task:** CLD-027.

## 2. Improvements to check

### QA-010: The intraday settings may almost never trade

- **Improvement, P1.** Not measured. The saved settings need a price 3% away from its own 6-minute average, which is rare for funds like QQQ and SPY. Backtest on real prices to confirm. **Task:** REQ-002, ENG-002.
