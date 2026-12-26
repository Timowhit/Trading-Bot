# Quality gates

What each automated check enforces and what it does not. Add a row when you add a guardrail.

## Commands

| Check | Enforces | Runs |
|---|---|---|
| `ruff check .` | Python lint, import order, likely bugs, no `print` outside command line tools | `scripts/check.sh`, CI |
| `ruff format --check .` | Python formatting | `scripts/check.sh`, CI |
| `npx eslint .` | JavaScript lint: no `var`, loose `==` or `console.log` | `scripts/check.sh`, CI |
| `npx prettier --check .` | CSS, JS, JSON and YAML formatting (not Markdown or templates) | `scripts/check.sh`, CI |
| `python -m pytest -q` | Every test | `scripts/check.sh`, CI on Python 3.10 and 3.12, and on Windows |
| `scripts/check_windows_launch.ps1` | `run_dashboard.bat` starts the dashboard on waitress, and a second copy stops before its bot starts | CI, on Windows |
| `pip-audit -r requirements.txt` | Known vulnerabilities in what the app installs | CI; by hand after a dependency change |
| gitleaks | Secrets in every commit behind the change; false alarms go in `.gitleaks.toml`, as narrowly as possible | CI |

CI also runs weekly, so a new advisory shows up without a code change. Dependabot proposes updates; read the release notes before merging one that touches login, sessions or Robinhood.

## Guardrail tests

| Risk | Test | Limit |
|---|---|---|
| Layers mixed: Flask in trading code, SQL outside storage, orders outside the broker, impure decision code, settings saved without the lock | `tests/test_architecture.py` | Reads imports and text; cannot judge whether logic is in the right place |
| A route anyone can open | `tests/test_route_access.py` | Checks that signed-out visitors are refused, not what a public route reveals |
| Private files or secrets tracked by git; file names Windows cannot check out | `tests/test_repo_hygiene.py` | Looks at names; gitleaks looks at contents |
| Guides that point at missing files; skills without a trigger | `tests/test_repo_hygiene.py` | Cannot tell whether a guide is still true |
| Inline code, unlabelled controls, uncached assets | `tests/test_pages.py` | Static check of the HTML; layout and contrast need a browser |
| Live and backtest drifting apart | `tests/test_swing.py`, `tests/test_backtest.py` | Swing mode compares signals only; the trade-by-trade comparison is intraday, on made-up prices |
| Unsafe failure | `tests/test_failure_modes.py` | Only the failures listed in [failure-modes.md](failure-modes.md) |
| Tests reaching a real service | `tests/conftest.py` | Blocks Python sockets, not subprocesses |

## Claude Code hooks

`.claude/settings.json` runs two scripts around each edit. Both do nothing if they fail, and edits made through a shell command skip them, so CI stays the backstop. Rules: `.claude/hooks/rules.py`, tested in `tests/test_claude_hooks.py`.

| Hook | Behavior |
|---|---|
| Before an edit | Refuses private runtime files (`.env`, `.bot_secrets.json`, databases, session files) and `package-lock.json`, and says what to do instead |
| After an edit | Reports a Python file that needs `ruff format`, and adds a one-line reminder for files whose changes reach other systems |

## What stays judgment

Whether a strategy is worth trading, whether a result is overfitted, whether a message is clear, how a page looks on a phone, and anything that needs a real Robinhood login.
