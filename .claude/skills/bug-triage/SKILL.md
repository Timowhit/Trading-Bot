---
name: bug-triage
description: Use when processing a bug report, screenshot, run log, odd trade or usability note about the trading bot - to keep the evidence, reproduce it, classify it and record it without treating suggestions as approved work.
argument-hint: '[the report, or where it is]'
---

# Bug triage

Input: $ARGUMENTS. Findings live in `notes/tester_findings.md` (`QA-` IDs) and work in `notes/actions.md`. A suggestion is not approved work.

## For each finding

1. **Keep the original.** Quote it with the date, version or commit, local or Render, browser and mode. Remove account numbers, balances, tokens and email addresses first: the repository is public.
2. **Look for duplicates** in the findings, tasks and archive. Link rather than repeat.
3. **Reproduce** on the current code, in a test if you can. For an odd trade, collect the journal row and its reason, the settings, the prices around it and the market state, then replay them through `decide()`. Record: reproduced, not reproduced (and what was tried), or could not test (and why).
4. **Expected and actual**, both precise.
5. **Classify:** Defect, Improvement, Enhancement, or not yet clear. A losing trade that followed the rules is not a defect; it is evidence about the strategy.
6. **Priority.** P0: a wrong or unwanted order, a halt that does not hold, exposed credentials, lost trading history. P1: a main flow is blocked or a figure is wrong. P2: friction or polish.
7. **Affected systems** from `docs/architecture/feature-impact-matrix.md`, with likely files.
8. **Recommend:** fix (name the test that should fail first), investigate, or ask the owner.
9. **Record** the finding, and a task for a confirmed defect. Leave open questions open; not reproducing it once does not close it.

## Output

```
QA-NNN: title
Source: who, when, where        Reproduced: yes / no / not tested (commit)
Expected / Actual
Class / Priority / Affected systems
Recommendation and task
Open questions, and who answers them
```
