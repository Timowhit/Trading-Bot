# Architecture

How each system works today and what must stay true. Read only the document for the system you are changing.

| Document | Read it when you touch |
|---|---|
| [feature-impact-matrix.md](feature-impact-matrix.md) | Anything that might reach more than one system |
| [trading-engine.md](trading-engine.md) | The loop, strategies, sizing, risk rules, backtests, the paper portfolio |
| [data-and-settings.md](data-and-settings.md) | Settings, secrets, the database, market time |
| [web-and-security.md](web-and-security.md) | Routes, login, pages, scripts, styles, the service worker |
| [integrations.md](integrations.md) | Robinhood, notifications, Render |
| [failure-modes.md](failure-modes.md) | Any code that can fail while money is at stake |
| [quality-gates.md](quality-gates.md) | Checks, CI, hooks, or adding a guardrail |

Rules that apply to every change are in [CLAUDE.md](../../CLAUDE.md). When a lasting behavior changes, update the document in the same pull request. Describe what the code does, not what is planned; plans belong in `notes/`.
