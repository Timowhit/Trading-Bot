# 🤖 Robinhood Trading Bot Dashboard

A trading bot with a web dashboard. It reads prices from Robinhood, turns them into buy and sell signals, applies your
risk limits and trades a simulated (**paper**) portfolio. It does not place real orders today.

![Python](https://img.shields.io/badge/Python-3.10%2B-blue)
![Flask](https://img.shields.io/badge/Flask-3.1-green)
![License](https://img.shields.io/badge/License-MIT-yellow)

## ✨ Features

- **Home** - Suggested next steps, and the bot's paper portfolio and signals next to your real Robinhood holdings and options
- **5 trading styles** - Intraday, daily swing, mid-term, long-term, and buy and hold
- **6 rules for the first two** - Moving averages, RSI, Bollinger bands, MACD or staying invested
- **Suggested stocks and funds** - Lists what suited your style on past prices, if you're not sure what to watch
- **Continuous backtesting** - Tests your strategy after every trading day and recommends a better one
- **Risk limits** - Stop-loss, daily loss limit, kill switch, and caps on how much is invested
- **6 market presets** - Stocks and settings for different kinds of markets, with a preview of what they change
- **Performance** - Results next to simply holding SPY, a profit calendar and every closed trade
- **Journal and activity** - Every trade with its reason, and every change, start, stop and halt
- **Notifications** - Phone push (ntfy), Discord, Telegram or email on trades, halts, errors, and a daily summary

## 🚀 Quickstart

### Prerequisites

- Python 3.10 or higher
- A Robinhood account
- pip (Python package manager)

### Step 1: Clone or Download

```bash
# Clone the repository (or download the files)
git clone <your-repo-url>
cd robinhood-trading-bot
```

### Step 2: Install Dependencies

```bash
pip install -r requirements.txt
```

### Step 3: Run the Dashboard

```bash
python Trading_Bot_Dashboard.py
```

**That's it!** The dashboard will open automatically in your browser.

### Step 4: Enter Credentials (First Run Only)

On first run, you'll see a setup page. Enter your Robinhood credentials:

1. Enter your Robinhood email/username
2. Enter your Robinhood password
3. Click "Save & Continue to Dashboard"

Your credentials are stored in a `.env` file on this computer and sent only to Robinhood, to log in.

> **Note:** You may need to complete 2FA verification on first login.

### Step 5: Select Your Strategy

After credentials are set, you'll see the **Strategy Selection** screen:

1. The bot reads the market (SPY's moves, volatility) and suggests a preset
2. Choose a preset to see what it would change, then press **Apply selected strategy**, or keep your saved settings
3. If you choose nothing within **30 seconds**, the dashboard opens and your settings stay as they are

## 📊 Market Condition Presets

A preset sets the stock list, the SMA window and buffer, the most cash per stock and how often to check. Your risk
limits, strategy and trading style stay. Which preset suits which market is a rule of thumb, not a tested result.

| Preset | Condition | ETFs | Strategy |
| ------ | --------- | ---- | -------- |
| 🚀 **Bullish Growth** | Rising markets | QQQ, VGT, SMH, XLK, SOXX | Aggressive growth, larger positions |
| 🛡️ **Bearish Defense** | Declining markets | SH, GLD, TLT, XLU, VPU | Defensive/inverse ETFs, smaller positions |
| ⚡ **High Volatility** | Turbulent markets | SPLV, USMV, VYM, SCHD, XLP | Low-vol ETFs, tight position sizing |
| 📊 **Sideways Income** | Flat markets | VYM, SCHD, HDV, DVY, JEPI | Dividend focus, income generation |
| 📈 **Market Recovery** | Recovering markets | VTI, SPY, IWM, XLF, VB | Broad market + small caps |
| 🎯 **Correction Mode** | Pullback markets | VOO, QQQ, VTI, SCHG, VUG | Quality ETFs for dip-buying |

### How Market Detection Works

The bot analyzes:

- **SPY daily change** - Today's market movement
- **SPY weekly change** - 5-day trend direction
- **Volatility level** - Based on VIXY behavior
- **Confidence score** - How certain the detection is

## 🧑‍💻 Development

```bash
pip install -r requirements-dev.txt   # pytest + ruff
npm install                           # Prettier + ESLint (dev tools only; the app doesn't need Node)
scripts/check.sh                      # Windows: scripts\check.bat
```

`check` runs ruff, ESLint, Prettier and the tests; CI runs the same steps on every pull request.
CI also scans the dependencies and the git history for known vulnerabilities and secrets. The engineering rules
are in [CLAUDE.md](CLAUDE.md), and how each system works is in [docs/architecture](docs/architecture/README.md).

## 📁 Project Structure

```text
Trading-Bot/
├── Trading_Bot_Dashboard.py   # Start here: builds the pieces and starts the server (local and cloud mode)
├── tradingbot/                # Core trading logic, testable on its own (no Flask)
│   ├── web/                   #   the Flask app (like an Express app with routers)
│   │   ├── __init__.py        #     create_app(): config, CSRF check, registers the blueprints
│   │   ├── context.py         #     Services: the shared objects routes use (S.runner, S.store...)
│   │   ├── auth.py            #     /login, /setup-password, @require_auth
│   │   ├── connect.py         #     Robinhood credentials setup + Connect Robinhood
│   │   ├── pages.py           #     HTML pages
│   │   ├── api.py             #     JSON endpoints (/api/..., /healthz)
│   │   ├── backtests.py       #     strategy tests, suggested next steps, and their endpoints
│   │   ├── suggestions.py     #     starts and shows a search for stocks to watch
│   │   ├── agent.py           #     connecting the account for real orders
│   │   ├── server.py          #     the production web server
│   │   └── pwa.py             #     manifest, service worker, icons
│   ├── credentials.py         #   .env read/write for Robinhood credentials (local mode)
│   ├── bot.py                 #   BotRunner: the trading loop thread, start/stop/halt, live state
│   ├── broker.py              #   RobinhoodBroker: account, prices, holdings, options, symbol check (reads only)
│   ├── settings.py            #   default settings, bot_settings.json load/save, validation
│   ├── notify.py              #   notifications: ntfy, Discord, Telegram, email
│   ├── presets.py             #   the 6 market presets, market detection (SPY/VIXY)
│   ├── strategy.py            #   the strategies' signals
│   ├── engine.py              #   signal + account → order decision (shared with backtests)
│   ├── risk.py                #   limit prices, stop-loss/take-profit, PDT guard, daily loss limit
│   ├── logs.py                #   The log: line format, bot.log, hiding secrets
│   ├── market_clock.py        #   Eastern-time hours, weekends, NYSE holidays, early closes
│   ├── paper.py               #   simulated cash and positions for PAPER mode
│   ├── storage.py             #   SQLite: trades, equity snapshots, recent prices
│   ├── performance.py         #   return, win rate, drawdown, daily P/L
│   ├── paper_check.py         #   paper trades against a backtest of the same days
│   ├── preferences.py         #   what you want: risk, holding time, strategies to consider
│   ├── optimizer.py           #   walk-forward test of your strategy and its alternatives
│   ├── autotest.py            #   runs that test after every trading day
│   ├── suggestions.py         #   stocks and funds that suited the chosen strategy
│   ├── stock_ideas.py         #   one of them at a time, for the card on Home
│   ├── backtest.py            #   replay history: python -m tradingbot.backtest
│   ├── autopilot.py           #   keeps the bot running after restarts and errors
│   ├── execution.py           #   paper fills and real orders behind one interface
│   ├── day_state.py           #   what must survive a restart during the day (loss limit, stop-losses)
│   ├── activity.py            #   the activity record in words
│   ├── price_history.py       #   daily closes for the charts, saved in the database
│   ├── rh_auth.py             #   background Robinhood login (app approval / SMS code)
│   ├── rh_agent.py            #   real orders through Robinhood Agentic Trading
│   ├── rh_agent_login.py      #   its sign-in and tokens
│   ├── rh_session.py          #   saved Robinhood session: restore/verify without 2FA
│   ├── secret_store.py        #   tokens/password hash in .bot_secrets.json
│   └── web_security.py        #   login rate limit, cross-site request check
├── templates/                 # Jinja pages; every page extends base.html
├── static/                    # css/theme.css (tokens, light/dark, shared components), js/actions.js
│                              # (data-click wiring), js/site.js (header), + one css/js file per page
├── scripts/
│   └── generate_token.py      # Optional: ROBINHOOD_TOKEN for hosts without a disk
├── tests/                     # pytest suite (python -m pytest)
├── scripts/check.sh|.bat      # lint + format check + tests: must pass before a change is done
├── pyproject.toml             # ruff (Python lint/format) and pytest settings
├── package.json               # dev tools only: Prettier + ESLint for static/ (npm install)
├── .github/workflows/         # Runs the tests on every pull request
├── render.yaml                # Render deployment blueprint
├── run_dashboard.bat          # Windows launcher
├── requirements.txt           # Python dependencies (requirements-dev.txt adds pytest)
├── .env.example               # Every environment variable, documented
├── bot_settings.json          # Your settings (stocks, strategy, risk). No secrets.
├── CLAUDE.md                  # Engineering rules for every change
├── docs/architecture/         # How each system works, what must hold, what happens when it fails
├── .claude/                   # Claude Code skills (workflows) and edit hooks
├── notes/                     # actions.md (every open task), notes.md (goals, decisions), findings, archive, ideas
└── README.md                  # This file
```

Created automatically when the app runs, and never committed:

| File | Holds |
|---|---|
| `.env` | Robinhood username and password (local mode) |
| `.bot_secrets.json` | Robinhood session token, dashboard password hash, session key |
| `bot_data.sqlite3` | Trade journal, equity history, recent prices, paper portfolio |
| `bot.log` | What the bot did and what went wrong, with older parts in `bot.log.1` to `bot.log.4` (about 10 MB in total) |


## ☁️ Cloud Deployment (Render)

The app switches to cloud mode automatically when the `PORT` environment variable is set (Render
sets it for you). In cloud mode there's no browser auto-open, the dashboard requires a password,
and the Robinhood session token is persisted.

1. In Render: **New → Blueprint**, pick this repo. Render reads [`render.yaml`](render.yaml) and creates the service.
2. Fill in the secret variables Render asks for (leave `ROBINHOOD_TOKEN` empty).
3. Open the deployed dashboard, log in with `DASHBOARD_PASSWORD`, click **Connect Robinhood** and
   approve on your phone. The session is saved on the disk, so it survives restarts and deploys.

**Optional: `scripts/generate_token.py`.** Only needed if there's no persistent disk (e.g. the free
plan), or if Robinhood won't approve a login coming from Render's servers. Run it on your own
computer, approve on your phone, and paste the printed token into `ROBINHOOD_TOKEN` on Render. It
uses `ROBINHOOD_USERNAME`/`ROBINHOOD_PASSWORD` from your `.env` if they're set; on Windows, run it
from PowerShell or Command Prompt (Git Bash can't take a hidden password).

| Variable | Required | Purpose |
|---|---|---|
| `DASHBOARD_PASSWORD` | **Yes** | Without it, anyone with the URL can open the dashboard |
| `ROBINHOOD_USERNAME` / `ROBINHOOD_PASSWORD` | Yes | Robinhood login |
| `ROBINHOOD_TOKEN` | Optional | Only without a disk: token from `scripts/generate_token.py` |

`render.yaml` also sets these for you:

| Variable | Value | Purpose |
|---|---|---|
| `FLASK_SECRET_KEY` | auto-generated | Keeps you logged in across deploys |
| `SETTINGS_FILE` | `/var/data/bot_settings.json` | Stores settings on the persistent disk |
| `AUTO_START_BOT` | `true` | Starts the bot after a restart until you press Start or Stop once; after that, your last choice counts |
| `PYTHON_VERSION` | `3.12.8` | Python version Render installs |

**Plan:** the blueprint uses Render's paid **Starter** plan with a 1 GB disk. The free plan sleeps
when nobody visits the site, which stops the bot mid-day, and it can't keep a disk. To try the free
plan anyway, edit `render.yaml` as its comments describe.

Render pings `/healthz` to check the service is up. You can point an uptime monitor at it too.
You can also connect Robinhood from the browser at `/auth-robinhood` (SMS 2FA supported).

## 🖥️ Using the Dashboard

### Dashboard URL

```txt
http://127.0.0.1:5000
```

Closing the browser tab doesn't stop the bot: it keeps running (and trading, if started) until you
press Ctrl+C or close its console window.

The dashboard listens on this computer only. To open it from your phone on the same Wi-Fi, set
`HOST=0.0.0.0` in `.env`, and set a dashboard password first.

### Available Pages

| Page | URL | Description |
| ---- | --- | ----------- |
| Home | `/` | Bot controls, balances, suggested next steps, watchlist |
| Strategy: Recommended | `/backtests` | What is in use, automatic strategy tests, your preferences and recommendations |
| Strategy: Pick a preset | `/select-strategy` | Ready-made settings for six kinds of market |
| Results: Performance | `/performance` | Equity curve, comparison with SPY, profit calendar, win rate, drawdown, closed trades, paper trades against a backtest |
| Results: Trades | `/journal` | Every bot trade with the reason, P/L and CSV export |
| Results: Activity | `/activity` | Settings changes, starts, stops, halts and account switches |
| Settings | `/settings` | Account, stocks, style and safety limits; everything else is folded under Advanced |
| Stock | `/symbol/QQQ` | One stock: price chart with the bot's trades, and what would trigger the next one. Click a stock anywhere |
| Setup | `/setup` | Credential configuration |

### Dashboard Controls

- **PAPER / LIVE badge**: which account the bot trades (always paper today)
- **▶ Start** - Start the trading bot
- **■ Stop** - Stop the trading bot
- **↻ Refresh** - Manually refresh portfolio data
- **⛔ Kill switch** - Stop the bot and keep it stopped, even after restarts, until you press **Resume**
- **⚙ Settings** - Configure trading parameters and risk rules

Under the header you'll see whether the market is open (in Eastern time), the next trading
window, your day-trade count (for accounts under $25k) and when the bot last checked prices. Each
stock's signal shows the price that would trigger the next buy or sell.

### Risk Management (Settings page)

| Setting | Default | What it does |
|---|---|---|
| Stop-loss | 5% | Sells a position this far below its average cost. No re-buying that stock until the next trading day. |
| Take-profit | off | Sells a position this far above its average cost. |
| Daily loss limit | 5% | Halts trading (until you press Resume) if equity drops this much from the first check of the day. |
| Largest fall you accept | 20% | In **Strategy > Your preferences**; it follows your risk level (10%, 20% or 35%) unless you set your own. At that fall from the portfolio's highest value the bot keeps what it holds and buys nothing new until you press Resume buying. |
| Most invested in total | 80% | Share of the portfolio that may be in stocks at once. |
| Most in stocks that move together | 80% | Share that may be in stocks that rise and fall together, such as QQQ and SPY. |
| Limit order offset | 0.1% | How far past the price limit orders go so they fill (minimum 1 cent). |
| PDT guard | on | Under $25k, holds a position overnight rather than make a 4th day trade in 5 trading days. |

## ⚙️ Configuration

### Via Strategy Selection (Recommended)

On startup, choose a preset or keep your saved strategy.

### Via Web Interface

1. Click **Settings** in the dashboard
2. Modify any settings
3. Click **Save settings**

Loading a preset fills in the form and lists what saving would change. New symbols are checked with Robinhood: one
that doesn't exist or can't be bought is refused. If Robinhood can't be reached, the settings are saved and the
message names the symbols that were not checked.

### Via Settings File

Edit `bot_settings.json` directly:

```json
{
  "stocks": ["QQQ", "SPY", "NVDA", "AAPL", "MSFT"],
  "trading_buffer": 0.02,
  "sma_window": 12,
  "max_cash_per_stock": 0.25,
  "min_shares_to_buy": 1,
  "check_interval": 30,
  "preset_applied": "bullish"
}
```

### Configuration Options

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `stocks` | Varies by preset | Stock/ETF symbols to monitor |
| `trading_buffer` | 0.015 - 0.035 | Price deviation from SMA to trigger trades |
| `sma_window` | 8 - 15 | Number of data points for SMA calculation |
| `max_cash_per_stock` | 0.12 - 0.30 | Max portfolio % per single trade |
| `max_invested_pct` | 0.8 | Most of the portfolio in stocks at once; the rest stays cash |
| `max_similar_pct` | 0.8 | Most of the portfolio in stocks that move together, such as QQQ, SPY and VOO |
| `min_shares_to_buy` | 1 | Minimum shares to execute a buy |
| `fractional_shares` | false | Buy parts of a share, from $1 per order; `min_shares_to_buy` is then not used. Paper only, and switching it starts the 20-day paper run over |
| `check_interval` | 20 - 60 | Seconds between price checks |

## 📈 Trading Strategy

The default strategy compares the price with its **Simple Moving Average (SMA)**:

1. **Tracks** price history for each configured stock
2. **Calculates** the SMA over the configured window
3. **Generates signals** based on price deviation:
   - **BUY** when price drops below SMA by more than the buffer
   - **SELL** when price rises above SMA by more than the buffer
   - **HOLD** when price is near the SMA

### Signal Example

With `trading_buffer = 0.02` (2%):

- If SMA = $100 and price drops to $97 → **BUY** signal
- If SMA = $100 and price rises to $103 → **SELL** signal
- If SMA = $100 and price is $99-$101 → **HOLD** signal

### Choosing a strategy

**Settings → Strategy numbers** picks the rule for intraday and daily swing trading; every strategy below works in both
and with every preset. Periods count prices: one per check intraday, one per day in swing mode.

| Strategy | Buys when | Sells when | Kind |
|---|---|---|---|
| `sma` (default) | price is `trading_buffer` below its SMA | price is `trading_buffer` above it | mean reversion |
| `rsi` | RSI(`rsi_period`) < `rsi_buy_below` (30) | RSI > `rsi_sell_above` (70) | mean reversion |
| `bollinger` | price < SMA − `bb_std`·σ over `bb_period` | price > SMA + `bb_std`·σ | mean reversion |
| `sma_cross` | `cross_fast` SMA is above `cross_slow` SMA | fast SMA drops below slow | trend following |
| `macd` | MACD(`macd_fast`, `macd_slow`) is above its `macd_signal` line | MACD drops below it | trend following |
| `trend_hold` | price is above its `trend_slow` (200) average, or `trend_rebound` (8%) above its 63-price low and above its 20-price average | price is `trend_buffer` (5%) below the slow average and not rebounding | stay invested |
| `core_trend` | as `trend_hold`; also buys back what it sold of a position | as `trend_hold`, but keeps `core_pct` (50%) of the shares; a stop-loss sells them all | always hold a core, follow the trend with the rest (paper only) |

Stop-loss, take-profit, position sizing and the PDT guard apply to all of them. Compare them in the
backtester before switching:

```bash
python -m tradingbot.backtest --symbols QQQ SPY --swing --set strategy=rsi
python -m tradingbot.backtest --symbols QQQ SPY --swing --set strategy=sma_cross --set cross_slow=50
```

### Trading styles

Pick one under **Settings → Trading Style**. Every preset works with either style.

| | Intraday (default) | Daily swing |
|---|---|---|
| Decides | every `check_interval` seconds while the market is open | once a day, `swing_decision_lead_minutes` (15) before the close |
| SMA over | the last `sma_window` checks (12 × 30 s ≈ 6 min) | the last `swing_sma_days` daily closes (20 ≈ 1 month), today's price included |
| Buffer | `trading_buffer` | `swing_buffer` (3%) |
| Holds | minutes to hours | days to weeks |
| Day trades | possible (the PDT guard limits them) | none: one decision a day |

Stop-loss, take-profit, position sizing and the paper portfolio work the same in both. In swing mode
they're checked at the daily decision time, not continuously, and the daily loss limit (which compares
against the day's first check) has nothing to compare with, so it effectively applies to intraday only.
The bot must be running at decision time; a missed day is simply skipped.

Three more styles hold for longer. Each is a rule of its own, so the Strategy choice doesn't apply. They decide once a
day like daily swing, never run on intraday prices, and need `timeframe` set to `swing` in the settings file.

| Style (`strategy`) | Buys when | Sells when | Meant to hold |
|---|---|---|---|
| Mid-term (`mid_term`) | the price is above that of `mid_term_days` (126) trading days ago | it is `mid_term_buffer` (3%) below that price | weeks to months |
| Long-term (`long_term`) | the price is above that of `long_term_days` (252) trading days ago | it is `long_term_buffer` (5%) below that price | months to years |
| Buy and hold (`buy_hold`) | it isn't held yet and the limits leave room | never by itself | years |

Your stop-loss and take-profit still sell in these styles, and the bot can buy the stock back the next trading day.
To hold through falls, set the stop-loss to 0 or a larger number. The automatic backtest shows how your style did, but
never puts you into one of these three and asks before taking you out of one.

```bash
python -m tradingbot.backtest --symbols SPY VTI --swing --set strategy=long_term
```

### Suggested stocks and funds

**Settings → Stocks and ETFs to watch → Suggest stocks and funds** replays the style and strategy in the form on about
40 large US companies and funds. It ranks them on the earlier years for your risk preference and shows the last year,
which the ranking did not use, next to it. It leaves out what did worse than cash, what moves together with a better
pick, and shares that cost more than one purchase may. Adding one only fills in your list; you still save it yourself.
It needs a connected Robinhood login and a style that decides once a day. Past prices only, not advice.

Backtest swing mode before using it. Live and backtest use the same SMA, so the results line up:

```bash
python -m tradingbot.backtest --symbols QQQ SPY --swing
python -m tradingbot.backtest --symbols QQQ SPY --swing --set swing_sma_days=50 --set swing_buffer=0.05
```

**On Home** the bot shows one of them at a time, with **Add** and **Ignore**: the best one that beats the average of the
list, is not on your list and does not move together with a stock on it. It never adds one by itself. An ignored one
stays away for 90 days. It looks again once a week and when your setup changes. Turn it off with `suggest_stocks` in Settings.

### Continuous backtesting

While the app runs and Robinhood is connected, it re-tests your strategy after every trading day, and
again whenever you change your stocks, strategy, stop-loss or preferences. Results are under
**Strategy**.

- **Your preferences** steer it: the goal (by default the most profit for its largest fall), risk
  (conservative, balanced, aggressive), how long to hold (any, days, weeks, months), the largest fall you
  accept, which strategies to consider, how sure a test must be and how often the strategy may change.
- **How it judges**: five years of daily prices are cut into quarters. Each quarter is traded with the setup
  that did best in the two years *before* it, so the results come only from prices the choice had not seen.
- **When it recommends a change**: only if all six checks pass. Enough trades, a profit, a fall within your
  limit, more return per fall than buying and holding, at least 90% sure to suit you better than your current
  strategy, and as good in at least half the quarters.
- **How often it changes**: once a quarter at most. Tests still run daily and you can switch any time.
- **What happens then**: on paper money the bot switches by itself (`auto_apply_backtest`). With real money,
  or if the change would end intraday trading or a mid-term, long-term or buy-and-hold style, it waits for you to press
  **Use this strategy**.
- **Limits**: tests use daily closes, so an intraday strategy can't be judged. Dividends and taxes are left
  out. You pick the stocks today knowing how they did, which flatters every result. Random prices still
  passed all the checks in 9 of 300 trials, so treat a recommendation as a lead, not proof.

| Setting | Default | |
|---|---|---|
| `auto_backtest` | `true` | test after every trading day and when the setup changes |
| `auto_apply_backtest` | `true` | switch by itself on paper money |
| `preferences` | ratio, balanced, any, 0.9, quarter | `goal`, `risk_tolerance`, `horizon`, `max_drawdown_pct`, `strategies`, `confidence`, `decide_every` |

Code: `tradingbot/preferences.py` (preferences → setups to test), `optimizer.py` (the test),
`autotest.py` (when it runs, saving, applying), `web/backtests.py` (page and API).

## ⚠️ Important Notes

### Paper Trading Mode (Default)

**The bot runs in paper trading mode.** Trades are simulated against a **paper portfolio**: simulated
cash and positions saved in `bot_data.sqlite3`. A paper buy really "owns" the shares afterwards, so
stop-losses, sells and P/L behave as they would with real orders. The paper portfolio starts with
your real cash balance the first time the bot runs (or `paper_starting_cash` from
`bot_settings.json`), and can be reset from the Performance page. In this mode your real Robinhood
holdings are shown on the dashboard but never traded.

Before even considering live trading, backtest the strategy on real history:

```bash
# Uses your saved Robinhood login
python -m tradingbot.backtest --symbols QQQ SPY --interval 5minute --span week

# Try other settings
python -m tradingbot.backtest --symbols QQQ --set trading_buffer=0.005 --set stop_loss_pct=0.03

# Or any CSV with timestamp,symbol,price columns
python -m tradingbot.backtest --csv prices.csv

# With your saved limits instead of the defaults
python -m tradingbot.backtest --symbols QQQ --settings bot_settings.json
```

A backtest starts from the bot's default limits (5% stop-loss, 5% daily loss limit, 80% invested, 80% in
stocks that move together, day-trade guard on)
and obeys them as the bot does. After a daily loss limit it stops trading for the rest of the test, since
the bot waits for you to press **Resume**; the report says when that happened. To see what a strategy does
without a rule, turn it off: `--set max_daily_loss_pct=0` or `--set pdt_guard=false`.

Each order also pays half of `spread_pct`, the gap between buying and selling prices. The default of
0.0005 (0.05%) is an assumption for large, busy stocks; raise it for thinly traded ones.

### Trading by itself

Press **Start** once. The bot then keeps running: it starts again after a restart, a deploy, an error or
a lost Robinhood connection, and picks up a changed strategy within a minute. **Stop** and the **kill
switch** turn that off until you press Start again.

### Real account

The bot trades on paper until you switch. Don't switch before the [conditions for real
orders](docs/architecture/automated-trading.md#before-real-orders) are met: the connection for real orders, Robinhood
Agentic Trading, has only been tested against a simulated Robinhood. The steps are in the
[runbook](notes/live-trading-runbook.md). Robinhood has confirmed in writing
that a program like this one may use it for personal, noncommercial use. The regular Robinhood login only reads
prices and your account, because Robinhood [doesn't
allow](https://robinhood.com/us/en/support/articles/third-party-connections/) trading APIs without its written
authorization.

You connect it in Settings → **Real orders** and move money to the separate account
Robinhood opens for the bot. A hosted dashboard's address (`https://<your dashboard>/robinhood-agent/callback`)
must first be allowed by Robinhood support. Trading stays on paper until you use the switch under **Trading
account**, which needs a dashboard password, a daily loss limit, the most money the bot may use, and typing
`REAL MONEY`.

How it works and fails: [docs/architecture/automated-trading.md](docs/architecture/automated-trading.md).

### Market Hours

The bot only trades during market hours (9:30 AM - 4:00 PM **Eastern**, whatever the server's time
zone). It skips weekends and NYSE holidays, and stops at 1 PM on early-close days (July 3, the day
after Thanksgiving, Christmas Eve). For an unscheduled closure, add the date to
`extra_market_holidays` in `bot_settings.json`, e.g. `["2027-01-09"]`.

### Security

- Credentials are stored locally in `.env` (owner-only permissions); never commit it
- The Robinhood session token, the tokens for real orders, dashboard password hash and session key live in `.bot_secrets.json`
  (owner-only, gitignored), never in `bot_settings.json`
- If `.bot_secrets.json` is damaged the dashboard refuses to start and says how to recover, because
  reading it as empty would turn off your password
- Dashboard passwords are stored as salted scrypt hashes; 5 failed logins lock that address out for 15 minutes
- Requests from other websites are rejected (CSRF protection)
- In the cloud, the dashboard stays locked until `DASHBOARD_PASSWORD` is set

## 🛠️ Troubleshooting

### "Missing credentials" error

1. Delete the `.env` file
2. Restart the application
3. Re-enter your credentials on the setup page

### Connecting to Robinhood (2FA / device approval)

Open the dashboard and click **Connect Robinhood**, then:

1. Approve the notification in the Robinhood app ("Yes, that was me") within about 2 minutes, **or**
2. If Robinhood texts or emails you a code instead, a code box appears on the page. Type it there.
3. The session is saved, so you won't need to approve again until it expires (about 30 days).

The dashboard shows when the login ends, warns you during the last 3 days and sends a notification.
To renew it early, open **Connect Robinhood** and choose **Log in again now**, best while the market is
closed: the bot can't read prices until you approve. If you don't approve, it keeps the old login.

If you use an authenticator app, set `ROBINHOOD_MFA_CODE` only for a one-off login; codes expire in 30 seconds.

### Error: `'detail'` when logging in

Your installed `robin-stocks` is older than 3.1 and can't handle Robinhood's current login flow.
Update the dependencies and try again:

```bash
pip install -r requirements.txt
```

### Finding out what went wrong

Open `bot.log`, next to `bot_settings.json`, or the **Logs** tab in Render. Look for `WARNING` and
`ERROR`; times are Eastern. The window also shows the details of every price check, which the file
leaves out. Logins, tokens and account numbers are replaced by `***`, but read a log before you
share it.

### Port Already in Use

The bot may already be running in another window. Use that one, or close it first: only one copy
should run at a time. If another program uses port 5000, close that program.

### Dashboard Won't Load

1. Check if the terminal shows any errors
2. Ensure all dependencies are installed: `pip install -r requirements.txt`
3. Try accessing `http://127.0.0.1:5000` directly in your browser

## 🔧 Windows Quick Launch

Double-click `run_dashboard.bat` to start the bot, or create one:

```batch
@echo off
cd /d "%~dp0"
python Trading_Bot_Dashboard.py
```

## 🔔 Notifications

The bot can message you when it buys or sells, when trading is halted (kill switch or daily loss
limit), when it hits an error (at most once per 30 minutes for the same error), and with a summary
after the market closes. Turn each one on or off under **Settings → Alerts**, then press
**Send test notification**.

Pick one or more channels and add their settings to `.env` (locally) or your Render environment,
then restart:

| Channel | Settings | Setup |
|---|---|---|
| **ntfy** (easiest) | `NOTIFY_NTFY_TOPIC` | Install the free ntfy app, subscribe to a long random topic name, put the same name here. |
| Discord | `NOTIFY_DISCORD_WEBHOOK` | Channel settings → Integrations → Webhooks → copy URL. |
| Telegram | `NOTIFY_TELEGRAM_BOT_TOKEN`, `NOTIFY_TELEGRAM_CHAT_ID` | Create a bot with @BotFather, message it, read your chat id from `getUpdates`. |
| Email | `NOTIFY_SMTP_HOST`, `NOTIFY_SMTP_USER`, `NOTIFY_SMTP_PASSWORD`, `NOTIFY_EMAIL_TO` | Gmail: `smtp.gmail.com`, port 587, and an App Password. |

These values are secrets (anyone with the webhook URL or token can post to you), so they live in
environment variables and are never shown in the dashboard. Messages are sent in the background,
so a slow or broken channel never delays trading. The daily summary is sent only while the bot is running.

## 📋 API Endpoints

| Endpoint | Method | Description |
| -------- | ------ | ----------- |
| `/api/status` | GET | Current bot state and portfolio data |
| `/api/settings` | GET/POST | Read or update settings |
| `/api/market-condition` | GET | Detect current market condition |
| `/api/settings/preview` | POST | What a preset or changed settings would change, without saving |
| `/api/apply-strategy` | POST | Apply a strategy preset |
| `/api/presets` | GET | Get all available presets |
| `/api/trading-mode` | POST | Switch between paper and the real account |
| `/api/robinhood-agent` | GET | Connection for real orders and the account behind it |
| `/api/robinhood-agent/connect`, `/finish`, `/disconnect` | POST | Connect or disconnect real orders |
| `/api/activity` | GET | Settings changes, starts, stops, halts, account switches and real orders (filters: `group`, `limit`, `before`) |
| `/api/bot/start` | POST | Start the trading bot and keep it running |
| `/api/bot/stop` | POST | Stop the trading bot and keep it stopped |
| `/api/bot/halt` | POST | Kill switch: stop and stay stopped until resumed |
| `/api/bot/resume` | POST | Clear a halt |
| `/api/bot/resume-buying` | POST | Allow new buys again after the portfolio fell to your limit |
| `/healthz` | GET | Health check (no login, no account data) |
| `/api/next-steps` | GET | Suggestions for the Home page |
| `/api/stock-idea` | GET, POST | The stock or fund suggested on Home; add or ignore it |
| `/api/stock-idea/look` | POST | Looks for one, if it is time to |
| `/api/backtests` | GET | Strategy tests, newest first |
| `/api/backtests/run`, `/apply` | POST | Test now, or use a recommended strategy |
| `/api/journal` | GET | Trades (filters: `symbol`, `side`, `limit`) |
| `/api/journal.csv` | GET | Trades as CSV |
| `/api/symbol/<symbol>` | GET | One stock: position, next trigger prices, trades |
| `/api/symbol/<symbol>/prices` | GET | Its daily closes and the bot's trades per day |
| `/api/performance` | GET | Stats and equity curve (`days` filter) |
| `/api/performance/benchmark` | GET | The bot next to the same money in SPY, day by day (`days` filter) |
| `/api/performance/paper-check` | GET | Paper trades next to a backtest of the same days, stocks and settings |
| `/api/comparisons` | GET, POST | Strategies side by side on pretend money; POST starts a comparison |
| `/api/paper/reset` | POST | Reset the paper portfolio (bot must be stopped) |
| `/api/refresh` | GET | Refresh data from Robinhood |
| `/api/setup/credentials` | POST | Save Robinhood credentials |
| `/api/shutdown` | POST | Shut down the server (local mode only; not called automatically) |
| `/api/notifications` | GET | Configured notification channels (names only) and which events are on |
| `/api/notifications/test` | POST | Send a test message to every channel |

## ⚖️ Disclaimer

**This software is for educational purposes only.**

- Trading stocks involves risk of loss
- Past performance does not guarantee future results
- The authors are not responsible for any financial losses
- Always do your own research before trading
- Test thoroughly with paper trading before using real money

## 📄 License

MIT License - Feel free to modify and distribute.

## 🤝 Contributing

Contributions are welcome! Please feel free to submit issues or pull requests.

### Running the tests

```bash
pip install -r requirements-dev.txt
python -m pytest       # only the tests; scripts/check.sh runs every check
```

Tests also run automatically on every pull request (GitHub Actions).
