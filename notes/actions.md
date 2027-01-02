# Actions: the only tracker for outstanding work

Every open task, for everyone, lives here and nowhere else. Other files point to a task by ID and never keep its status. When a task is finished and verified it moves to [archive.notes.md](archive.notes.md) and is removed from this file.

- Goals, plans and decisions: [notes.md](notes.md). QA findings: [tester_findings.md](tester_findings.md). Ideas nobody has approved: [future/](future/2026-12-24-ideas-backlog.md).
- Last checked against the code: 2026-12-25 (commit `86df60c`, merged pull requests up to #41).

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
- [ ] **SHR-012** — Approve the plan for a second login step: a code from an authenticator app, off until the owner sets it up. **Recommended:** approve way A and have it before real-account trading (ENG-006). Claude then builds it. | Owner: Engineer and Claude | Status: Not Started | Priority: Unprioritized | Refs: [plan](future/2027-01-02-second-login-step.md)

## 2. Things only the owner can do

- [ ] **ENG-007** — The hosted bot is logged in again: Render's log shows the login approved on 2026-12-25 at 12:22 PM Eastern and still valid after three deploys. The owner reported on 2026-12-30 that `ROBINHOOD_TOKEN` (an old login Robinhood refuses) is deleted from Render's Environment; Claude could not check that setting. Recent logs restore the login from the secret store, not from the environment. | Owner: Engineer | Status: Needs Verification | Priority: P0 | Refs: QA-011, QA-016
- [ ] **ENG-008** — Get Robinhood to allow the hosted bot's address. The owner reported on 2026-12-29 that the allowlist is done; Claude has not seen Robinhood's confirmation of it, so this stays open until it is checked. Robinhood Support answered in writing on 2026-12-24 that a rule-based Python program may connect to the Trading MCP for personal use, without further approval ([notes.md](notes.md) "Important decisions"). Still to do: reply to that email with the dashboard's redirect address so they can allow it for your account, and ask them to confirm that the program may place orders unattended, which the email does not mention. It is your dashboard's address followed by `/robinhood-agent/callback`. Keep the emails; tell Claude when they answer. Written answer received 2026-12-26 from Robinhood Support (the owner's email, not copied here): a rule-based program on the owner's own account needs no separate approval for personal use; the hosted redirect address was submitted to be allowlisted, not yet confirmed; once the owner authorizes the connection, the program may place and cancel orders unattended, with no approval on Robinhood's side unless trade approvals are on. Still open: confirm with Robinhood that the allowlist is done for the exact address (the dashboard's address followed by `/robinhood-agent/callback`; the copy in the email has a typo-like link, so check it), and keep trade approvals off in the Robinhood app. | Owner: Engineer | Status: Needs Verification | Priority: P0 | Unblocks: ENG-006 | Refs: SHR-002 and SHR-003 (archived)
- [ ] **ENG-001** — Pick a notification channel and send a test. Easiest: install the **ntfy** app, subscribe to a long random topic name, set `NOTIFY_NTFY_TOPIC` to that name in `.env` or on Render, restart, then **Settings > Alerts > Send test notification**. | Owner: Engineer | Status: Not Started | Priority: P1 | Refs: README "Notifications", QA-011 (a message would have reported it), old item A16
- [ ] **ENG-002** — Test the strategies on real prices, which Claude cannot reach from its sandbox. The first tests ran by themselves on 2026-12-25, and the bot switched its paper trading to RSI, 21 days, buy below 35, sell above 65, 8% stop-loss. Open **Strategy > Full test results** and send Claude a screenshot of the figures, which the log does not hold. | Owner: Engineer | Status: In Progress | Priority: P0 | Refs: old item A17
- [ ] **ENG-003** — The redesign is merged: open every page once, switch light and dark, and use **Connect Robinhood** with your real login. | Owner: Engineer | Status: Not Started | Priority: P1 | Refs: old item A14
- [ ] **ENG-004** — (Optional, only if you edit code yourself) install the developer tools: `pip install -r requirements-dev.txt` and `npm install`, then `scripts\check.bat` before committing. | Owner: Engineer | Status: Not Started | Priority: P2 | Refs: old item A18
- [ ] **ENG-005** — Let the hosted bot trade on paper long enough to show that its trades match the backtests (condition 2 for real orders), and look at `/performance` weekly. | Owner: Engineer | Status: Not Started (Render's log, checked 2026-12-31: the bot stopped on 2026-12-25 at 8:46 PM Eastern and has not run since, and the kill switch was pressed on 2026-12-30. Press Resume, then Start) | Priority: P0 | Refs: [runbook](live-trading-runbook.md) step 1
- [ ] **ENG-006** — Turn on real-account trading, once the [five conditions](../docs/architecture/automated-trading.md#before-real-orders) are met. Two steps, both only yours: set `ROBINHOOD_ALLOWS_THIS_PROGRAM` to `True` in `tradingbot/rh_agent.py` (done by the owner on 2026-12-31, before conditions 2 and 3 were met), then connect and switch in Settings. Don't switch to the real account before those are met. Follow the [runbook](live-trading-runbook.md). Start with a very small first order and watch it. Paper stays the default. | Owner: Engineer | Status: Blocked (waiting for ENG-005, ENG-008, CLD-024 and the P0 tasks) | Priority: P0
- [ ] **ENG-009** — (Optional) Turn on **Buy parts of a share** in Settings, after the 20-day paper run (ENG-005). Turning it on earlier starts that count over. Paper only. | Owner: Engineer | Status: Blocked (waiting for ENG-005) | Priority: Unprioritized | Refs: [results](future/2027-01-02-fractional-shares.md)
- [ ] **ENG-010** — (Optional) Choose two or three strategies under **Results > Strategies side by side** and press **Start comparison**. It can run during the paper run. | Owner: Engineer | Status: Not Started | Priority: Unprioritized | Refs: [plan](future/2027-01-02-side-by-side-plan.md)

## 3. The owner's goals (in progress)

- [ ] **REQ-002** — Improve the strategies with automatic, continuous backtesting driven by the owner's preferences, with a page for the results. | Owner: Claude | Status: Needs Verification (merged in pull request #21; not yet run on the owner's stocks, see ENG-002) | Priority: P1 | Refs: T1, T12 and P3 in the old backlog
- [ ] **REQ-003** — Trade automatically from the chosen strategy: paper by default, real account as an option, recovering from errors and restarts. It fixed QA-004, QA-005 and QA-011 (archived). Also covers the owner's rule on automatic strategy switches ([notes.md](notes.md) "Important decisions"). | Owner: Claude | Status: Needs Verification (merged in pull request #22 and tested against a simulated Robinhood; still to check on the hosted bot after ENG-007) | Priority: P0 | Refs: T7 in the old backlog
- [ ] **REQ-005** — Mid-term, long-term and buy-and-hold trading styles, and suggested stocks and funds for an owner who is not sure what to watch. | Owner: Claude | Status: Needs Verification (built and tested on simulated prices; the suggestions have not yet run on Robinhood's prices, which Claude can't reach) | Priority: Unprioritized | Refs: `notes/future/2026-12-26-long-styles.md`
- [ ] **REQ-006** — A simpler page: four sections instead of seven tabs, suggested next steps, advanced options folded away. | Owner: Claude | Status: Needs Verification (built and checked with sample data; the owner has not tried it on the hosted bot) | Priority: Unprioritized | Refs: `docs/architecture/design.md`

- [ ] **REQ-007** — Choose strategies by the owner's goal: the highest ratio of profit to loss within their risk limit, for every holding style, with suggested stocks to add or ignore. Built in four steps, CLD-030 to CLD-033 (all archived). Left: check it on the hosted bot. | Owner: Claude | Status: Needs Verification | Priority: Unprioritized | Refs: [notes.md](notes.md) "Important decisions", [evidence](future/2026-12-30-strategy-approaches.md)

## 4. Claude can do alone

### 4.1 Fixes (before real money)

- [ ] **CLD-019** — The real-order connection to Robinhood Agentic Trading, which trades from a separate account. Built in pull request #18, tested only against a simulated Robinhood. Still to do: check the first real answers with the owner once they switch it on, the list of holdings and an order placed by hand in the app included. | Owner: Claude | Status: Blocked (waiting for the owner to connect the account, ENG-006) | Priority: P0 | Refs: SHR-003 (archived), `notes/future/2026-12-24-real-order-connections.md`
- [ ] **CLD-028** — Give the owner a way to settle missing shares that no sale explains, such as a transfer or a reverse split. The bot changes nothing and buys nothing new until the account matches its records again (checked in the code and tests on 2026-12-26, one hole closed as CLD-029); what is missing is the owner's way out. Sales by hand are settled automatically (CLD-023, archived). | Owner: Claude | Status: Deferred (the owner chose to keep the manual path until before real orders, 2026-12-30) | Priority: P2 | Origin: CLD-023 | Refs: `reconcile` in `tradingbot/execution.py`
- [ ] **CLD-024** — Test the kill switch on the hosted bot while it trades on paper (condition 3 for real orders): no new orders after it, also after a restart, until Resume. Automated tests cover this (`tests/test_kill_switch_and_crashes.py`); it has not been tried on Render while the bot trades: the press on 2026-12-30 came when it was already stopped. Steps: [runbook](live-trading-runbook.md) step 4. | Owner: Claude, with the owner pressing the switch | Status: Blocked (waiting for ENG-005: the bot must be running) | Priority: P0
- [ ] **CLD-034** — Compare the hosted bot's paper trades with a backtest of the same days, stocks and settings, for condition 2: every trade must appear in both (SHR-009, archived). The comparison is built and shown under **Performance > Paper trades against a backtest**; it matches simulated runs of the real bot loop. Nothing real has been compared: 0 trading days and 0 trades so far. Left: read the result once the paper run has its 20 trading days and a full trade, and explain any difference. | Owner: Claude | Status: Blocked (waiting for the paper run, ENG-005) | Priority: P0 | Refs: `tradingbot/paper_check.py`, [how it compares](../docs/architecture/automated-trading.md#paper-run-against-a-backtest), [runbook](live-trading-runbook.md)

### 4.2 Running reliably

Nothing open at the moment.

### 4.3 Choosing strategies (REQ-007)

Nothing open at the moment.

### 4.4 Pages

The new look (REQ-004) is merged. Tasks that touch files changed by an open pull request wait for it.

