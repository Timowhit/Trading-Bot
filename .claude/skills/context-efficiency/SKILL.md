---
name: context-efficiency
description: Use during multi-step coding tasks to avoid duplicate reads, oversized command output, unnecessary tool calls and verbose handoffs. Complements delegate-reading for read-heavy work.
---

# Context efficiency

Optimize total work and context growth, not token count at the expense of correctness.

## Per-task rules

1. **Reuse current evidence.** Before rereading a file or repeating a search, check whether its current contents/results are already in this session. Re-read only if it changed, is stale, or a missing section matters.
2. **Constrain output at the source.** Scope `rg`, `find`, `git log`, `pip list`, test commands and logs. Prefer paths, counts, line numbers and relevant excerpts over full dumps.
3. **Search before opening.** Use `rg -n` or a targeted search to locate symbols, callers and relevant tests; open only the needed ranges. Use delegate-reading when the investigation is genuinely broad.
4. **Use the right edit.** Use Edit for localized changes. Use Write only for new files or intentional full rewrites. Do not regenerate large files for a small change.
5. **Batch independent calls.** Run independent reads/status checks in parallel. Do not parallelize dependent steps or conflicting writes.
6. **Avoid duplicate narration.** Tool output is already in context. State conclusions and references, not copied output or a play-by-play.
7. **Keep verification proportional.** Run focused tests while iterating and the repository-required quality gate at completion. Do not rerun unchanged checks without a reason; never omit required or risk-based tests to save tokens.
8. **Keep diffs focused.** Do not mix unrelated cleanup, broad formatting or speculative refactors into a task.

## Command patterns

- `git status --short`; `git diff --stat`; then inspect only relevant diff hunks.
- `git log -n 10 --oneline`, not an unbounded history dump.
- `rg -n "symbol" tradingbot tests`, then inspect matching ranges.
- `python -m pytest -q tests/test_specific.py` during iteration; full `scripts/check.sh` at the required completion gate.
- For verbose output, redirect to a temporary log and extract the exit code, summary and failures. Do not claim redirection removes output unless the command actually returns only the summary.

## Delegation boundary

Use delegate-reading only when reading many files is necessary and a concise digest is more useful than raw source. A subagent has its own token cost: do not spawn one for one or two small files, a known edit target, or work already understood. Avoid overlapping agents and overlapping edits.

## Session boundary

For an unrelated task, start a fresh session with `/clear`. For a long, still-coherent task, use `/compact` only when context is becoming crowded or continuity is at risk; explicitly preserve objective, constraints, decisions, changed files, verification and next steps. Do not compact on a fixed percentage or elapsed-time rule.

## Safety

Never trade away trading safety, failure tests, authentication, security review, data integrity, required regression coverage or truthful reporting for token savings. Prefer useful cached context to expensive rediscovery when it improves correctness or total cost.
