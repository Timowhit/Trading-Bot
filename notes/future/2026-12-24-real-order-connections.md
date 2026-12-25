# Ways to place real orders

- **Decision (owner, 2026-12-24, SHR-003):** Robinhood Agentic Trading, built only if Robinhood confirms that a program without AI may use it. Until then real orders stay off. The recommendation below was Alpaca and is kept as the record of the advice given.
- **Status:** Built and tested against a simulated Robinhood, and switched off. The owner pointed to [Robinhood's help page](https://robinhood.com/us/en/support/articles/trading-with-your-agent/), which lets external agents trade without confirming each order when approvals are off. It speaks only of AI agents. The owner then asked Robinhood's support chat, which is AI-powered: custom connections and unattended eligible orders are supported, but it "can't confirm permission for a non-AI Python client", and the page should not be treated as authorization for one. A person at Robinhood Support then answered yes in writing the same day, for personal, noncommercial use; see `notes/notes.md`, "Important decisions". How the connection works: `docs/architecture/automated-trading.md`.
- **Task:** CLD-001. **Date:** 2026-12-24. Services change, so check the linked pages again before opening an account.
- **How it was checked:** public web pages, plus the source code of `robin-stocks` 3.4.0. No account was opened, no login was used and no order was placed.

## Recommendation

**Use Alpaca for real orders, and leave real orders through `robin_stocks` switched off.**

1. Alpaca is the only one of the three that is both built for a plain unattended program and has a paper account that uses the same order code as the real one.
2. Robinhood says it does not allow trading APIs on an account without its written authorization. Using `robin_stocks` for real orders risks a restricted account while money is invested.
3. Robinhood's own Agentic Trading is the choice if the money must stay at Robinhood. First ask Robinhood support, in writing, whether a program without AI may use it.

The cost of this choice is a new brokerage account at Alpaca, and moving the bot's money there. Paper trading stays the default either way.

## Comparison

|  | `robin_stocks` (used today) | Robinhood Agentic Trading | Alpaca Trading API |
| --- | --- | --- | --- |
| Official | No. A volunteer library that calls the private service behind Robinhood's app | Yes, launched 2026-05-27 [1] | Yes, with public documentation |
| Plain unattended program allowed | No, not without written authorization [2][3] | Unclear. It is offered for "AI agents", and this bot is not one [3] | Yes. The account is described as being for "automated trading" [4] |
| Order approval | None | Off by default for outside agents, but "certain trades may still require your approval" [5] | None |
| Login | Robinhood username and password, with approval on the phone | One browser sign-in, then tokens the program renews | API key and secret |
| Which money it can touch | The whole Robinhood account | Only a separate MCP account you fund. It can still read all your Robinhood accounts [6] | The Alpaca account |
| Paper account | None. The bot simulates its own | None found. It can preview an order [5] | Yes, free, $100,000 by default, resettable [7] |
| Order types for stocks and funds | Market, limit, stop, stop limit, trailing stop, fractional | Market, limit, stop, stop limit; market orders in dollars [5] | Market, limit, stop, stop limit, bracket; fractional for day orders [8][9] |
| Safe retry after a lost reply | No. The library makes a new order key on every call | Yes. Send the same `ref_id` again [10] | The program sets its own `client_order_id` and can look an order up by it [11] |
| Commission | None from the library; Robinhood's normal fees | No extra API fee found; Robinhood's normal fees | None on US stocks and funds for individual accounts; small regulatory fees [12] |
| Price data | Robinhood quotes and history | Real-time quotes and history [5] | Free: live prices from one exchange (IEX), and history since 2016 except the latest 15 minutes. All exchanges: $99 a month [13] |
| Work in this repository | Smallest | Largest: sign-in flow, token storage, a new protocol | Medium: one new broker class |

## What matters about each

### `robin_stocks`

- **Terms.** Robinhood's help page says: "We don't allow trading APIs to be linked to your Robinhood account without written authorization from Robinhood" [2]. Section 29 of the customer agreement (2026-12-17) says its API may not be used "without Robinhood's express written consent" [3]. How strictly this is enforced on one person's script is not stated, but Robinhood may restrict an account at its discretion. The bot's price reading uses the same private service, so the same doubt covers it, with less at stake.
- **Upkeep.** The last release was 2025-05-18. The project has 295 open issues, and a user there reports 27 pull requests without a reply [14].
- **Login.** A user reports that signing in without a person is no longer possible [15]. If that holds, an expired session stops the bot until someone approves a new one.
- **Lost replies.** `request_post` catches a timeout and returns `None`, so the caller cannot tell "rejected" from "maybe placed". `orders.order` makes a new `ref_id` each time, so calling it again can buy twice.

### Robinhood Agentic Trading

- **It fits the bot technically.** The connection uses an open protocol (MCP), and Robinhood lists "any localhost platform" as supported [6]. Independent developers have connected ordinary Python programs [16].
- **Permission is the open question.** The agreement defines an AI agent as "software that uses artificial intelligence" [3]. This bot follows fixed rules, so it may not be covered. Robinhood asks people on other platforms to contact support [6].
- **Good safety design.** Orders are limited to a separate account, repeated orders are blocked by key, and Robinhood can switch agents off without affecting the app [10]. That last point also means Robinhood can stop the bot at any time.
- **Unattended running needs care.** One developer measured access tokens lasting about 6 days, with refresh tokens that work once. Losing the newest one means signing in again in a browser [17]. Robinhood does not publish these limits.
- **It is new.** Tools and rules have changed often since May, so expect upkeep.

### Alpaca

- **Same code for paper and real.** Paper and real accounts share one API. Paper fills are still optimistic: they ignore order size, delay slippage, regulatory fees and dividends [7].
- **Accounts open as margin accounts** [4]. The bot must size orders from cash, never from "buying power", or it could borrow by accident.
- **Day trades.** Alpaca's guide says the old three-day-trade limit is gone [18], but its customer agreement still lets it apply the old rule during the phase-in [19]. Keep the bot's guard on until SHR-005 is settled.
- **Company record.** Alpaca is a FINRA member with SIPC protection up to $500,000 ($250,000 for cash). The SEC fined it $400,000 in 2024 over record keeping [20], and a March 2026 FINRA case covered late trade reports [21].
- **Bonus.** Its price history could feed continuous backtesting without a Robinhood login. A free paper account is enough to try that.

## Others looked at briefly

| Broker | Why it is not the first choice |
| --- | --- |
| Public | Official API for personal use and no stock commission [22]. No paper account was found. The best fallback if Alpaca does not work out |
| Tradier | Official API, keys that do not expire, and paper trading [23]. Costs $0.35 per stock trade or $10 a month [24]; paper prices are 15 minutes late |
| Charles Schwab | Official API, but reported to need a person to sign in about every 7 days, with no paper mode confirmed [25] |
| Interactive Brokers | Official and paper-capable, but the API needs an IBKR Pro account that is already funded, even for paper [26] |

## If the owner picks Alpaca

1. **Owner:** open a free paper-only Alpaca account and put its paper keys in the bot's environment settings. No money is needed.
2. **Claude:** add an `AlpacaBroker` next to `RobinhoodBroker` in `tradingbot/broker.py`, tested with fakes. Its web API can be called with plain requests, so the official `alpaca-py` package is optional.
3. **Claude:** save a `client_order_id` before sending each order. After a lost reply, look the order up by that ID instead of sending it again.
4. **Owner:** run the paper trial in SHR-002 against Alpaca's paper account.
5. **Owner:** open and fund the real account only once SHR-002 is met (ENG-006).

## If the owner prefers Robinhood

Ask Robinhood support this and keep the answer: "May I connect my own rule-based Python program, which does not use AI, to the Robinhood Trading MCP so it can place orders unattended in my MCP account?" If the answer is yes, Agentic Trading becomes a sound choice, with the bot's own simulator as its paper mode.

## Not confirmed

- Whether that answer also covers unattended orders, which it does not mention.
- How Robinhood treats existing `robin_stocks` users in practice.
- Order behavior on any of the three. That needs an account, so it was read, not tested.

## Sources

All read on 2026-12-24. Items 14 to 17 and 25 are from independent developers or users, not the broker.

1. [Robinhood is now open to agents](https://robinhood.com/newsroom/robinhood-is-now-open-to-agents)
2. [Robinhood: third-party connections](https://robinhood.com/us/en/support/articles/third-party-connections/)
3. [Robinhood customer agreement, section 29](https://cdn.robinhood.com/assets/robinhood/legal/Robinhood-Customer-Agreement.pdf)
4. [Alpaca: trading account](https://docs.alpaca.markets/us/docs/account-plans)
5. [Robinhood: trading with your agent](https://robinhood.com/us/en/support/articles/trading-with-your-agent/)
6. [Robinhood: onboarding an external agent](https://robinhood.com/us/en/support/articles/agentic-trading-overview)
7. [Alpaca: paper trading](https://docs.alpaca.markets/us/docs/paper-trading)
8. [Alpaca: placing orders](https://docs.alpaca.markets/us/docs/orders-at-alpaca)
9. [Alpaca: fractional trading](https://docs.alpaca.markets/us/docs/fractional-trading)
10. [Robinhood engineering: the day we let agents trade](https://robinhood.com/us/en/careers/tech-blog/the-day-we-let-agents-trade)
11. [Alpaca: create an order](https://docs.alpaca.markets/us/reference/postorder)
12. [Alpaca: fee schedule](https://files.alpaca.markets/disclosures/library/BrokFeeSched.pdf) and [regulatory fees](https://docs.alpaca.markets/us/docs/regulatory-fees)
13. [Alpaca: market data plans](https://docs.alpaca.markets/us/docs/about-market-data-api)
14. [`robin_stocks` releases](https://pypi.org/project/robin-stocks/), [issues](https://github.com/jmfernandes/robin_stocks/issues) and [issue 1650](https://github.com/jmfernandes/robin_stocks/issues/1650)
15. [`robin_stocks` issue 1640](https://github.com/jmfernandes/robin_stocks/issues/1640)
16. [A Python client for Robinhood's agent connection](https://github.com/maks-emelyanov/robinhood-mcp-wrapper)
17. [Taji: Robinhood Agentic notes](https://docs.taji.is/catalog/robinhood-agentic.md)
18. [Alpaca: the intraday margin rule](https://docs.alpaca.markets/us/docs/the-intraday-margin-rule)
19. [Alpaca customer agreement](https://files.alpaca.markets/disclosures/library/AcctAppMarginAndCustAgmt.pdf)
20. [FINRA notice on the 2024 SEC order](https://www.finra.org/sites/default/files/2025-03/SD-2436-Alpaca-03-06-2025.pdf)
21. [FINRA BrokerCheck: Alpaca Securities](https://files.brokercheck.finra.org/firm/firm_288202.pdf)
22. [Public: trading API](https://public.com/api)
23. [Tradier: FAQ](https://docs.tradier.com/brokerage-api/overview/faq) and [getting started](https://docs.tradier.com/brokerage-api/getting-started)
24. [Tradier: pricing](https://tradier.com/pricing)
25. [Fincode: Schwab API in Python](https://fincodelabs.com/en/blog/schwab-api-python)
26. [Interactive Brokers: trading access for individuals](https://www.interactivebrokers.com/docs/web-api/trading/getting-started/trading-access-for-individuals)
