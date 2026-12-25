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
