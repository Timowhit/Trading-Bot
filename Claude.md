# Claude.md — Project Log

Claude's working file for this project: **status, actions taken, plans, and requests**.
Anything that needs *your* input lives in [Action.md](Action.md).

| Section | What's in it |
|---|---|
| [0. Conventions](#0-conventions) | How code in this repo is written and checked (read before changing anything) |
| [1. Status](#1-status) | Where the project stands right now |
| [2. Activity log](#2-activity-log) | What Claude did, newest first |
| [3. Plan](#3-plan) | Target structure + phased migration |
| [4. Ideas backlog](#4-ideas-backlog) | Features, pages, security, UI/UX, pivots, user pain points |
| [5. Requests](#5-requests) | Open questions for the owner (mirrored in Action.md) |

**How to update this file:** add a dated line to the activity log, move ideas between
backlog → plan → done, and keep Status short enough to read in 30 seconds.

**Priority key:** 🔴 P0 must fix before real money · 🟠 P1 high value · 🟡 P2 nice to have · ⚪ P3 someday · ✅ done · ◐ partly done
**Effort key:** S < 1 hr · M a few hours · L a day+ · XL multi-day

---

## 0. Conventions

Modelled on the Wedding repo's `CLAUDE.md`, adapted to Python/Flask.

### Commands
- `python Trading_Bot_Dashboard.py`: run locally (`run_dashboard.bat` on Windows).
- `scripts/check.sh` (`scripts\check.bat`): ruff lint + ruff format check + ESLint + Prettier check + pytest.
  **Must pass before a change is done**; CI runs the same steps. Setup once:
  `pip install -r requirements-dev.txt` and `npm install` (Node is for the dev tools only).
- `ruff format .` and `npx prettier --write .` fix formatting; `ruff check --fix .` and `npx eslint --fix .` fix lint.
- `python -m tradingbot.backtest ...`: replay a strategy before trusting it with money.

### Code style
- Python: ruff (`pyproject.toml`): 4 spaces, single quotes, 120 columns, sorted imports. Must run on Python 3.9.
- CSS/JS: Prettier (`.prettierrc.json`) with the same settings; ESLint (`eslint.config.js`) bans `var`,
  loose `==` (except `== null`) and `console.log` (use `console.info/warn/error`).
- Comments explain *why*, not what. History belongs in git, not in comments.
- Named constants instead of magic numbers.

### Layers
- `Trading_Bot_Dashboard.py` only builds the services and starts the server. No routes or trading logic.
- `tradingbot/` never imports Flask (except `tradingbot/web/`). Trading logic, the broker, settings,
  storage and strategies are testable on their own.
- Routes live in the blueprints in `tradingbot/web/` and reach shared objects through `S` (`S.runner`,
  `S.store`, ...). Protected routes use `@require_auth`.
- Every robin_stocks call goes through `tradingbot/broker.py`; nothing else imports `rh` for data.
- Strategies are built only by `make_strategy()`, which the bot, swing mode and the backtester share.
  A new strategy needs a parity test (live = backtest) in `tests/test_swing.py`.
- Settings: defaults in `default_settings()`, every user-editable value validated in
  `validate_risk_settings()` (or `validate_strategy_settings()`). Secrets never go in `bot_settings.json`.
- Live order placement stays disabled (`broker.buy_limit/sell_limit`) until the owner explicitly turns it on.

### Views
- Every page extends `templates/base.html`. App pages set `{% block nav %}<key>{% endblock %}` to get the
  site header (`_site_header.html`) and footer; add a new page to the `links` list there.
- Link files with `asset('css/x.css')`, never a bare `/static/...` URL: it adds a content hash so browsers and
  the service worker don't mix old and new files.
- **No inline code**: no `<script>` blocks, `on*=` handlers or `style=""`, in templates or in HTML that
  scripts build. The Content-Security-Policy blocks them and `tests/test_pages.py` checks every page.
  Use `data-click="fn"` / `data-submit` / `data-change` (+ `data-arg`), wired by `static/js/actions.js`,
  and list those functions in the page script's `/* exported ... */` header.
- Styles go in `static/css/theme.css` (shared, tokens for both themes) or the page's own CSS file, using
  tokens (`var(--text)`, `var(--surface)`, ...), never raw colors, so light and dark mode both work.
- Look: calm and flat. No gradients, glows, blur or drop shadows; hairline borders separate panels.
  One accent (`--accent`, verdigris) for the primary action of an area; other buttons are outlines.
  Status is a dot plus a word. Serif (`--font-display`) for page titles only. Sentence case for
  headings and buttons; no ALL-CAPS labels and no emoji in UI text. The logo is `templates/_mark.html`
  (also `static/img/mark.svg` and the PWA icon in `tradingbot/web/pwa.py`).
- Escape anything inserted with `innerHTML` (`escapeHtml`). Prefer `textContent`.
- Accessibility: every control has a `<label for>` or `aria-label`; icon-only buttons get an `aria-label`;
  keep text at 4.5:1 contrast in **both** themes (check with axe-core when changing colors).

---

## 1. Status

_Last updated: 2026-11-30 (restructure: templates, bot runner, broker seam)_

| Area | State |
|---|---|
| Hosting | Render blueprint merged (PR #4). Deploy steps in Action.md A3. |
| Repos | SwingTrader merged into Trading-Bot with full history (branch `claude/eager-hamilton-xmobjb`). SwingTrader can be deleted once the PR is merged. |
| Runs? | ✅ App starts; `/`, `/login`, `/setup`, `/api/status`, `/manifest.json` respond (smoke-tested 2026-11-29). |
| Live trading | ❌ Off on purpose. PAPER mode now trades a simulated portfolio (cash + positions in SQLite) so results are meaningful. |
| Strategy proven? | ❌ Not yet. A backtester now exists (`python -m tradingbot.backtest`); run it on real history before going live. |
| Tests | ✅ 92 pytest tests, including one end-to-end run of the bot loop against a fake Robinhood; CI on every PR. |
| Code shape | ✅ Restructured. Pages are templates + static CSS/JS, routes are Flask Blueprints in `tradingbot/web/`, trading logic is in `tradingbot/`. `Trading_Bot_Dashboard.py` is a ~250-line entry point (was 6,060). |
| Biggest risks | Unproven strategy; Robinhood API is unofficial and can change. All P0 safety items in §4.1 are done. |

---

## 2. Activity log

### 2026-12-03: calmer, less generated look
- New palette (warm neutral paper, verdigris accent, muted status colors) in both themes; all gradients,
  glows, blur, ALL-CAPS labels and decorative emoji removed; rainbow buttons replaced by one solid
  primary plus outline buttons; status as dot + word; serif page titles.
- New logo: a feedback loop around a rising stepped line (`templates/_mark.html`), also the favicon and
  PWA icon. Theme toggle and log out use line icons instead of emoji.
- Checked: axe-core 0 violations on 9 pages × 2 themes; no CSP or console errors; 193 tests pass.

### 2026-12-03: adopt the Wedding repo's standards
- Tooling: `.editorconfig`, ruff (Python), Prettier + ESLint (CSS/JS), `scripts/check.sh|.bat`, CI runs them.
- Strict CSP; 36 inline handlers and 18 inline styles removed (`static/js/actions.js` + CSS classes);
  custom preset names are now escaped.
- Shared site header/nav, skip link, footer, page headers; light + dark themes with a header toggle;
  hashed asset URLs.
- axe-core across 9 pages × 2 themes: 62 violations → 0 (labels, contrast, zoom, heading order).

### 2026-12-02: more strategies (T9)
- `tradingbot/strategy.py`: `PriceStrategy` base (history, WAIT until `lookback`, bounded memory) and
  `RsiStrategy`, `BollingerStrategy`, `SmaCrossStrategy`, `MacdStrategy` beside the unchanged SMA one.
  `make_strategy(settings, stocks)` is used by the live loop, swing mode and the backtester.
- Each strategy explains itself on the dashboard ("Indicator" column, "Buys when RSI < 30 (now 41.2)").
- RSI matches StockCharts' published Wilder RSI(14) example to 0.01. Swing parity (live = backtest,
  day by day) now runs for all five strategies.
- Found while testing: a Bollinger band can be impossible to cross, since the current price is in the
  window and can be at most (n−1)/√n σ from the mean (1.79 for 5 bars). Settings now reject such combos.

### 2026-12-02: one shared theme (U1)
- `static/css/theme.css`, loaded first on every page by `base.html`: color/radius/font tokens and the
  shared reset, body, title, card, button, form and message styles. A script replaced raw colors in the
  page CSS with tokens and removed 173 declarations the theme now provides.
- Intentional look changes, reviewed in before/after screenshots at desktop and phone width:
  Settings title uses the brand gradient (was purple/pink); Journal and Performance use the same
  background, cards and colors as the other pages; title emoji show in color (the gradient used to
  flatten them, and turned 📈/📒 into solid squares); buttons use the page font; secondary buttons
  all have the same border.
- Caught and fixed in review: the password field's focus highlight disappeared (a page rule with equal
  specificity loaded after the theme); the theme's focus rule now wins regardless of order.

### 2026-12-01: daily swing mode (T8, owner's A6 answer)
- New `timeframe` setting: `intraday` (unchanged) or `swing`. Presets don't touch it, so every preset
  runs in either style.
- Swing: the bot decides once per trading day, `swing_decision_lead_minutes` (15) before the session
  close. It seeds the SMA with the previous `swing_sma_days - 1` daily closes (`RobinhoodBroker.daily_bars`)
  and adds today's price, then runs the same `_tick` (decide, risk rules, paper fills, journal,
  notifications) as intraday. Today's partial daily bar is excluded.
- Backtester: `--swing` uses daily bars over 5 years and maps `swing_sma_days`/`swing_buffer` onto the
  replay. A parity test checks the live swing signal equals the backtest signal day by day.
- UI: Settings → Trading Style card; the dashboard says "daily swing · decides at 3:44 PM" or "done".
- Known limits: stop-loss/take-profit are only checked at the daily decision; the daily loss limit
  doesn't apply in swing mode; a restart after the decision can re-run that day's decision (harmless:
  positions already held just HOLD).
- Tests: 125 (11 new). Couldn't run a backtest on real prices (Robinhood and public price sites are
  unreachable from the sandbox): Action.md A17.

### 2026-11-30 (later): notifications (P6)
- `tradingbot/notify.py`: `Notifier` with ntfy, Discord, Telegram and SMTP email channels, set up with
  `NOTIFY_*` env vars (secrets, so not in settings). Sends from a background thread; a failing channel
  is logged (error text only, never the URL/token) and doesn't stop the others. Plain-http URLs refused.
- Events: every paper BUY/SELL, halts (kill switch and daily loss limit), errors (can't start / iteration
  error / loop crash; the same error at most every 30 min), and a daily summary when the market closes.
- Settings page: Notifications card (channel status, 4 toggles, Send test). API: `GET /api/notifications`,
  `POST /api/notifications/test`.
- Checked: 114 tests (14 new, plus the end-to-end loop test now asserts BUY/SELL notifications); real
  HTTPS requests to a local test server for ntfy and Discord; the Settings card in Chromium in both states.

### 2026-11-30: restructure, steps 1–3
Owner asked whether the structure made sense and whether to add Express (as in CSE340). Answer: no
Express. All the logic is Python, so a Node server would mean two runtimes and duplicated auth.
Flask already covers the same ideas: Blueprints = Express routers, Jinja `extends`/`include` = EJS
partials, `before_request`/decorators = middleware.
- **PR #10 (merged):** the 8 pages that were Python strings moved to `templates/`. Each page now
  extends `base.html` and its CSS/JS lives in `static/css/` and `static/js/`. Before/after
  screenshots of all 9 pages were pixel-identical. New `tests/test_pages.py`.
- **PR #11:** `tradingbot/bot.py` (`BotRunner` replaces the `bot_state`/`stop_bot_event` globals
  and `run_trading_bot`), `tradingbot/broker.py` (every robin_stocks read, orders disabled),
  `tradingbot/settings.py` (defaults replace the `Config` class). Also fixed CodeQL findings:
  exception text sent to the browser in 2 routes; the restored session file is now written 0600.
- `tradingbot/presets.py`: presets, a pure `classify()` for regime rules, `MarketRegimeDetector`
  (cached, reads through the broker). **Bug fixed:** applying a preset used to overwrite the whole
  settings file, which reset risk limits to defaults and *cleared a kill-switch halt*. It now merges.
- `tradingbot/rh_session.py`: `RobinhoodSession` (save/restore token, verify, never triggers 2FA).
  Removed dead code (`login_robinhood_with_persistence`, `_load_settings_simple`, the `Config` class).
- **Blueprints + `create_app()`** (`tradingbot/web/`): routes split into `auth`, `connect`, `pages`,
  `api`, `pwa`; shared objects passed in a `Services` container (`S.runner`, `S.store`, ...).
  `Trading_Bot_Dashboard.py` is now a ~250-line entry point (was 6,060). Checked: same 40 routes,
  every GET route returns the same status and body, all 9 pages pixel-identical, cloud start works.

### 2026-11-29 (evening, later): saved session never used; server quit on navigation
Found from the owner's local run log:
- **Saved tokens never logged in.** Restoring `ROBINHOOD_TOKEN` (or the saved session) only wrote
  `~/.tokens/robinhood.pickle`; robin_stocks reads that file only inside `login()`, so every check
  failed with "load_account_profile can only be called when logged in". This was inherited from
  SwingTrader, so the token approach never worked. Now the session is applied to robin_stocks
  directly (`_activate_saved_session`) and verified. The existing session file is tried before
  the env token, so a newer Connect Robinhood session isn't overwritten by an old token.
- **Leaving the dashboard shut the server down.** A `beforeunload` beacon called `/api/shutdown`
  unless the user clicked a plain link, so the Connect Robinhood button, redirects and F5 all killed
  the server (and the bot). Removed from both pages; stop it with Ctrl+C or by closing the window.
- Tests: 71 (5 new), including the real `load_account_profile` login guard after a restore.

### 2026-11-29 (late): fix Robinhood login error `'detail'`
- **Cause:** `robin-stocks==3.0.6` only understood Robinhood's old MFA/SMS challenge responses. The current
  login answers with a device-verification workflow (approve in the app, or an SMS/email code), which
  3.0.6 didn't recognise, so it tried `data['detail']` → `KeyError: 'detail'` before you could tap Yes.
  Affected the dashboard Connect button and `scripts/generate_token.py`.
- Upgraded to `robin-stocks==3.4.0` (handles the workflow; same token file location; every `rh.*` call
  the app uses still exists).
- New `tradingbot/rh_auth.py`: logins run in a background thread; the Connect page polls progress.
  3.4.0 reads SMS/email codes with `input()`, which would hang a web server, so those prompts now show
  a code box on the Connect page instead. 3.4.0's "approve in app" wait has no timeout; ours gives up
  after 3 minutes so you can retry.
- Connect page rewritten around that flow (single Connect button; the code box appears when Robinhood
  sends a code). The SMS endpoints remain as aliases.
- Also fixed: `/api/auth-status` looked for the saved token in `bot_settings.json` (moved to the
  secret store earlier); `/api/refresh` sent raw error text to the browser; the SMS route passed an
  argument 3.4.0 no longer accepts; `generate_token.py` showed the password while typing.
- The app and `generate_token.py` now warn at startup if robin-stocks older than 3.1 is installed.
- Tests: 66 (11 new), including the real 3.4.0 login code run against a fake Robinhood for both the
  SMS-code and app-approval flows; checked the Connect page in a browser end to end.

### 2026-11-29 (night): project cleanup
- Deleted `index.html`, `trader.html`, `strategy.html`: line-for-line copies of the built-in Setup,
  Dashboard and Strategy pages as of Jan 2026, never served and now out of date (still in git history).
- Deleted the empty root `__init__.py` (nothing imported the repo root as a package).
- Moved `generate_token.py` to `scripts/`; updated README, Action.md, `.env.example` and CI.
- README project structure rewritten for the new layout.

### 2026-11-29 (night): paper portfolio, trade journal, performance page
- **Fixed a paper-mode flaw:** paper trades never changed the real holdings the bot read, so it
  logged the same BUY on every check while a stock stayed below its band, and never sold. The bot now
  trades a simulated portfolio (`tradingbot/paper.py`): starting cash = your real cash at first run
  (or `paper_starting_cash`), positions with average cost, realized P/L on each sell. The daily loss
  limit watches paper equity; the PDT guard still uses the real account's equity.
- `tradingbot/storage.py`: SQLite (`bot_data.sqlite3` next to the settings, so on the Render disk)
  for trades with reasons, equity snapshots (at most one a minute), recent prices, paper state.
- SMA warm-up after restarts from saved prices (only if under 20 minutes old).
- `tradingbot/performance.py`: return, realized P/L, win rate, average win/loss, max drawdown,
  daily P/L, per-stock results. The backtester now uses the same drawdown math.
- New pages as real Jinja templates (start of Phase 2): `/journal` (filters, CSV export with
  formula injection guarded) and `/performance` (tiles, SVG equity curve spaced by trading time,
  daily P/L bars, per-stock table, paper reset). Dashboard: Paper Portfolio card, Journal and
  Performance buttons; signal hints follow paper positions.
- Fixed: the dashboard waited for a Robinhood refresh before showing any status; it now shows local
  status immediately. Flask's template folder is pinned to the app's folder.
- 55 tests (13 new), including one run of the real bot loop against a fake Robinhood:
  buy on a dip → sell on a jump → journal, P/L, equity snapshot, saved prices.
- Checked in a headless browser at desktop and phone widths: no page errors, no sideways scrolling.

### 2026-11-29 (evening): Phase 0 safety fixes + first backlog items
New `tradingbot/` package (tested without Flask):
- `market_clock.py`: Eastern-time hours, weekends, NYSE holidays (rule-based), 1 PM early closes,
  next-open time. Fixes trading at the wrong hours on UTC servers (S3, T11).
- `risk.py`: percentage limit offsets (T4), stop-loss/take-profit (T5), PDT guard (T2),
  daily loss limit (S11).
- `engine.py`: `decide()` turns a signal into an order decision. Both the bot and the backtester
  use it. After a stop-loss, no re-entry on that symbol until the next trading day: the backtest
  showed the bot otherwise re-buys a falling stock and gets stopped out repeatedly.
- `strategy.py`: SMA strategy moved out unchanged (plus trigger prices for the UI).
- `backtest.py`: `python -m tradingbot.backtest --csv … | --symbols QQQ --span week`, with
  `--set key=value` overrides (T1).
- `secret_store.py`: token, password hash and session key now live in owner-only `.bot_secrets.json`;
  migrated automatically out of `bot_settings.json` (S4, S6).
- `web_security.py`: login rate limit (S7), cross-site request check (S8).

Dashboard app:
- Cloud deploy without a password is locked: every page asks you to set `DASHBOARD_PASSWORD` (S1).
- `/api/shutdown` needs login and is off in the cloud (S2). Secure cookies in the cloud (S9).
  Local mode listens on this computer only unless `HOST=0.0.0.0` (S10).
- Kill switch + Resume; a halt survives restarts and blocks `AUTO_START_BOT` (S11).
- Found and fixed: settings API leaked and accepted secrets (S15), credential setup could be
  abused to inject a dashboard password (S16), cloud deploys always redirected to `/setup` (S17),
  fractional shares displayed as 0.
- UI: PAPER badge, market line (open/closed, reason, next window), PDT counter, last bot check,
  halted banner, per-stock "Buys below $X / Sells above $Y" hints, Risk Management settings card.
- Tooling: 42 pytest tests, GitHub Actions workflow, `.env.example`, `tzdata` (needed on Windows).
- Verified in a headless browser: login, dashboard, kill switch → HALTED → resume, settings save.

### 2026-11-29 (later): switch hosting to Render
- Added `render.yaml` (Blueprint): Python web service, `python Trading_Bot_Dashboard.py`, Starter plan,
  1 GB disk at `/var/data`, health check `/healthz`, secrets prompted at creation, auto-generated
  `FLASK_SECRET_KEY`.
- New env vars: `SETTINGS_FILE` (puts settings on the disk) and `AUTO_START_BOT` (starts the trading
  loop on boot; before this, every restart or deploy left the bot stopped until you clicked Start).
- New `/healthz` endpoint (no auth, no account data). Start logic moved into `start_bot_thread()`,
  which now does its running check and set under one lock.
- `generate_token.py`, README, and Action.md A3 now describe Render instead of Railway.
- Couldn't reach render.com from this container, so the Render facts (free-tier sleeping, disk on paid
  plans only, `PYTHON_VERSION`, Blueprint fields) come from Claude's own knowledge. Confirm the plan
  and price in Render's dashboard before creating it.
- Tested locally: boots with `AUTO_START_BOT`, `/healthz` returns `{"status": "ok"}`, settings
  directory is created at the `SETTINGS_FILE` path.

### 2026-11-29 (later): CodeQL fixes on PR #4
- CodeQL flagged 5 alerts in the merged cloud code. Fixed all of them:
  - Dashboard password now uses werkzeug's salted `scrypt` hash (was unsalted SHA-256). Old SHA-256
    hashes are rejected with a log message explaining how to reset (see Action.md A9).
    The plain-text `DASHBOARD_PASSWORD` env var still works, now compared in constant time.
  - The three Robinhood auth endpoints no longer return raw exception text to the browser; details
    go to the server log only.
- **Found and fixed an auth bypass CodeQL missed:** `/api/setup-password` and `/api/skip-password`
  worked even when a password was already set, so anyone could POST to either and get logged in.
  Both now return 403 unless no password exists (setup also works when you're logged in, to change
  it). Skipping is refused in cloud mode.
- Verified with Flask's test client: the bypasses return 403, logged-out API calls return 401,
  right and wrong passwords behave correctly, and legacy hashes fail closed.

### 2026-11-29
- **Merged SwingTrader → Trading-Bot.** SwingTrader's `TradingBot_Cloud.py` was a strict superset of
  `Trading_Bot_Dashboard.py` (forked 2025-12-21; the dashboard file had no changes after that), so it
  now *is* `Trading_Bot_Dashboard.py`. Local mode still works (browser auto-open when `PORT` is unset);
  cloud mode activates when `PORT` is set. Added `generate_token.py`; took SwingTrader's pinned
  `requirements.txt`. Both histories are preserved in git.
- Kept `index.html`, `trader.html`, `strategy.html` (Jan 2026 visual pages). They are **standalone
  previews, not served by Flask**. They become real templates in migration Phase 2.
- Smoke-tested the merged app in a clean virtualenv.
- Audited the code and wrote this file + Action.md.

---

## 3. Plan

### 3.1 Is the restructure worth it?

**Yes, but do it in phases rather than as a big-bang rewrite.** The reasons are concrete:

1. **You can't test it.** Strategy, broker calls, threads, and HTML are tangled in one module, so a
   change to the settings page can break the trading loop and nothing would catch it.
2. **Backtesting and paper trading need a broker seam.** Both need the strategy to call a broker
   *interface* (real Robinhood vs. simulated) instead of `rh.*` directly. That seam is the core of the
   restructure.
3. **The UI is stuck.** HTML inside Python strings means no editor highlighting, no shared layout, and
   copy-pasted CSS across 8 pages. Flask templates + static files fix that for free.
4. **It's small enough to finish.** The real logic (strategy, loop, presets, auth, broker) is about
   1,500 lines. The rest is markup that moves mechanically.

### 3.2 Target structure

A standard Flask "application factory" layout. Each folder has one job:

```
Trading-Bot/
├── tradingbot/              # (named tradingbot/, not app/: app is the Flask object's name)
│   ├── __init__.py            # create_app(): wires config, blueprints, background engine
│   ├── config.py              # Settings dataclass: defaults ← bot_settings.json ← env vars
│   ├── auth/
│   │   ├── routes.py          # /login, /logout, /setup-password
│   │   └── security.py        # password hashing (werkzeug/argon2), CSRF, rate limiting
│   ├── broker/
│   │   ├── base.py            # Broker interface: quote(), positions(), cash(), place_order()
│   │   ├── robinhood.py       # robin_stocks implementation + session/token/2FA handling
│   │   └── paper.py           # simulated fills against real quotes (paper trading + tests)
│   ├── strategy/
│   │   ├── base.py            # Strategy interface: on_bar(symbol, bar) -> Signal
│   │   ├── sma_reversion.py   # today's strategy, unchanged behavior
│   │   ├── presets.py         # the 6 market presets
│   │   └── market_regime.py   # detect_market_condition()
│   ├── engine/
│   │   ├── runner.py          # the trading loop thread (start/stop/status)
│   │   ├── risk.py            # position sizing, stop-loss, daily loss cap, PDT guard
│   │   └── market_clock.py    # US/Eastern hours, weekends, NYSE holidays, half days
│   ├── backtest/
│   │   ├── data.py            # historical bars (Robinhood historicals / CSV cache)
│   │   └── run.py             # replay strategy through PaperBroker → metrics
│   ├── storage/
│   │   └── db.py              # SQLite: trades, equity snapshots, signals, audit log
│   └── web/
│       ├── pages.py           # HTML routes (dashboard, settings, strategy, setup)
│       ├── api.py             # JSON routes (/api/*)
│       ├── templates/         # base.html + one template per page (Jinja2)
│       └── static/            # css/, js/, icons/, manifest.json, sw.js
├── scripts/
│   └── generate_token.py
├── tests/                     # pytest: strategy, risk, market clock, API auth
├── data/                      # runtime files: settings, db, token cache (gitignored)
├── run.py                     # entry point (replaces Trading_Bot_Dashboard.py)
├── run_dashboard.bat
├── .env.example
├── requirements.txt           # + requirements-dev.txt (pytest, ruff)
├── Procfile                   # web: gunicorn "app:create_app()" (cloud)
├── README.md
├── Claude.md
└── Action.md
```

**Why this shape:** `broker/` and `strategy/` know nothing about Flask, so they can be unit-tested and
backtested on their own. `engine/` is the only thing that combines them. `web/` is display and control
only.

### 3.3 Migration phases (the app works at the end of every phase)

| Phase | Work | Effort | Result |
|---|---|---|---|
| **0. Safety fixes** ✅ | P0 items in §4.1 inside the current file | M | Safe to leave running in the cloud |
| **1. Skeleton + config** ✅ (`tradingbot/web/create_app()`, `tradingbot/settings.py`; kept the entry-point name so Render/.bat don't change) | Create `tradingbot/`, `create_app()`, move config/settings loading, `data/` folder, `.env.example` | M | New entry point `run.py`; old file becomes a shim |
| **2. Templates out** ✅ (PR #10) | Move every `*_HTML` string to `templates/`, shared `base.html`, CSS/JS to `static/`; fold in the 3 Jan preview pages | M | Same pages, ~50% less Python |
| **3. Broker seam** ◐ (`tradingbot/broker.py` reads, `rh_session.py` login state; no second broker yet) | `Broker` interface; move all `rh.*` calls into `broker/robinhood.py`; add `PaperBroker` | L | Paper trading mode that actually simulates fills |
| **4. Strategy + engine** ✅ (strategy, clock, risk, engine, loop, presets, regime detection) | Split strategy, presets, regime detection, loop, market clock, risk | L | Unit tests for the trading brain |
| **5. Storage** ✅ (`tradingbot/storage.py`) | SQLite for trades/equity/signals; history survives restarts | M | Real P/L charts, trade journal |
| **6. Backtester** ◐ (CLI done, page not yet) | Replay historical bars through strategy + PaperBroker; metrics page | L | Answers "does this strategy make money?" |
| **7. Live trading gate** | Live orders behind explicit opt-in + risk limits + kill switch | M | Real trading, safely |

Phases 0–2 are mechanical and low-risk. Phases 3–6 are where the project gains real capability.

---

## 4. Ideas backlog

### 4.1 🔒 Security & safety (do these first)

| # | Pri | Effort | Idea | Why |
|---|---|---|---|---|
| S1 | ✅ | S | **Done 2026-11-29:** **Require a dashboard password in cloud mode.** Refuse to start (or lock to `/setup-password`) when `PORT` is set and no password exists. | `require_auth` currently lets *everything* through when no password is set. A public Railway URL becomes an open portfolio viewer and bot controller. |
| S2 | ✅ | S | **Done 2026-11-29:** **Protect `/api/shutdown`** with auth; in cloud mode, disable it. | Anyone who can reach the server can kill it. |
| S3 | ✅ | S | **Done 2026-11-29:** **Fix market hours for timezones.** Use `zoneinfo("America/New_York")`, skip weekends. | Uses server local time; cloud hosts (Render) run UTC, so the bot "opens" at 5:30 AM ET. No weekend check exists. |
| S4 | ✅ | S | **Done 2026-11-29:** **Stop storing the Robinhood token in `bot_settings.json`.** Keep it in env var / a gitignored `data/` file, and gitignore `bot_settings.json` (ship `bot_settings.example.json`). | The token grants brokerage access; settings files get committed, copied, and shared. `bot_settings.json` is currently tracked in git. |
| S0 | ✅ | S | **Done 2026-11-29:** closed the auth bypass in `/api/setup-password` and `/api/skip-password`. | Anyone could reset the password or mark themselves logged in. |
| S5 | ✅ | S | **Done 2026-11-29: proper password hashing**: `werkzeug.security.generate_password_hash` (salted, slow). Constant-time compare. | Unsalted SHA-256 is crackable in seconds with a GPU. |
| S6 | ✅ | S | **Done 2026-11-29:** **Stable `FLASK_SECRET_KEY`**: require it in cloud mode or persist a generated one in `data/`. | It's random per boot, so every redeploy logs everyone out. |
| S7 | ✅ | S | **Done 2026-11-29:** **Rate-limit `/api/login`** and the Robinhood auth endpoints (e.g. Flask-Limiter). | Unlimited password guessing today. |
| S8 | ✅ | S | **Done 2026-11-29:** **CSRF protection** on POST routes (Flask-WTF or a same-site token). | Start/stop/apply-strategy are cookie-authenticated POSTs. |
| S9 | ✅ | S | **Done 2026-11-29:** **Secure cookies** in cloud: `SESSION_COOKIE_SECURE`, `HTTPONLY`, `SAMESITE=Lax`. | Standard hardening. |
| S10 | ✅ | S | **Done 2026-11-29:** **Bind to `127.0.0.1` in local mode.** | Binds `0.0.0.0`, so anyone on your Wi-Fi can open the dashboard. |
| S11 | ✅ | M | **Done 2026-11-29:** **Kill switch + daily loss limit**: one button that cancels open orders, stops the bot, and logs why; auto-trip at −X% day. | Must exist before live trading. |
| S12 | 🟠 | M | **Audit log** of every setting change, start/stop, and order (who, when, from what IP). | Needed to debug "why did it buy that?" |
| S13 | 🟡 | S | **Dependency pinning + `pip-audit`** in CI. | Flask 3.0.0 / dotenv 1.0.0 are aging pins. |
| S15 | ✅ | S | **Done 2026-11-29:** settings API no longer sends the Robinhood token or password hash to the browser, and no longer accepts them (or bot-managed state) from it. Saves now merge instead of replacing the file. | `POST /api/settings` could plant a pickled token that the app loads on restart, which is code execution. Saving settings also used to wipe the stored token and password. |
| S16 | ✅ | S | **Done 2026-11-29:** credential setup locked. After first run only a logged-in user can change Robinhood credentials; disabled in cloud; line breaks rejected; `.env` written quoted with owner-only permissions; `$` no longer expanded. | Anyone could overwrite `.env` and inject `DASHBOARD_PASSWORD=...` to log in. |
| S17 | ✅ | S | **Done 2026-11-29:** cloud credential detection. Credentials from environment variables count, so `/` no longer bounces cloud users to the setup page. | Every cloud deploy redirected to `/setup`. |
| S14 | 🟡 | M | **Optional TOTP 2FA** for the dashboard itself. | Brokerage control deserves more than a password. |

### 4.2 📈 Trading engine & strategy

| # | Pri | Effort | Idea | Why |
|---|---|---|---|---|
| T1 | ◐ | L | **Partly done 2026-11-29** (CLI backtester done; Sharpe and walk-forward not yet.) **Backtester** (Phase 6): replay historical bars, report return, max drawdown, win rate, Sharpe, trades/day vs. buy-and-hold SPY. | Nothing currently shows the strategy works. This is the single most important feature. |
| T2 | ✅ | M | **Done 2026-11-29:** **Pattern Day Trader guard.** Count day trades over rolling 5 sessions; block the 4th if equity < $25k. | A 6-minute mean-reversion strategy will trip PDT almost immediately and can restrict the account for 90 days. |
| T3 | ✅ | M | **Done 2026-11-29:** paper portfolio (`tradingbot/paper.py`) with simulated cash/positions saved in SQLite; the bot trades it in PAPER mode. **Real paper trading** via `PaperBroker`: simulated cash, positions, fills, slippage. | Today "paper" just means "logged a line". You can't see what P/L would have been. |
| T4 | ✅ | S | **Done 2026-11-29:** **Percentage-based limit offsets** instead of a fixed ±$0.10. | $0.10 is 0.01% on QQQ but 1%+ on a $10 stock. |
| T5 | ✅ | M | **Done 2026-11-29:** **Stop-loss and take-profit per position** (fixed %, ATR-based, or trailing). | No exit except "price went above SMA". A falling stock is held indefinitely. |
| T6 | ✅ | M | **Done 2026-11-29:** recent prices saved; SMA warms up from them after a restart if under 20 minutes old. **Persist price history** (or warm up from Robinhood historicals on start). | SMA history lives in memory, so every restart means ~6 minutes of `WAIT`. |
| T7 | 🟠 | M | **Order lifecycle tracking**: pending → filled/partial/cancelled; cancel stale limits at close. | Needed for live trading; currently fire-and-forget. |
| T8 | ✅ | M | **Done 2026-12-01:** `timeframe: swing` setting (any preset), one decision a day before the close, SMA over daily closes, `backtest --swing`. **Real swing mode.** Daily bars, multi-day holds, signals once per day near close. Pick: rename the project or add the mode. | The repo was called SwingTrader but trades on 6-minute windows. Swing timeframes also avoid PDT. |
| T9 | ✅ | M | **Done 2026-12-02:** RSI, Bollinger, SMA crossover, MACD next to SMA; `strategy` setting; same factory for bot, swing and backtest. **Strategy plug-ins**: RSI reversion, MACD trend, Bollinger bands, dual-SMA crossover, DCA. Same interface, selectable per preset. | Presets today only tune one strategy's knobs. |
| T10 | 🟡 | S | **Scale in/out** instead of all-in/all-out (currently buys only when holding 0 and sells the whole position). | Smoother risk. |
| T11 | ✅ | S | **Done 2026-11-29:** **NYSE holiday + half-day calendar** (`pandas_market_calendars` or `exchange_calendars`). | Avoids running on Thanksgiving, closing early on half days. |
| T12 | 🟡 | M | **Walk-forward / parameter sweep** in the backtester, with an overfitting warning. | Stops "best preset" being fitted to noise. |
| T13 | ⚪ | L | **Options strategies** (covered calls, cash-secured puts). The app already *reads* options. | Natural next step for a Robinhood audience. |
| T14 | ⚪ | M | **Fractional shares / dollar-based orders.** | `min_shares_to_buy` blocks expensive stocks on small accounts. |

### 4.3 🖥️ Pages & features

| # | Pri | Effort | Page / feature | What it shows |
|---|---|---|---|---|
| P1 | ✅ | M | **Done 2026-11-29:** `/journal` with filters, reasons, P/L, CSV export (formula-safe). Holding time not shown yet. **Trade journal** | Every trade with entry/exit, P/L, holding time, *why* (signal values at that moment). Filter and CSV export. |
| P2 | ◐ | M | **Partly done 2026-11-29** (equity curve, daily P/L bars, win rate, drawdown, per-stock table; no SPY benchmark or calendar heatmap yet.) **Performance page** | Equity curve, daily P/L calendar heatmap, drawdown chart, bot vs. SPY benchmark. |
| P3 | 🟠 | L | **Backtest lab** | Pick symbols, dates, strategy, preset → run → charts + metrics; "apply these settings" button. |
| P4 | 🟠 | M | **Per-symbol detail** | Price chart with SMA band, buy/sell markers, current signal and distance to trigger. |
| P5 | ◐ | S | **Partly done 2026-11-29** (`/healthz`, market status line and last-check time on the dashboard; no token-expiry view yet.) **Health / status page** | Robinhood session age and expiry, last loop tick, last error, market open/closed, next open. Doubles as an uptime-monitor endpoint (`/healthz`). |
| P6 | ✅ | M | **Done 2026-11-30:** ntfy / Discord / Telegram / email; trades, halts, errors (deduplicated), daily summary; per-event toggles + test button. Token-expiry alert not yet (needs a way to know expiry). **Notifications** | Email / Telegram / Discord / web push on trades, errors, token expiring, daily summary. |
| P7 | 🟡 | S | **Watchlist manager** | Add/remove tickers with validation (ticker exists, tradable, price, avg volume). |
| P8 | 🟡 | M | **Onboarding wizard** | One flow: credentials → 2FA → dashboard password → pick preset → paper mode on. Replaces today's 4 separate setup pages. |
| P9 | 🟡 | S | **Activity/audit page** | The audit log from S12, human-readable. |
| P10 | ⚪ | M | **Strategy compare** | Run 2–3 presets side by side in paper mode for a week. |
| P11 | ⚪ | M | **Multi-account / profiles** | Separate settings and paper wallets per profile. |

### 4.4 🎨 UI / UX upgrades

| # | Pri | Effort | Idea |
|---|---|---|---|
| U1 | ✅ | M | **Done 2026-12-02:** `static/css/theme.css` (tokens + shared components) on every page; page CSS holds only page-specific rules. **One shared layout** (`base.html`): nav bar, theme, footer. Pages currently each carry their own copy-pasted CSS. |
| U2 | ✅ | S | **Done 2026-11-29:** **Always-visible mode badge**: `PAPER` (blue) / `LIVE` (red) / `STOPPED` (grey) in the header. The single most important thing to know at a glance. |
| U3 | ◐ | S | **Partly done 2026-11-29** (Confirmation on kill switch and resume; not yet on presets.) **Confirmations for risky actions**: start live, apply preset, kill switch. Show a diff of what changes. |
| U4 | ✅ | S | **Done 2026-11-29:** **Explain the signal**: "BUY triggers if QQQ < $481.20 (−0.4% from SMA)". Today ratios like `0.9987` mean little to most users. |
| U5 | 🟡 | M | **Real charts** (lightweight-charts or Chart.js): sparklines in the holdings table, full chart on symbol pages. |
| U6 | 🟡 | S | **Light/dark theme** that follows the OS, with a toggle. |
| U7 | 🟡 | S | **Mobile-first tables**: holdings collapse to cards on phones. Matters because the PWA is installable. |
| U8 | ◐ | S | **Partly done 2026-11-29** (Market-closed state with next open time; loading skeletons not yet.) **Empty/loading/error states** everywhere: skeleton loaders, "market closed, next open Mon 9:30 ET", "not connected to Robinhood → Connect". |
| U9 | 🟡 | S | **Replace polling** with Server-Sent Events for live status. Quicker updates, fewer Robinhood calls. |
| U10 | ◐ | S | **Partly done 2026-11-29** (Risk settings have plain-language help and range checks; older fields unchanged.) **Plain-language settings** with tooltips and sensible bounds (e.g. buffer 0.1–5%), plus a "reset to preset" button. |
| U11 | ⚪ | S | **Accessibility pass**: colour isn't the only buy/sell cue, keyboard nav, contrast. |

### 4.5 🧭 Product & marketing pivots

If this ever goes beyond personal use, these are the strategic choices. They're listed with trade-offs, not as recommendations to do all of them.

| # | Pivot | Upside | Watch out for |
|---|---|---|---|
| M1 | **Swap or add brokers: Alpaca first** (official API, free paper trading, no 2FA dance), then IBKR/Tradier/Schwab. | `robin_stocks` is unofficial and can break any time Robinhood changes its API. Alpaca has a real sandbox. The broker seam (Phase 3) makes this cheap. | Lose the "for Robinhood users" angle unless both are kept. |
| M2 | **"Paper-trading coach" positioning.** Learn algo trading with zero risk: every trade explained, backtests, lessons. | Huge beginner audience; no regulatory weight of handling real money; very shareable. | Needs an education layer (tooltips, glossary, lesson cards). |
| M3 | **Self-hosted, privacy-first** ("your keys never leave your machine"). One-click deploy buttons (Railway / Render / Docker). | Trust is the #1 objection to trading bots. Open source + self-hosted answers it. | Support burden for deploy issues. Needs good docs. |
| M4 | **Strategy marketplace / community presets.** Users share presets with their backtest results attached. | Network effect, content engine. | Survivorship-bias hype; requires moderation and disclaimers. |
| M5 | **Signals-only mode / alerts product.** Bot never trades; it notifies "QQQ hit your buy zone". | Far lower risk and regulatory exposure. Works with any broker. | Less "magic". |
| M6 | **Robinhood options-income niche** (covered calls / wheel automation + tracking). | Under-served, vocal audience, the app already reads options. | Options assignment edge cases; higher stakes. |

**Legal note for any public/paid version:** running other people's money or selling trade signals can
fall under investment-adviser rules, and automating Robinhood may conflict with its terms. Have a
lawyer review before charging anyone. At minimum, show prominent "not financial advice / use at your
own risk" disclaimers.

### 4.6 🧩 Common user struggles → solutions

| Struggle | Solution in this project |
|---|---|
| "2FA prompts every time / bot logged out overnight" | Token persistence (exists), plus **P5 health page** showing token age and expiry, and **P6** "token expires in 2 days" alert. |
| "Is the bot actually doing anything?" | **U2 mode badge**, last-tick heartbeat, **P1 journal** with "why" for every decision, "no trades today because…" summary. |
| "Cloud app sleeps / restarts and loses state" | **Phase 5 SQLite** persistence, **T6** history warm-up, `/healthz` for an uptime pinger, stable secret key (S6). |
| "It traded at weird hours" | **S3** timezone fix + **T11** holiday calendar; show "Market: CLOSED · opens Mon 9:30 ET". |
| "My account got PDT-restricted" | **T2** PDT guard + day-trade counter on the dashboard. |
| "I don't understand the settings" | **U10** plain-language settings, **U4** signal explanations, presets as the default path. |
| "I lost money and don't know why" | **P1 journal** + **P2 performance** + **T1 backtest** before going live; **S11** daily loss limit. |
| "Setup is confusing (.env, tokens, Render env vars)" | **P8 onboarding wizard**, `.env.example`, **M3** one-click deploy, troubleshooting section in README. |
| "Afraid it'll go rogue with real money" | Paper mode by default, explicit live opt-in, per-trade and per-day caps, kill switch, LIVE badge. |
| "Windows install pain" | Keep `run_dashboard.bat`; later a PyInstaller `.exe` or Docker image. |

### 4.7 🛠️ Developer experience

| # | Pri | Effort | Idea |
|---|---|---|---|
| D1 | ✅ | S | **Done 2026-11-29:** `pytest` suite starting with strategy, market clock, risk, and auth-required routes. |
| D2 | ◐ | S | **Partly done 2026-11-29** (Tests run on every PR; no linter yet.) GitHub Actions: ruff lint + tests on every PR. |
| D3 | 🟡 | S | Replace `print` with `logging` (levels, rotating file in `data/`, JSON in cloud). |
| D4 | 🟡 | S | `Procfile` + `gunicorn` for cloud (Flask's dev server isn't meant for production). |
| D5 | ✅ | S | **Done 2026-11-29:** `.env.example` documenting every env var: `ROBINHOOD_USERNAME`, `ROBINHOOD_PASSWORD`, `ROBINHOOD_TOKEN`, `ROBINHOOD_MFA_CODE`, `DASHBOARD_PASSWORD`, `FLASK_SECRET_KEY`, `PORT`. |
| D6 | ⚪ | M | Dockerfile for one-command self-hosting. |

---

## 5. Requests

Open questions for the owner. The full checklist is in [Action.md](Action.md).

1. Backtest on real Robinhood history (Action.md A10), and let the paper portfolio run for a week.
   Those two numbers decide whether the strategy is worth keeping, tuning, or replacing (T8/T9).
2. Project direction: personal tool only (the repo description suggests so) or for others (§4.5)?
3. Proposed next: **P6 notifications** (trade/halt/daily summary), then **Phase 2** (move the
   remaining pages to templates), then **T9 strategy plug-ins**. OK, or something else first?
