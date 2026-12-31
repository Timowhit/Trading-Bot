# Trading Bot — Engineering Contract

Repository-wide rules that apply to every change. Keep this file concise and stable. How each system behaves belongs in `docs/architecture/`; repeatable procedures belong in `.claude/skills/`. Read only the guidance relevant to the systems a task touches.

## Product and stack

A personal trading bot with a web dashboard. It watches stocks through Robinhood, turns prices into signals, applies risk rules and trades a simulated (paper) portfolio, with a backtester that replays history through the same rules. It holds brokerage access and decides what to do with money, so trading correctness, safe failure, secret handling, accurate market time and honest results are critical.

Stack: Python 3.10+ (CI and Render run 3.12), Flask with Jinja templates, `robin_stocks`, SQLite through `sqlite3`, plain CSS and one browser script per page. Tests use pytest; ruff, ESLint, Prettier and GitHub Actions enforce quality. Node is for development tools only. Do not add a frontend framework, a bundler or a second server runtime without owner approval.

The owner runs it on Windows and on Render (Linux): keep both working.

## Source of truth and documentation map

Each kind of information has one home. Link to it instead of copying it.

| Concern | Canonical location |
|---|---|
| Rules for every change | `CLAUDE.md` (this file) |
| How systems behave, their invariants and tests | `docs/architecture/` |
| Which systems a change is likely to affect | `docs/architecture/feature-impact-matrix.md` |
| What must happen when something breaks | `docs/architecture/failure-modes.md` |
| What the automated checks enforce | `docs/architecture/quality-gates.md` |
| All open work, including owner-only actions | `notes/actions.md` (only task tracker) |
| Requests, plans, decisions, open questions | `notes/notes.md` |
| Unapproved ideas and proposals | `notes/future/` |
| Bugs and QA findings (`QA-` IDs) | `notes/tester_findings.md` |
| Finished and retired work (append-only) | `notes/archive.notes.md` |
| Reusable workflows | `.claude/skills/` |
| Using, configuring and deploying the app | `README.md` |

At task start: check `git status` and relevant diffs, read this file, then the task's record and only the architecture documents, code and tests the change touches. Check documentation against the code when behavior matters.

If instructions conflict: safety and the owner's current instruction first, then confirmed decisions, then code and tests as evidence, then this file and the architecture documents, then task records. Ideas and findings are not approved work.

## Trading safety

These rules outrank features, speed and tidiness.

- **Paper is the default.** A new install, an unset or invalid mode, a restart or an upgrade must never put the bot into live trading. A real account is always available as an option, and only the owner turns it on. Claude never switches it on, places a real order or enters broker credentials.
- **Real orders need the live mode.** They may be placed only while the trading mode is live, and only the dedicated mode switch can set it: not a settings save, a preset, a default or a restart. Every order goes through the risk rules, the kill switch and order tracking.
- **One mode switch:** `trading_mode` is live only after `POST /api/trading-mode`, and is checked again before every order. The connection for real orders (`tradingbot/rh_agent.py`) has its own switch in code, `ROBINHOOD_ALLOWS_THIS_PROGRAM`, which only the owner changes; while it is off, live refuses to start. Never place orders through `robin_stocks`. See `docs/architecture/automated-trading.md`.
- **When unsure, do not trade.** A missing or impossible price, unreadable settings, a lost login or an exception means no new position. Never invent a price, a balance or a fill. If it is unclear whether an order went through, check with the broker; never blindly send it again.
- **Stops hold.** A halt (kill switch or daily loss limit) survives restarts, settings saves and preset changes, and only the owner's Resume clears it. No code path may place an order while halted.
- **Risk rules live in one place.** Every order decision goes through `decide()` in `tradingbot/engine.py` and `tradingbot/risk.py`. Do not copy a rule elsewhere or loosen a default limit without owner approval.
- **A backtest runs what the bot trades.** Live, swing and backtest build strategies only through `make_strategy()` and decide through `decide()`. A difference between them is a defect unless listed in `docs/architecture/trading-engine.md`.
- **Report results honestly.** A backtest uses only what was known at that moment, includes trading costs and is judged on data that was not used to tune it. Report return beside buy-and-hold, drawdown, number of trades, period, symbols and settings, so anyone can reproduce it. Synthetic prices prove the code works, never that a strategy makes money.

## Commands and quality gates

- `python Trading_Bot_Dashboard.py`: run locally (`run_dashboard.bat` on Windows).
- `python -m tradingbot.backtest ...`: replay a strategy.
- `scripts/check.sh` (`scripts\check.bat`): lint, formatting and every test. **Must pass before a change is done**; CI runs the same steps plus dependency and secret scans.
- Setup once: `pip install -r requirements-dev.txt` and `npm install`.
- Fix formatting with `ruff format .` and `npx prettier --write .`; fix lint with `ruff check --fix .` and `npx eslint --fix .`.
- While iterating, run the file you are working on: `python -m pytest -q tests/test_risk_engine.py`.

## Code conventions and layers

- Python: ruff (`pyproject.toml`): 4 spaces, single quotes, 120 columns, sorted imports. JavaScript and CSS: Prettier and ESLint.
- Docstring on every public module, class and function whose name does not say it all: what it does, its units (0.05 = 5%), what it returns and what it raises.
- Named constants instead of magic numbers. Comments explain why, not what; history belongs in git.
- Inject clocks, brokers, sleeps and notifiers (as `BotRunner` does) so failures can be tested without patching internals.

| Layer | Responsibility |
|---|---|
| `Trading_Bot_Dashboard.py` | Builds the services and starts the server. No routes or trading logic. |
| `tradingbot/strategy.py`, `engine.py`, `risk.py`, `market_clock.py`, `performance.py` | Pure decisions and calculations. No network, files, database or Flask. |
| `tradingbot/bot.py` | The loop: reads the broker, asks the engine, journals, notifies. |
| `tradingbot/suggestions.py` | Which stocks suited a strategy. Never changes a setting. |
| `tradingbot/execution.py`, `autopilot.py` | Paper fills and real orders behind one interface; keeping the bot running. |
| `tradingbot/broker.py` | The only place that reads market data from a brokerage. Never sends orders. |
| `tradingbot/rh_agent.py` | The only place that may send a real order. |
| `tradingbot/storage.py` | All SQL. Parameterized; one lock around the connection. |
| `tradingbot/settings.py`, `secret_store.py` | Defaults, validation and atomic saves; secrets in a separate owner-only file. |
| `tradingbot/logs.py` | Where log messages go and what is hidden from them. Use `logging.getLogger(__name__)`, never `print`. |
| `tradingbot/web/` | Blueprints: validate, call the services through `S`, answer. The only package that imports Flask. |
| `templates/`, `static/` | Pages and one script per page. No trading rules in JavaScript. |

`tests/test_architecture.py` enforces these boundaries.

## Engineering invariants

- **Settings:** a default in `default_settings()` and a range check in `settings.py` for every user-editable value. Change settings with `SettingsFile.update()`, which locks and saves atomically; never load, edit and save by hand. Keys in `PROTECTED_SETTINGS` never come from the browser.
- **Time:** market logic uses `MarketClock` and timezone-aware Eastern datetimes, never the server's local date. Test DST changes, holidays and early closes.
- **Money:** fractions for percentages, one source for each figure (`paper.py`, `performance.py`). Cash plus positions must reconcile after every fill.
- **Storage:** the owner's database outlives every release. Schema changes are additive and safe to run twice; never drop or rewrite the journal.
- **Threads:** the bot thread and web requests share state. Hold the owning lock for check-then-act, and never hold one during a network call.
- **Integrations** (Robinhood, notifications) fail without stopping the loop or losing a halt. Tests never reach a real service.
- **Secrets:** Robinhood credentials, session tokens, webhook URLs and password hashes never go in git, logs, `bot_settings.json`, error messages or the browser. The same goes for full account numbers.
- Justify each new dependency. Keep changes focused: no unrelated refactors, renames or reformatting.

## Web, views and accessibility

- Every route has `@require_auth` or is on the reviewed public list in `tests/test_route_access.py`. State-changing routes use POST. Errors sent to the browser are plain sentences, never exception text.
- Pages extend `templates/base.html`; link files with `asset('css/x.css')`.
- No inline `<script>`, `on*=` or `style=""` (the Content-Security-Policy blocks them). Wire behavior with `data-click`, `data-submit` and `data-change` through `static/js/actions.js`.
- Use theme tokens from `static/css/theme.css`, never raw colors. Light and dark themes both keep text at 4.5:1 contrast.
- Every control has a label, icon-only buttons have an `aria-label`, and color is never the only cue. Escape anything put in `innerHTML`; prefer `textContent`.
- The trading mode (PAPER or LIVE) is visible on every app page.

Details: `docs/architecture/web-and-security.md`.

## Testing and failure testing

- Derive tests from acceptance criteria. Every confirmed bug gets a regression test that fails before the fix.
- Test how it breaks, not only that it works. A change to the loop, broker, risk, settings, storage or an integration covers its rows in `docs/architecture/failure-modes.md`, and adds a row for a new way to fail.
- Assert the safe outcome: no order, halt kept, money reconciled, owner told. "It did not crash" is not enough.
- A new or changed strategy needs signal tests, a live-equals-backtest parity test and a comparison with buy-and-hold.
- Tests are deterministic: fixed prices, seeds, clocks and temporary folders. `tests/conftest.py` blocks outside network access. Never point a test at the owner's real settings or database.
- Never skip, weaken or delete a test to get green. Report exactly what ran, passed, failed and was not run, with the reason.

## Task records

- Task status and IDs follow `notes/actions.md`. Never reuse an ID, or invent an owner, priority or date.
- Check a task against the code before changing its status. "Needs verification" is a valid status; do not round it up to done.
- A pull request that finishes a task moves its record to the archive with the evidence, and updates the architecture document if behavior changed.
- Owner-only work (real Robinhood login, Render settings, secrets, real-money decisions) is recorded as the owner's task. Never claim it was done.

## Change impact

Before editing, use the feature-impact matrix. In the pull request, state briefly: systems touched; what changes and what must stay the same (saved settings, journal, halts, URLs); and the likely regressions with the tests that would catch them. Scale it to the change.

## Reusable workflows

Use a skill only when its trigger matches, and one workflow per task:

- `/feature-development`: build a feature end to end.
- `/strategy-change`: add, tune or judge a trading strategy or risk rule.
- `/failure-testing`: break a system on purpose and prove it fails safely.
- `/qa-regression`: verify a feature, fix or release.
- `/security-audit`: security review.
- `/bug-triage`: turn a report or screenshot into a reproduced, classified finding.
- `/context-efficiency`, `/delegate-reading`, `/session-token-hygiene`, `/mcp-output-token-discipline`: keep long sessions lean.

## Completion standard

A change is complete when its acceptance criteria are met, `scripts/check.sh` passes, the final diff has been reviewed and affected records are updated. Report the outcome, key files, settings or schema impact, exact commands with results, anything not run and why, and what remains for the owner. Never claim that tests, a deployment or a real-broker check happened unless it did.
