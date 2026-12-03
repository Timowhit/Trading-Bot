# Action.md — Needs Your Input

Things only **you** can do or decide. Claude is blocked on, or the project depends on, each item here.
Claude's status, plans, and ideas live in [Claude.md](Claude.md).

**How to use:** tick the box when done, or write your answer under **Answer:**. Claude moves finished
items to the archive at the bottom.

**Urgency key:** 🔴 blocking · 🟠 needed soon · 🟡 when convenient

---

## Open

### A16 🟡 Pick a notification channel and send a test
- [ ] Easiest: install the **ntfy** app on your phone, subscribe to a long random topic name, and set
      `NOTIFY_NTFY_TOPIC` to the same name in `.env` (locally) or the Render environment. Restart, then
      Settings → Notifications → **Send test notification**.
- [ ] Discord, Telegram and email work too; steps are in README → Notifications and `.env.example`.
- **Why:** Claude can't reach ntfy/Discord/Telegram/email from its sandbox, so the real delivery has
      only been tested against a local server. The test button confirms it end to end.
- **Answer:** which channel(s) do you use? →

### A14 🟠 Review and merge PR #14
- [O] PR #10–#13 merged (restructure, notifications, daily swing mode).
- [ ] PR #14 now holds four pieces, one commit each: shared theme, more strategies, the Wedding-repo
      standards (tooling + strict CSP), and the new layout with light/dark mode. Mark it ready, then merge.
- [ ] After merging, open the app once and click through each page, including the 🌓 theme toggle in the
      header and Connect Robinhood with your real account (Claude can't test against real Robinhood).
- **Answer (optional):** what next? Suggestions: D4 gunicorn for Render; P3 a Backtest page in the dashboard. →

### A18 🟡 Install the dev tools once (only if you edit code yourself)
- [ ] `pip install -r requirements-dev.txt` and `npm install` (needs Node 20+). Then `scripts\check.bat`
      before committing. Running the bot doesn't need either.

### A17 🔴 Backtest swing mode on real prices before relying on it
- [ ] On your computer (needs your saved Robinhood login):
      `python -m tradingbot.backtest --symbols QQQ SPY VOO --swing`
      then try a slower and a faster setting, e.g. `--set swing_sma_days=50 --set swing_buffer=0.05`
      and `--set swing_sma_days=10 --set swing_buffer=0.02`.
- [ ] Also compare strategies on the same symbols: add `--set strategy=rsi`, `--set strategy=bollinger`,
      `--set strategy=sma_cross` and `--set strategy=macd` to the first command.
- [ ] Compare "Strategy return" with "Buy & hold". Paste the three reports under **Answer** and Claude
      will suggest settings (or say the strategy isn't worth it on these symbols).
- **Why:** Claude can't reach Robinhood or public price data from its sandbox, so swing mode has only
      been tested on synthetic prices.
- **Answer:** →

### A15 🟡 CodeQL "clear-text storage" alert on the Robinhood session file
- [ ] Decide: dismiss this alert as "won't fix" in GitHub → Security → Code scanning, or ask Claude to
      stop writing `~/.tokens/robinhood.pickle` and keep the session only in memory (the session is
      already applied to robin_stocks directly; the file is only a fallback).
- **Why:** robin_stocks reads that file in a fixed plain format, so it can't be encrypted. It is now
      owner-only (0600). Claude can't read or dismiss code-scanning alerts with its access.
- **Answer:** →

---

## Archive (done)

### A1 🔴 Review and merge the merge PR
- [O] Review the PR for branch `claude/eager-hamilton-xmobjb` and merge it into the default branch.
- **Why:** Everything below builds on it, and SwingTrader shouldn't be deleted until it's merged.
_Done: PR #4 merged 2026-11-29._

### A4 🟠 Approve the roadmap
- [O] Approve Phase 0 (safety fixes, Claude.md §4.1 S1–S6) as the next piece of work.
- [O] Approve the restructure (Claude.md §3) to follow: Phase 1–2 first, then reassess.
- **Answer:** →
_Done: approved 2026-11-29 ("Yes please work on it"). Phase 0 complete._

### A7 🟡 `bot_settings.json` in git
- **Question:** OK to stop tracking `bot_settings.json` (add it to `.gitignore`, ship
  `bot_settings.example.json` instead)?
- **Why:** The app writes the Robinhood session token and password hash into it, so it shouldn't
  be committed.
- **Heads-up:** When you `git pull` that change, git deletes your local copy. Back it up first, or
  Claude can make the app copy the example file on first run.
- **Answer:** →
_Resolved differently, 2026-11-29: secrets moved to `.bot_secrets.json` (gitignored), so `bot_settings.json` can stay tracked and holds nothing sensitive. Nothing to do._

### A2 🔴 Delete the SwingTrader repo (after A1)
- [O] Confirm the merged default branch contains `scripts/generate_token.py` and the cloud version of
      `Trading_Bot_Dashboard.py` (look for `IS_CLOUD`, `/auth-robinhood`, `/login`).
- [O] Delete `timowhit/swingtrader` on GitHub (Settings → Danger Zone), or archive it if you'd rather keep a read-only copy.
- **Why:** All of SwingTrader's commits now live in Trading-Bot's history, so nothing is lost.

### A3 🔴 Move hosting from Railway to Render
- [O] Merge PR #4 first (done). `render.yaml` deploys from the `Stock_market` branch.
- [O] Render dashboard → **New → Blueprint** → pick `Trading-Bot`. Check the plan and price Render
      shows before confirming. The blueprint asks for **Starter** (paid) + a 1 GB disk; see
      README "Cloud Deployment" for why the free plan doesn't suit a trading bot.
- [O] Enter `DASHBOARD_PASSWORD`, `ROBINHOOD_USERNAME` and `ROBINHOOD_PASSWORD` when Render asks.
      Leave `ROBINHOOD_TOKEN` empty (only needed without a disk; see README).
- [O] Open the Render URL, log in, click **Connect Robinhood** and approve on your phone. Check that
      the dashboard then loads your Robinhood data.
- [O] Then delete the Railway project, so two copies of the bot aren't running against one account.
- **Why:** You chose Render. Railway's deploy also points at SwingTrader, which you're deleting.
- **Answer:** Starter (paid, always on) or free (sleeps)? → I am running free until proven to do well

### A5 🟠 Project direction
- **Question:** Personal tool only, or something others will use, maybe paid? This decides how much
  goes into onboarding, multi-broker support (Alpaca), and legal/disclaimer work (Claude.md §4.5).
- **Answer:** → This is for personal use but I want it to reach a level of compliance for app distribution sales or commission on profit.

### A6 🟠 Strategy timeframe
- **Question:** The current strategy reacts to ~6 minutes of price movement (intraday). Under $25k
  equity it would hit the Pattern Day Trader limit fast. A PDT guard is now built in (on by default),
  so (a) is covered. Still open: also add a true daily "swing" mode? Pick one:
  - (a) intraday only, with the PDT guard (current state),
  - (b) add a daily "swing" mode,
  - (c) both, selectable per preset.
  The backtest in A10 with `--interval day --span year` gives a first look at (b).
- **Answer:** → Yes, it should have as many possibilities as we can reliably make.
- **Done 2026-12-01:** (c). Settings → Trading Style picks intraday or daily swing for any preset (PR #13).

### A8 🟡 Rotate the Robinhood token (precaution)
- [O] If the SwingTrader app ever ran in the cloud with the token saved in `bot_settings.json`, or if
      that file was ever shared, log out all sessions in Robinhood (Account → Security → Devices),
      then run `python scripts/generate_token.py` locally for a fresh token.
- **Why:** That file stores the token as plain base64, which is not encryption.

### A9 🟡 Re-set your dashboard password if you set one before (only if it applies)
- [O] If you ever set a dashboard password through the web page (not the `DASHBOARD_PASSWORD` env
      var), it was stored in an old, weak format that is no longer accepted. Login will fail. To fix,
      either set `DASHBOARD_PASSWORD`, or delete the `dashboard_password_hash` line from
      `.bot_secrets.json` (it moves there from `bot_settings.json` automatically) and set a new
      password at `/setup-password`.
- **Why:** PR #4 switched to salted password hashing (CodeQL security alert).

### A10 🔴 Backtest the strategy on real history before any live trading
- [O] On your computer (logged in to Robinhood once via the app or `scripts/generate_token.py`):
      `pip install -r requirements.txt` then
      `python -m tradingbot.backtest --symbols QQQ SPY --interval 5minute --span week`
- [O] Try a few settings, e.g. `--set trading_buffer=0.005 --set stop_loss_pct=0.03`, and
      `--interval day --span year` for a swing-style view.
- **Why:** On test data the strategy lost money in a steady decline (it buys dips that keep dipping).
  Real history is the only way to know whether it's worth keeping.
- **Answer:** paste the output here →

### A11 🔴 Reinstall requirements after pulling (fixes the `'detail'` login error)
- [O] After pulling the latest `Stock_market`, run `pip install -r requirements.txt`.
- **Why:** `robin-stocks` must be 3.4.0. Older versions fail Robinhood's login with `'detail'`
  (the app and `scripts/generate_token.py` now warn about this at startup). The market clock also needs
  the `tzdata` package on Windows. On Render, the next deploy installs both automatically.
- **Also new:** the local dashboard now listens on this computer only. To use it from your phone on
  the same Wi-Fi, set `HOST=0.0.0.0` in `.env` (and set a dashboard password first).

### A12 🟡 Check your Render settings after this update
- [O] Nothing to change if you followed A3. The token and password hash now live in
      `/var/data/.bot_secrets.json` on the disk and move there automatically on first start.
- [O] Open the dashboard once and check that the market line shows the correct status in Eastern time.

### A13 🟡 Let the paper portfolio run, then check the Performance page
- [O] After merging, start the bot (or let `AUTO_START_BOT` do it on Render). The paper portfolio
      starts with your real cash balance. To pick an amount, set `"paper_starting_cash": 10000` in
      `bot_settings.json` first, or use **Reset paper portfolio** on the Performance page.
- [O] After a week, look at `/performance` and `/journal`. Together with the backtest (A10), that
      shows whether the strategy is worth keeping.
- **Note:** trades logged before this update were never real positions, so the journal starts fresh.
