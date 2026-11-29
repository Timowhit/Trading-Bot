# Action.md — Needs Your Input

Things only **you** can do or decide. Claude is blocked on, or the project depends on, each item here.
Claude's status, plans, and ideas live in [Claude.md](Claude.md).

**How to use:** tick the box when done, or write your answer under **Answer:**. Claude moves finished
items to the archive at the bottom.

**Urgency key:** 🔴 blocking · 🟠 needed soon · 🟡 when convenient

---

## Open

### A1 🔴 Review and merge the merge PR
- [ ] Review the PR for branch `claude/eager-hamilton-xmobjb` and merge it into the default branch.
- **Why:** Everything below builds on it, and SwingTrader shouldn't be deleted until it's merged.

### A2 🔴 Delete the SwingTrader repo (after A1)
- [ ] Confirm the merged default branch contains `generate_token.py` and the cloud version of
      `Trading_Bot_Dashboard.py` (look for `IS_CLOUD`, `/auth-robinhood`, `/login`).
- [ ] Delete `timowhit/swingtrader` on GitHub (Settings → Danger Zone), or archive it if you'd rather keep a read-only copy.
- **Why:** All of SwingTrader's commits now live in Trading-Bot's history, so nothing is lost.

### A3 🔴 Move hosting from Railway to Render
- [ ] Merge PR #4 first. `render.yaml` deploys from the `Stock_market` branch.
- [ ] On your computer: `python generate_token.py` → copy the token.
- [ ] Render dashboard → **New → Blueprint** → pick `Trading-Bot`. Check the plan and price Render
      shows before confirming. The blueprint asks for **Starter** (paid) + a 1 GB disk; see
      README "Cloud Deployment" for why the free plan doesn't suit a trading bot.
- [ ] Enter `DASHBOARD_PASSWORD`, `ROBINHOOD_USERNAME`, `ROBINHOOD_PASSWORD`, `ROBINHOOD_TOKEN`
      when Render asks. Copy the values from Railway → Variables if you had them there.
- [ ] Open the Render URL, log in, and check that the dashboard loads your Robinhood data.
- [ ] Then delete the Railway project, so two copies of the bot aren't running against one account.
- **Why:** You chose Render. Railway's deploy also points at SwingTrader, which you're deleting.
- **Answer:** Starter (paid, always on) or free (sleeps)? →

### A4 🟠 Approve the roadmap
- [ ] Approve Phase 0 (safety fixes, Claude.md §4.1 S1–S6) as the next piece of work.
- [ ] Approve the restructure (Claude.md §3) to follow: Phase 1–2 first, then reassess.
- **Answer:** →

### A5 🟠 Project direction
- **Question:** Personal tool only, or something others will use, maybe paid? This decides how much
  goes into onboarding, multi-broker support (Alpaca), and legal/disclaimer work (Claude.md §4.5).
- **Answer:** →

### A6 🟠 Strategy timeframe
- **Question:** The current strategy reacts to ~6 minutes of price movement (intraday). Under $25k
  equity it will hit the Pattern Day Trader limit fast. Pick one:
  - (a) keep intraday and add a PDT guard,
  - (b) add a true daily "swing" mode,
  - (c) both, selectable per preset.
- **Answer:** →

### A7 🟡 `bot_settings.json` in git
- **Question:** OK to stop tracking `bot_settings.json` (add it to `.gitignore`, ship
  `bot_settings.example.json` instead)?
- **Why:** The app writes the Robinhood session token and password hash into it, so it shouldn't
  be committed.
- **Heads-up:** When you `git pull` that change, git deletes your local copy. Back it up first, or
  Claude can make the app copy the example file on first run.
- **Answer:** →

### A8 🟡 Rotate the Robinhood token (precaution)
- [ ] If the SwingTrader app ever ran in the cloud with the token saved in `bot_settings.json`, or if
      that file was ever shared, log out all sessions in Robinhood (Account → Security → Devices),
      then run `python generate_token.py` locally for a fresh token.
- **Why:** That file stores the token as plain base64, which is not encryption.

### A9 🟡 Re-set your dashboard password if you set one before (only if it applies)
- [ ] If you ever set a dashboard password through the web page (not the `DASHBOARD_PASSWORD` env
      var), it was stored in an old, weak format that is no longer accepted. Login will fail. To fix,
      either set `DASHBOARD_PASSWORD`, or delete the `dashboard_password_hash` line from
      `bot_settings.json` and set a new password at `/setup-password`.
- **Why:** PR #4 switched to salted password hashing (CodeQL security alert).

---

## Archive (done)

_Nothing yet._
