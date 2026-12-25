---
name: delegate-reading
description: Use for read-heavy repository surveys, cross-file tracing, broad audits or "where is/how does" questions when a short evidence-based digest is better than loading many source files into the main session.
argument-hint: '[question or scope]'
---

# Delegate reading

Goal: keep bulk source material out of the primary reasoning context while preserving enough evidence to make a correct decision.

## Choose the smallest retrieval method

1. **Known file or symbol:** inspect it directly; do not delegate.
2. **Unknown location:** search first with `rg -n`, GitHub code search or a narrow file listing. Return paths and line references.
3. **A few relevant files:** read only the necessary ranges in the main session.
4. **Broad survey:** delegate independent read-only investigations when three or more substantial files, multiple subsystems or a branch-wide audit genuinely need inspection.

Do not spawn an agent just to save tokens. Agent prompts, agent reasoning and returned summaries also cost tokens.

## Delegation brief

Give each agent a cold-start brief with:

- **Goal:** the decision or deliverable the main session needs.
- **Scope:** exact directories, symbols, files or bounded question.
- **Constraints:** read-only unless explicitly authorized; no unrelated exploration.
- **Method:** search first; inspect narrow ranges; follow only direct dependencies.
- **Evidence:** report exact `path:line` references and distinguish facts from inference.
- **Output cap:** usually 5–10 bullets or under 200 words; no pasted source blocks.

Example:

```text
Goal: identify the files and tests involved in the paper reset flow.
Scope: tradingbot, static/js and tests.
Method: search for the reset route and follow direct calls only; do not survey unrelated modules.
Report: ordered flow, relevant path:line references, tests, and any uncertainty.
Limit: 10 bullets, under 180 words, no source excerpts.
Read-only; do not edit files.
```

## Parallel work

Delegate only independent questions in one batch. Assign non-overlapping scopes. Do not ask multiple agents to inspect the same files or let read-only agents edit. Do not duplicate an agent's work in the main session while it is running.

Use the cheapest available agent/model that can answer reliably. Retrieval and path discovery need less reasoning than security, authorization or architecture judgments. If the environment does not expose a suitable subagent, use search and narrow reads directly.

## Integrating results

- Treat the digest as a navigation aid, not a substitute for source verification before edits or high-risk conclusions.
- Open the exact cited lines yourself when implementation, security or data correctness depends on them.
- Ask the same agent for a focused follow-up if its retained context is useful; do not launch a duplicate survey.
- Report only findings relevant to the decision. Do not echo the raw investigation report.

## Where this project keeps its documentation

Start with `CLAUDE.md` and `docs/architecture/feature-impact-matrix.md` when the change crosses systems. Read only the architecture documents for affected rows. For a narrow task, use the closest system document or existing code/tests directly; do not preload the architecture directory.

Canonical records are in `notes/actions.md`, `notes/notes.md`, `notes/tester_findings.md` and `notes/archive.notes.md`. Search the relevant record for the task or symptom; do not read every notes file by default.
