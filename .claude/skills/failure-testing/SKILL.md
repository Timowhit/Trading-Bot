---
name: failure-testing
description: Use when testing how the bot fails - outages, bad data, crashes, restarts, races, corrupt files, halts - or after changing the loop, broker, risk rules, settings, storage or an integration.
argument-hint: '[system, change or failure to test]'
---

# Failure testing

Target: $ARGUMENTS. Break it on purpose, in a test, and prove the outcome is safe. Never against a real account, a running bot, or the owner's files.

## 1. List how it can fail

Start from `docs/architecture/failure-modes.md`. For each step of the flow ask what happens if it:

| Fault | In this app |
|---|---|
| Fails | Robinhood raises, login expires, disk full, database locked |
| Answers badly | Missing symbol, blank, zero, NaN, stale price, wrong shape |
| Is slow or repeats | Timeout, double click, two threads, the same order twice |
| Stops half way | Crash between two writes, restart during the day, deploy while trading |
| Meets a boundary | Limit reached exactly, last cent of cash, clock change, early close, holiday |
| Meets a stop | Kill switch before, during and after each step |

## 2. State the safe outcome first

Write what must be true afterwards: no order on bad data, halt still in force, cash and positions reconcile, the owner is told, the next good pass works. "No exception" is not an outcome.

## 3. Inject the fault

- Pass fakes through constructors: a scripted broker, a fixed clock, a recording notifier, a temporary folder. `tests/test_failure_modes.py` has all of these.
- Test a race by making the overlap happen at a chosen point, not by sleeping and hoping.
- Test a restart by building new objects over the same files.
- Check the test can fail: run it against the unfixed code, or break the guard and watch it go red.

## 4. Fix or record

- Unsafe outcome: fix the cause in the smallest way and keep the test.
- Too large for this change: add it to "Known gaps" in `docs/architecture/failure-modes.md` and record a finding. Never weaken the test or describe the gap as handled.

## 5. Report

```
| Fault | Safe outcome expected | Result | Test |
Fixed: …      Known gaps left: …      NOT RUN: … and why
```

Add a row to `docs/architecture/failure-modes.md` for each new failure covered.
