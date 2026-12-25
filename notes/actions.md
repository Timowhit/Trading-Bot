# Actions: the only tracker for outstanding work

Every open task, for everyone, lives here and nowhere else. Other files point to a task by ID and never keep its status. When a task is finished and verified it moves to [archive.notes.md](archive.notes.md) and is removed from this file.

- Goals, plans and decisions: [notes.md](notes.md). QA findings: [tester_findings.md](tester_findings.md). Ideas nobody has approved: [future/](future/2026-12-24-ideas-backlog.md).
- Last checked against the code: 2026-12-24 (commit `f415a59`, merged pull requests up to #15; #16 has merged since).

## Legend

- **ID prefixes:** `ENG-` the project owner (called Engineer; things only they can do), `SHR-` shared (the owner decides, then Claude acts), `REQ-` a goal the owner asked for (built by Claude), `CLD-` Claude, which can do it alone, `QA-` a finding in [tester_findings.md](tester_findings.md).
- **Status:** Not Started, In Progress, Blocked, Needs Verification, Deferred, Ongoing (a chore that never finishes).
- **Priority:** P0 (before real money), P1 (high value), P2 (nice to have), or `Unprioritized`. Priorities on `CLD-` and `SHR-` tasks are Claude's proposal; the owner can change them.
- **Start:** on Claude's tasks, when work can begin. `Now` means no other open work touches the same files.

## 1. Decisions for the owner

Each has a recommendation. Claude continues with other work until it is answered.

- [ ] **SHR-002** — What the bot must prove before it trades real money. **Recommended:** at least 3 months of paper trading and 30 closed trades, a return above buying and holding the same symbols after costs, a worst fall under 15%, and every P0 item here closed. Then start with a small fixed amount. These numbers are Claude's starting proposal, not an industry standard. | Owner: Engineer and Claude | Status: Not Started | Priority: P0 | Unblocks: ENG-006
- [ ] **SHR-005** — Keep or loosen the day-trade guard. FINRA replaced the pattern day trader rule and its $25,000 minimum on 2026-06-04, but brokers have until 2027-10-20 to phase the change in. **Recommended:** keep the guard on until the owner confirms in Robinhood which rule applies to their account; Claude then updates the guard and its wording. | Owner: Engineer and Claude | Status: Not Started | Priority: P1 | Refs: `PDTGuard` in `tradingbot/risk.py`, https://www.finra.org/rules-guidance/notices/26-10
- [ ] **SHR-006** — GitHub's "clear-text storage" alert on the Robinhood session file. Options: dismiss it in GitHub under **Security > Code scanning**, or have Claude stop writing `~/.tokens/robinhood.pickle` and keep that session in memory. **Recommended:** stop writing the file, once Claude confirms login still survives a restart. | Owner: Engineer and Claude | Status: Not Started | Priority: P2 | Refs: `tradingbot/rh_session.py`, old item A15
- [ ] **SHR-007** — Selling the app or taking a commission on profit. Running other people's money or selling signals can need registration as an investment adviser, so this needs a lawyer before any customer. **Recommended:** keep it personal until SHR-002 is met. | Owner: Engineer and Claude | Status: Deferred (until SHR-002 is met) | Priority: Unprioritized | Refs: [notes.md](notes.md) "Important decisions"

## 2. Things only the owner can do

- [ ] **ENG-007** — Get the hosted bot logged in again: open the dashboard, choose **Connect Robinhood**, approve on your phone, and press **Start**. If it says you are already logged in, restart the service in Render first (**Manual Deploy > Restart service**). Then, in Render under **Environment**, delete `ROBINHOOD_TOKEN`: it holds an old login that is no longer needed. Render's logs show Robinhood refusing the bot's login from at least 2026-12-17, so it could not trade, even on paper. | Owner: Engineer | Status: Not Started | Priority: P0 | Unblocks: ENG-005 | Refs: QA-011, QA-016
- [ ] **ENG-008** — Ask Robinhood support this, and keep the written answer: "May I connect my own rule-based Python program, which does not use AI, to the Robinhood Trading MCP so it can place orders unattended in my MCP account?" Then tell Claude what they said. Robinhood's help page covers AI agents only and does not answer it. If the answer is no, the choice of connection reopens. | Owner: Engineer | Status: Not Started | Priority: P0 | Unblocks: CLD-019 | Refs: SHR-003 (archived)
- [ ] **ENG-001** — Pick a notification channel and send a test. Easiest: install the **ntfy** app, subscribe to a long random topic name, set `NOTIFY_NTFY_TOPIC` to that name in `.env` or on Render, restart, then **Settings > Notifications > Send test notification**. | Owner: Engineer | Status: Not Started | Priority: P1 | Refs: README "Notifications", QA-011 (a message would have reported it), old item A16
- [ ] **ENG-002** — Test the strategies on real prices, which Claude cannot reach from its sandbox. On your computer, with your saved Robinhood login, run `python -m tradingbot.backtest --symbols QQQ SPY VOO --swing`, then again with `--set strategy=rsi`, `bollinger`, `sma_cross` and `macd`. Send Claude the reports. If REQ-002 lands first, its page replaces these commands. | Owner: Engineer | Status: Not Started | Priority: P0 | Refs: old item A17
- [ ] **ENG-003** — After the redesign merges, open every page once, switch light and dark, and use **Connect Robinhood** with your real login. | Owner: Engineer | Status: Blocked (waiting for REQ-004) | Priority: P1 | Refs: old item A14
- [ ] **ENG-004** — (Optional, only if you edit code yourself) install the developer tools: `pip install -r requirements-dev.txt` and `npm install`, then `scripts\check.bat` before committing. | Owner: Engineer | Status: Not Started | Priority: P2 | Refs: old item A18
- [ ] **ENG-005** — Let the paper portfolio run for the trial agreed in SHR-002, and look at `/performance` weekly. | Owner: Engineer | Status: Blocked (waiting for ENG-007, SHR-002 and REQ-003) | Priority: P0
- [ ] **ENG-006** — Turn on real-account trading. Paper stays the default; only the owner makes this switch. | Owner: Engineer | Status: Blocked (waiting for SHR-002, CLD-019, ENG-005 and the P0 tasks) | Priority: P0

## 3. The owner's goals (in progress)

- [ ] **REQ-001** — Bring the Wedding repository's standards here: `CLAUDE.md`, skills, architecture notes, tests and failure tests. `CLAUDE.md` and the failure tests are merged (#16); the rest is in review. | Owner: Claude | Status: In Progress (pull request #23) | Priority: P1
- [ ] **REQ-002** — Improve the strategies with automatic, continuous backtesting driven by the owner's preferences, with a page for the results. | Owner: Claude | Status: In Progress (pull request #21) | Priority: P1 | Refs: T1, T12 and P3 in the old backlog
- [ ] **REQ-003** — Trade automatically from the chosen strategy: paper by default, real account as an option, recovering from errors and restarts. Also covers QA-004, QA-005 and QA-011, and the owner's rule on automatic strategy switches ([notes.md](notes.md) "Important decisions"). | Owner: Claude | Status: In Progress (pull request #22) | Priority: P0 | Refs: T7 in the old backlog
- [ ] **REQ-004** — Redesign the look of the pages. | Owner: Claude | Status: In Progress (pull request #20) | Priority: P1

## 4. Claude can do alone

### 4.1 Fixes (before real money)

- [ ] **CLD-001** — Compare the ways to place real orders (`robin_stocks`, Robinhood Agentic Trading, Alpaca and similar): official support, whether unattended scripts are allowed, paper mode, order types, cost and work needed. Write it up in `notes/future/`. | Owner: Claude | Status: In Progress (written; pull request #18 merges after #22) | Priority: P0
- [ ] **CLD-002** — Retry the daily swing decision when it fails. One network error now skips the whole day, stop-loss included. | Owner: Claude | Status: In Progress (with REQ-003) | Priority: P0 | Refs: QA-001, `BotRunner.run` in `tradingbot/bot.py`
- [ ] **CLD-003** — Do not value a holding at its purchase price when its quote is missing; use the last known price, so the daily loss limit still sees the loss. | Owner: Claude | Status: In Progress (with REQ-003) | Priority: P0 | Refs: QA-006, `PaperPortfolio.equity`
- [ ] **CLD-004** — Keep paper and real equity history apart. | Owner: Claude | Status: In Progress (with REQ-003) | Priority: P0 | Refs: QA-007, `tradingbot/storage.py`
- [ ] **CLD-005** — Make the backtest follow the bot's rules: the daily loss limit should halt it as it halts the bot, the day-trade guard should apply, and both should start from the same default limits. Add a cost for the gap between buying and selling prices. | Owner: Claude | Status: Not Started | Priority: P1 | Start: after REQ-002 (same file) | Refs: QA-008
- [ ] **CLD-006** — Record the true reason for each trade. Every strategy's signals are logged as "SMA band". | Owner: Claude | Status: Not Started | Priority: P1 | Start: after REQ-002 | Refs: QA-009, `decide` in `tradingbot/engine.py`
- [ ] **CLD-007** — Cap the total invested and the overlap between holdings. QQQ, SPY and VOO hold many of the same companies, so three "separate" positions can act like one large one. | Owner: Claude | Status: Not Started | Priority: P1 | Start: after REQ-002 and REQ-003
- [ ] **CLD-017** — Save a trade and the portfolio change together, so a crash cannot lose the record. | Owner: Claude | Status: Not Started | Priority: P0 | Start: after REQ-003 (same files) | Refs: QA-014
- [ ] **CLD-019** — The real-order connection to Robinhood Agentic Trading, which trades from a separate account. Built in pull request #18, switched off in code and tested only against a simulated Robinhood. Still to do: turn it on and check the first real answers, only if Robinhood confirms in writing that a program without AI may use it. Paper stays the default. | Owner: Claude | Status: Blocked (waiting for ENG-008; pull request #18 merges after #22) | Priority: P0 | Refs: SHR-003 (archived), `notes/future/2026-12-24-real-order-connections.md` (pull request #18)
- [ ] **CLD-020** — After a restart, try every saved Robinhood login instead of only the `ROBINHOOD_TOKEN` setting. | Owner: Claude | Status: In Progress (fixed and tested; archive once merged) | Priority: P0 | Refs: QA-016, `tradingbot/rh_session.py`, `tests/test_saved_session.py`
- [ ] **CLD-018** — Refuse to open the dashboard when the secrets file is damaged, instead of treating it as "no password set", and write that file safely. | Owner: Claude | Status: In Progress (built and tested; archive once merged) | Priority: P1 | Refs: QA-015, `tradingbot/secret_store.py`, `tests/test_failure_modes.py`

### 4.2 Running reliably

- [ ] **CLD-008** — Serve the dashboard with a production web server instead of Flask's development server. It must stay a single process, or two copies of the bot would trade. | Owner: Claude | Status: Needs Verification (pull request #19 waiting for review; not yet run on Windows or deployed to Render) | Priority: P1 | Refs: `Trading_Bot_Dashboard.py`, `render.yaml`
- [ ] **CLD-009** — Log every settings change, start, stop, halt and mode switch, with a page to read it. | Owner: Claude | Status: Not Started | Priority: P1 | Start: after REQ-003 and REQ-004
- [ ] **CLD-010** — Warn before the Robinhood login expires, and show the login's age. | Owner: Claude | Status: Not Started | Priority: P1 | Start: after REQ-003
- [ ] **CLD-011** — Replace `print` with proper logging: levels, and a file that does not grow forever. | Owner: Claude | Status: Not Started | Priority: P2 | Start: after REQ-001 to REQ-003 (touches most files)

### 4.3 Pages

All start after REQ-004, so they are built in the new look.

- [ ] **CLD-012** — Performance page: compare the bot with SPY, add a daily profit calendar, and show how long each trade was held. | Owner: Claude | Status: Not Started | Priority: P1 | Start: after REQ-004
- [ ] **CLD-013** — A page per symbol: price chart, buy and sell points, and the distance to the next signal. | Owner: Claude | Status: Not Started | Priority: P2 | Start: after REQ-004
- [ ] **CLD-014** — Check symbols when they are added to the watchlist (exists, tradable). | Owner: Claude | Status: Not Started | Priority: P2 | Start: after REQ-003 and REQ-004
- [ ] **CLD-015** — Show what will change before a preset is applied. | Owner: Claude | Status: Not Started | Priority: P2 | Start: after REQ-004
- [ ] **CLD-016** — Refresh the README. It still says live order calls are commented out in a function that no longer exists. | Owner: Claude | Status: Not Started | Priority: P2 | Start: after REQ-001 to REQ-004
