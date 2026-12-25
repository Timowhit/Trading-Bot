---
name: mcp-output-token-discipline
description: Use when diagnosing MCP/tool-definition overhead, configuring connected tool servers, or reducing noisy shell and tool output.
compatibility: Claude Code and other agent environments with MCP or terminal tools.
---

# MCP and tool-output discipline

Reduce avoidable tool overhead without removing capabilities needed for the task.

## 1. Distinguish the sources of context

- **Tool definitions:** connected MCP servers may expose large schemas/descriptions to the agent. The amount and caching behavior depend on the host and integration; do not assume every definition is resent in full on every turn.
- **Tool results:** large file contents, API responses, logs and command stdout are added to the conversation when returned.
- **Reasoning and narration:** repeating tool results or describing every operation adds further context.

Diagnose which source is actually responsible before recommending changes.

## 2. MCP configuration

- Disable or disconnect a server only when the user does not need it for the current workflow. Prefer per-project or temporary disabling where supported.
- If the host supports tool filtering, expose only the tools needed for a workflow. Do not claim a feature exists without checking the host's current documentation.
- Consider a CLI or direct API for a high-volume operation only when it is secure, supported and genuinely returns a smaller, more useful result.
- Do not remove GitHub, database, deployment or other integrations that the project relies on merely to reduce schema count.
- Never estimate token savings per server without measuring the actual environment.

## 3. Bound command output

- Use targeted commands: `git log -n 10 --oneline`, `git diff --stat`, `rg -n "pattern" tradingbot tests`, `pip list`.
- For tests, preserve the exit code while returning a short summary and relevant failures. A temporary log can retain full diagnostics without printing all successful output.
- For JSON/API results, select only required fields with `jq` or the tool's field/filter options when available.
- Avoid unbounded `cat`, `find`, `tree`, broad `grep`, full API payloads and entire test logs.
- Do not truncate output in a way that hides failures or changes command semantics.

## 4. Summarize correctly

A tool result is already in context. State the decision and the relevant path, line, count or failure; do not quote the result back verbatim. If a summary script or hook is used, retain the original exit status and make full logs accessible for diagnosis.

## 5. Be honest

Tool schema overhead, caching and pricing vary by host, model and version. Explain the likely mechanism, distinguish measured results from estimates, and avoid fixed token claims.
