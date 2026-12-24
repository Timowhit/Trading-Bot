---
name: feature-development
description: Use when building a new trading bot feature or a substantial improvement end to end, including logic, settings, routes, pages, tests and records. For strategies and risk rules use strategy-change instead.
argument-hint: '[task ID or short description]'
---

# Feature development

Task: $ARGUMENTS. Follow `CLAUDE.md`; this is the order of work, not a second copy of the rules.

## 1. Orient and scope

- `git status --short` and relevant diffs; keep changes that are already there.
- Find the task in `notes/actions.md` or `notes/notes.md`. An idea in `notes/future/` is not approved work.
- Trace the closest existing feature: setting, service or loop, route, page script, test.
- Use `docs/architecture/feature-impact-matrix.md`, then read only the documents for the affected systems.
- Write down acceptance criteria, what is out of scope and how it can fail. Ask the owner only about real money, risk limits, new costs, or a change in what the product does.

## 2. Implement the smallest complete change

- Decisions stay pure, broker calls in the broker, SQL in storage, Flask in `tradingbot/web/`.
- A new setting comes with a default, a range check, a control on the Settings page and a README row, and old settings files still work.
- Database changes only add. Off by default if it can change trades.
- Reuse existing helpers and components. No unrelated refactoring, and no new dependency without a reason.

## 3. Verify by impact

- Tests for each acceptance criterion, plus the failure rows it touches (`docs/architecture/failure-modes.md`).
- For pages: both themes, phone and desktop width, keyboard only, empty, error and halted states, no console errors.
- Targeted tests while working, then `scripts/check.sh`. Never use a real account, the owner's settings or the owner's database.
- Review the final diff.

## 4. Update records and report

Update the architecture document if behavior changed, and the task record as `CLAUDE.md` describes.

```
Result: what the owner can now do.
Implementation: key files; settings, database and route impact.
Verification: exact commands and PASS / FAIL / BLOCKED / NOT RUN.
Records: tasks, findings and documents updated.
Remaining: risks, blockers and owner-only actions.
```
