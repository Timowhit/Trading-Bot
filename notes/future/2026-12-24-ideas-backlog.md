# Ideas backlog

- **Status:** PROPOSED, nothing here is approved. An idea becomes work only when the owner approves it and it gets a task ID in [actions.md](../actions.md).
- **Date:** 2026-12-24. **Source:** the unbuilt ideas from the project log's backlog (old codes in brackets), plus Claude's review of the code.

## 1. Trading

| Idea | Why | Watch out for |
| --- | --- | --- |
| Buy and sell in steps instead of all at once (T10) | Smoother risk | More trades, more cost. **Tested 2027-01-02, failed:** [results](2027-01-02-trade-in-steps.md) (CLD-039) |
| Size positions by how much a stock moves | A calm fund and a jumpy stock should not get the same money | Needs reliable price history. **Tested 2027-01-01, failed:** [results](2027-01-01-size-by-movement.md) (CLD-036) |
| Trailing stop-loss | Protects gains as the price rises | Can sell on a brief dip. **Tested 2027-01-01, failed:** [results](2027-01-01-trailing-stop.md) (CLD-037) |
| Fractional shares (T14) | Small accounts can hold expensive stocks | Which order types allow it varies by broker. **Tested 2027-01-02, passed:** [results](2027-01-02-fractional-shares.md) (CLD-040); **built**, off by default (SHR-010) |
| Compare strategies side by side on paper (P10) | Real evidence, beyond backtests | Needs several paper portfolios. **[Plan](2027-01-02-side-by-side-plan.md)** of 2027-01-02 avoids them (CLD-041); **built** (SHR-011) |
| Pick the market preset automatically | The bot already detects the market's mood | The detection rules are untested against history. **Tested 2027-01-01, failed:** [results](2027-01-01-market-mood.md) (CLD-038) |
| Options income: covered calls, cash-secured puts (T13, M6) | The app already reads options | Much higher stakes; assignment surprises. **Studied 2027-01-02, not built:** [results](2027-01-02-options-income.md) (CLD-044) |

## 2. Using the app

| Idea | Why | Watch out for |
| --- | --- | --- |
| One setup wizard instead of four pages (P8) | Setup is the hardest part for a new user | Mostly matters if others use the app |
| Second login step for the dashboard (S14) | It will control real money | A way back in if the phone is lost. **[Plan](2027-01-02-second-login-step.md)** of 2027-01-02 (CLD-043); waiting for approval, SHR-012 |
| Live updates instead of repeated checks (U9) | Faster, with fewer requests | Needs CLD-008 first. **Measured 2027-01-02, not worth it:** [results](2027-01-02-live-updates.md) (CLD-042) |
| Several profiles or accounts (P11) | Separate experiments | Touches almost everything |
| Docker image (D6) | One-command install | Another thing to maintain |

## 3. If it becomes a product (SHR-007 first)

| Idea | Upside | Watch out for |
| --- | --- | --- |
| Signals only, no trading (M5) | Works with any broker | Selling signals can still need legal advice |
| Paper-trading coach (M2) | Large beginner audience, no real money | Needs teaching content |
| Self-hosted and private (M3) | Users keep their own logins | Support for other people's setups |
| Shared presets with results (M4) | Users bring users | Hype from lucky results; needs moderation |
