---
name: qa-regression
description: Use when asked to test or verify trading bot functionality - a new feature, a fixed bug, a release or a reported area - with acceptance, negative, boundary, failure, security and UI checks reported as PASS, FAIL, BLOCKED or NOT RUN.
argument-hint: '[feature, task ID, PR or area]'
---

# QA regression

Target: $ARGUMENTS. Never use a real account, the owner's settings or database, or real notification channels.

## 1. Set up

- Note the commit under test (`git rev-parse --short HEAD`) and `git status`.
- Find the acceptance criteria in the task, finding or pull request. If there are none, write the ones you will test and mark them as your assumption.
- Pick neighbouring systems from `docs/architecture/feature-impact-matrix.md`.

## 2. Build the test plan

| Kind | Examples in this app |
|---|---|
| Happy path | The flow in intraday and swing mode |
| Negative | Text where a number belongs, unknown ticker format, unknown strategy or preset |
| Boundary | Price exactly on a threshold, exactly enough cash, limits at their minimum and maximum, first and last minute of the session, early close, clock change |
| Safety | Paper stays the default; halted, then every way to start; a restart while halted |
| Failure | The rows of `docs/architecture/failure-modes.md` that the change touches |
| Access | Signed out, wrong password, cloud without a password, a cross-site request |
| Upgrade | An older settings file and database with rows in it |
| Money | Cash, positions, journal, performance page and CSV agree |
| UI | About 390 px and desktop, both themes, keyboard only, empty, error and halted states, no console errors |

## 3. Execute

- Automated first: the targeted test files, then `scripts/check.sh`. A confirmed defect gets a test that fails before the fix.
- For pages, run the app on a temporary `SETTINGS_FILE` and drive it in a browser. Record the browser and width.
- While fixing, re-run only what failed. Run everything once at the end.

## 4. Report

```
Target: … at commit …   Environment: Python …, browser …
| # | Case | Result | Evidence |
| 1 | Halt survives a settings save | PASS | tests/test_failure_modes.py "…" |
| 2 | … | FAIL | steps, expected, actual |
| 3 | … | NOT RUN | why |
Defects: steps, expected and actual, severity, suggested regression test.
Totals: n PASS, n FAIL, n BLOCKED, n NOT RUN.
```

Never report a subset as "all tests passed". Anything that needs a real Robinhood login is NOT RUN until the owner does it. Record defects in `notes/tester_findings.md`.
