---
name: session-token-hygiene
description: Use when the user asks about token/context usage, long sessions, compaction, context limits, session resets or carrying work between sessions.
compatibility: Claude Code session commands such as /context, /compact and /clear; adapt the concepts for other IDE agents.
---

# Session and context hygiene

Reduce repeated history and preserve task continuity. Do not follow fixed percentage, timer or compact-count rules: context limits, cache behavior and product interfaces vary by model and version.

## 1. Inspect before intervening

When diagnosing usage, use the available context/usage view (for Claude Code, `/context` and `/cost` where supported). Distinguish:

- uncached input,
- cache writes,
- cache reads,
- generated output,
- tool results and tool definitions.

Cache reads are not automatically waste. They can be cheaper than resending or rediscovering useful context. Optimize unnecessary new context and repeated work, not the largest displayed number in isolation.

## 2. Choose the session action

- **Continue:** same task, relevant decisions and evidence remain available.
- **Compact:** same task is continuing but the conversation contains substantial resolved exploration or repeated output. Preserve the task objective, acceptance criteria, decisions, constraints, changed files, current state, tests/results, blockers and next actions.
- **Clear / new session:** unrelated task, stale assumptions, or a handoff is cleaner than carrying the old conversation. Save a concise handoff first if work is unfinished.

Do not compact simply because a percentage threshold or elapsed time was reached. Compacting has a cost and can discard details; inspect the actual context and task continuity first.

## 3. Handoff format

For unfinished work, write a compact handoff (usually under 200 words):

```text
Goal and acceptance criteria:
Decisions / constraints:
Current state:
Files changed:
Verification and results:
Open risks / blockers:
Next 1–3 actions:
```

Include exact paths, task IDs and commands only when they help resume. Do not paste full files, full logs or resolved investigation history. Keep durable project decisions in the repository's canonical documentation/task records; a chat handoff is not a replacement.

## 4. Conversation habits

- Start unrelated work in a fresh session.
- Batch independent reads or checks when doing so does not compromise quality.
- Paste relevant excerpts, not whole files, unless full context is necessary.
- Stop and correct a repeated or misdirected tool loop early.
- Prefer targeted output and concise summaries; see `context-efficiency`, `delegate-reading` and `mcp-output-token-discipline`.

## 5. Model and cache changes

Choose model/effort based on task difficulty, not a blanket rule. Avoid switching models mid-task without a reason; cache reuse and product billing behavior are implementation-dependent and may change. Check current product documentation/pricing before making numeric cost claims.

## Safety

Never discard required requirements, security constraints, test failures or unresolved decisions to make a handoff shorter. State uncertainty explicitly.
