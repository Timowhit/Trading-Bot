# Fractional shares

Evidence for CLD-040, 2027-01-02. Not a promise of future results. **Verdict: passed the pass mark for a $10,000 account, and matters far more for a smaller one. Built afterwards, off by default and for paper only (SHR-010).**

## How it was tested

- **Question:** how much does the bot lose by buying only whole shares?
- **Rule:** shares to 6 decimals and at least $1 a buy, instead of whole shares and at least one. Same strategies, limits and costs.
- **Pass mark, set beforehand, at $10,000:** at least 0.25 points a year more return on average, more return in at least 60% of the pairs that differ, and an average ratio (yearly return divided by largest fall) that is not lower.
- **Windows:** 39 periods of three years that don't overlap, each after 253 warm-up days, for four strategies (RSI 21, 35, 65, `trend_hold`, mid-term, long-term): 156 pairs. From **L** S&P 500 and Dow 1950 to 2010, **D** S&P 500 and Nasdaq 1999 to 2018, **M** SPY EFA XLE XLK TLT 2008 to 2016, **F** MTUM QUAL SIZE USMV VLUE 2014 to 2022, **S** AAPL BBY HD KO PEP 1990 to 2022 (companies known to have lasted).
- **Share prices:** each window starts at $680, $330, $250, $53 and $260. These are rough levels for SPY, VTI, IWM, XLF and VB, an assumption and not quotes. Dearer shares make the effect larger.

## Results, average over the 156 pairs

| Account | Return a year, whole | Return a year, fractional | Gain | More return in | Largest fall | Ratio |
|---|---|---|---|---|---|---|
| $1,000 | 0.74% | 4.95% | 4.21 points | 76% | 3.0% to 11.0% | 0.210 to 0.608 |
| $2,500 | 2.20% | 4.95% | 2.76 points | 74% | 7.1% to 11.0% | 0.508 to 0.608 |
| **$10,000** | 4.43% | 4.95% | **0.53 points** | 73% | 10.2% to 11.0% | 0.594 to 0.608 |
| $25,000 | 4.70% | 4.95% | 0.25 points | 74% | 10.6% to 11.0% | 0.602 to 0.608 |

| Pass mark at $10,000 | Needed | Result | |
|---|---|---|---|
| More return a year | 0.25 points | 0.53 points | Passed |
| More return in | 60% of pairs | 73% | Passed |
| Average ratio | not below 0.594 | 0.608 | Passed |

- **Why it earns more:** the money is fully put to work. The bot takes more risk too, so falls grow. It makes no strategy better at picking.
- **RSI, the paper setup, gains least:** 0.17 points a year at $10,000, with a ratio of 0.467 against 0.471. Alone it would not have passed.
- **At $1,000 the bot hardly works with whole shares:** in 90 of 156 pairs its value never fell at all, which means it bought nothing or almost nothing.

## What is not known

- **Robinhood's rules:** fractions are allowed for most listed stocks and funds from $1, and can't be moved to another broker ([Robinhood](https://robinhood.com/us/en/support/articles/fractional-shares)). Whether the agent connection takes a fractional **limit** order is not confirmed by Robinhood; [SnapTrade](https://support.snaptrade.com/Robinhood-Agentic-Trading-3f3feaa69a1c81f6b398db79b42fd867), which connects to it, says fractions are for market orders only. The bot sends only limit orders, which cap the price; a market order would give that up.
- The test assumes fractional orders cost the same as whole ones.
- Real prices of the owner's list were not reachable here, and the size of the paper account was not checked.

## If it is built

- Off by default, on paper first. Real orders stay whole until Robinhood's answer is clear.
- **Turn it on only after the 20-day paper run:** changing a trading setting starts that count over (ENG-005). Adding the setting, switched off, must not restart it either.
- Share counts are whole numbers in `tradingbot/engine.py`, and the day-trade guard, the order book, the paper check and the pages all show or compare them, so each needs tests.

The protocol, scripts and raw output are in the Trader project's shared files under `idea-tests/` (`PROTOCOL-2.txt`), not in this repository.
