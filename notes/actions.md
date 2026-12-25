# Actions: the only tracker for outstanding work

Every open task, for everyone, lives here and nowhere else. Other files point to a task by ID and never keep its status. When a task is finished and verified it moves to [archive.notes.md](archive.notes.md) and is removed from this file.

- Goals, plans and decisions: [notes.md](notes.md). QA findings: [tester_findings.md](tester_findings.md). Ideas nobody has approved: [future/](future/2026-12-24-ideas-backlog.md).
- Last checked against the code: 2026-12-25 (commit `585c374`, merged pull requests up to #40).

## Legend

- **ID prefixes:** `ENG-` the project owner (called Engineer; things only they can do), `SHR-` shared (the owner decides, then Claude acts), `REQ-` a goal the owner asked for (built by Claude), `CLD-` Claude, which can do it alone, `QA-` a finding in [tester_findings.md](tester_findings.md).
- **Status:** Not Started, In Progress, Blocked, Needs Verification, Deferred, Ongoing (a chore that never finishes).
- **Priority:** P0 (before real money), P1 (high value), P2 (nice to have), or `Unprioritized`. Priorities on `CLD-` and `SHR-` tasks are Claude's proposal; the owner can change them.
- **Start:** on Claude's tasks, when work can begin. `Now` means no other open work touches the same files.

## 1. Decisions for the owner

Each has a recommendation. Claude continues with other work until it is answered.

- [ ] **SHR-005** — Keep or loosen the day-trade guard. FINRA replaced the pattern day trader rule and its $25,000 minimum on 2026-06-04, but brokers have until 2027-10-20 to phase the change in. **Recommended:** keep the guard on until the owner confirms in Robinhood which rule applies to their account; Claude then updates the guard and its wording. | Owner: Engineer and Claude | Status: Not Started | Priority: P1 | Refs: `PDTGuard` in `tradingbot/risk.py`, https://www.finra.org/rules-guidance/notices/26-10
- [ ] **SHR-006** — GitHub's "clear-text storage" alert on the Robinhood session file. Options: dismiss it in GitHub under **Security > Code scanning**, or have Claude stop writing `~/.tokens/robinhood.pickle` and keep that session in memory. **Recommended:** stop writing the file, once Claude confirms login still survives a restart. | Owner: Engineer and Claude | Status: Not Started | Priority: P2 | Refs: `tradingbot/rh_session.py`, old item A15
- [ ] **SHR-007** — Selling the app or taking a commission on profit. Running other people's money or selling signals can need registration as an investment adviser, so this needs a lawyer before any customer. **Recommended:** keep it personal until the conditions for real orders are met. Robinhood's written answer covers personal, noncommercial use only, so a sold app could not rely on it. | Owner: Engineer and Claude | Status: Deferred (until the conditions for real orders are met) | Priority: Unprioritized | Refs: [notes.md](notes.md) "Important decisions"

## 2. Things only the owner can do

<<<<<<< HEAD
- [ ] **ENG-007** — The hosted bot is logged in again: Render's log shows the login approved on 2026-12-25 at 12:22 PM Eastern and still valid after three deploys. Left to do: in Render under **Environment**, delete `ROBINHOOD_TOKEN`, an old login that Robinhood refuses. | Owner: Engineer | Status: In Progress | Priority: P0 | Refs: QA-011, QA-016
- [ ] **ENG-008** — Ask Robinhood support this, and keep the written answer: "May I connect my own rule-based Python program, which does not use AI, to the Robinhood Trading MCP so it can place orders unattended in my MCP account?" Then tell Claude what they said. Robinhood's help page covers AI agents only and does not answer it. If the answer is no, the choice of connection reopens. | Owner: Engineer | Status: In Progress (on 2026-12-24 the support chat could not confirm it and the owner moved on to a person; no written answer recorded yet) | Priority: P0 | Unblocks: CLD-019 | Refs: SHR-003 (archived)
=======
- [ ] **ENG-007** — Get the hosted bot logged in again: open the dashboard, choose **Connect Robinhood**, approve on your phone, and press **Start**. If it says you are already logged in, restart the service in Render first (**Manual Deploy > Restart service**). Then, in Render under **Environment**, delete `ROBINHOOD_TOKEN`: it holds an old login that is no longer needed. Render's logs show Robinhood refusing the bot's login from at least 2026-12-17, so it could not trade, even on paper. **Before you do:** Robinhood's [help page](https://robinhood.com/us/en/support/articles/third-party-connections/) says a trading API may be linked to an account only with its written authorization, and this login appears to fall under that even on paper, so connecting is the owner's risk to accept. | Owner: Engineer | Status: Not Started | Priority: P0 | Unblocks: ENG-005 | Refs: QA-011, QA-016
- [ ] **ENG-008** — Get Robinhood to allow the hosted bot's address. Robinhood Support answered in writing on 2026-12-24 that a rule-based Python program may connect to the Trading MCP for personal use, without further approval ([notes.md](notes.md) "Important decisions"). Still to do: reply to that email with the dashboard's redirect address so they can allow it for your account, and ask them to confirm that the program may place orders unattended, which the email does not mention. It is your dashboard's address followed by `/robinhood-agent/callback`. Keep the emails; tell Claude when they answer. | Owner: Engineer | Status: In Progress | Priority: P0 | Unblocks: ENG-006 | Refs: SHR-002 and SHR-003 (archived)
>>>>>>> origin/Stock_market
- [ ] **ENG-001** — Pick a notification channel and send a test. Easiest: install the **ntfy** app, subscribe to a long random topic name, set `NOTIFY_NTFY_TOPIC` to that name in `.env` or on Render, restart, then **Settings > Notifications > Send test notification**. | Owner: Engineer | Status: Not Started | Priority: P1 | Refs: README "Notifications", QA-011 (a message would have reported it), old item A16
- [ ] **ENG-002** — Test the strategies on real prices, which Claude cannot reach from its sandbox. The first tests ran by themselves on 2026-12-25, and the bot switched its paper trading to RSI, 21 days, buy below 35, sell above 65, 8% stop-loss. Open **Backtests** and send Claude a screenshot of the figures, which the log does not hold. | Owner: Engineer | Status: In Progress | Priority: P0 | Refs: old item A17
- [ ] **ENG-003** — The redesign is merged: open every page once, switch light and dark, and use **Connect Robinhood** with your real login. | Owner: Engineer | Status: Not Started | Priority: P1 | Refs: old item A14
- [ ] **ENG-004** — (Optional, only if you edit code yourself) install the developer tools: `pip install -r requirements-dev.txt` and `npm install`, then `scripts\check.bat` before committing. | Owner: Engineer | Status: Not Started | Priority: P2 | Refs: old item A18
- [ ] **ENG-005** — Let the hosted bot trade on paper long enough to show that its trades match the backtests (condition 2 for real orders), and look at `/performance` weekly. | Owner: Engineer | Status: Blocked (waiting for ENG-007) | Priority: P0
- [ ] **ENG-006** — Turn on real-account trading, once the [five conditions](../docs/architecture/automated-trading.md#before-real-orders) are met. Two steps, both only yours: set `ROBINHOOD_ALLOWS_THIS_PROGRAM` to `True` in `tradingbot/rh_agent.py`, then connect and switch in Settings. Start with a very small first order and watch it. Paper stays the default. | Owner: Engineer | Status: Blocked (waiting for ENG-005, ENG-008, CLD-024 and the P0 tasks) | Priority: P0

## 3. The owner's goals (in progress)

- [ ] **REQ-002** — Improve the strategies with automatic, continuous backtesting driven by the owner's preferences, with a page for the results. | Owner: Claude | Status: Needs Verification (merged in pull request #21; not yet run on the owner's stocks, see ENG-002) | Priority: P1 | Refs: T1, T12 and P3 in the old backlog
- [ ] **REQ-003** — Trade automatically from the chosen strategy: paper by default, real account as an option, recovering from errors and restarts. It fixed QA-004, QA-005 and QA-011 (archived). Also covers the owner's rule on automatic strategy switches ([notes.md](notes.md) "Important decisions"). | Owner: Claude | Status: Needs Verification (merged in pull request #22 and tested against a simulated Robinhood; still to check on the hosted bot after ENG-007) | Priority: P0 | Refs: T7 in the old backlog

## 4. Claude can do alone

### 4.1 Fixes (before real money)

- [ ] **CLD-019** — The real-order connection to Robinhood Agentic Trading, which trades from a separate account. Built in pull request #18, switched off in code and tested only against a simulated Robinhood. Still to do: check the first real answers with the owner once they switch it on, the list of holdings included. | Owner: Claude | Status: Blocked (waiting for ENG-006) | Priority: P0 | Refs: SHR-003 (archived), `notes/future/2026-12-24-real-order-connections.md`
- [ ] **CLD-023** — Give the owner a way to settle a difference between the bot's records and Robinhood. Shares sold outside the bot now stop every new position until they match again, and the only way to make them match is to buy the shares back. | Owner: Claude | Status: Not Started | Priority: P1 | Start: Now | Refs: `_check_holdings` in `tradingbot/execution.py`
- [ ] **CLD-024** — Test the kill switch on the hosted bot while it trades on paper (condition 3 for real orders): no new orders after it, also after a restart, until Resume. Automated tests cover this; it has not been tried on Render. | Owner: Claude, with the owner pressing the switch | Status: Blocked (waiting for ENG-007) | Priority: P0

### 4.2 Running reliably

- [ ] **CLD-008** — Serve the dashboard with a production web server instead of Flask's development server. It must stay a single process, or two copies of the bot would trade. | Owner: Claude | Status: Needs Verification (merged in #19 and live on Render since 2026-12-25; still to be run once on Windows) | Priority: P1 | Refs: `Trading_Bot_Dashboard.py`, `render.yaml`

### 4.3 Pages

The new look (REQ-004) is merged. Tasks that touch files changed by an open pull request wait for it.

