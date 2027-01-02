# Sizing positions by how much a stock moves

Evidence for CLD-036, 2027-01-01. Not a promise of future results. **Verdict: failed the pass mark. Not recommended, and nothing in the bot changed.**

## How it was tested

- **Rule:** each buy is multiplied by 15% divided by the stock's yearly movement (standard deviation of its last 63 daily returns up to yesterday), never above 1. It can only shrink a buy.
- **Pass mark, set beforehand:** a better ratio (yearly return divided by largest fall) than today's sizing for RSI in at least 4 of 5 price sets, in at least 14 of all 20 pairs, at most 1 point a year less return on average, and a better ratio than a flat cut of the same average size in at least 11 of 20.
- **Engine:** `replay()` at commit `5363aa8` with $10,000, 25% of cash per buy, 80% invested at most, 80% in similar stocks, an 8% stop-loss, 0.1% limit offset and the assumed 0.05% spread. The first 253 days are not counted. The rule was added only inside the test script; the bot's code is unchanged.
- **Prices**, from PyPI packages, each scaled to start at $50: **L** S&P 500 and Dow 1950 to 2010, **D** S&P 500 and Nasdaq 1999 to 2018, **M** SPY EFA XLE XLK TLT 2008 to 2016, **F** MTUM QUAL SIZE USMV VLUE 2014 to 2022, **S** AAPL BBY HD KO PEP 1990 to 2022 (companies known to have lasted).
- **Strategies:** RSI 21, 35, 65 (the paper setup), `trend_hold`, mid-term and `core_trend`, each with its default settings: 20 strategy and price-set pairs.

## Results: ratio (return per year / largest fall / closed trades)

"Flat cut" shrinks every buy by the rule's average factor, to show what comes only from investing less.

| | L | D | M | F | S |
|---|---|---|---|---|---|
| Buy and hold | 0.12 (6.7% / 55.5%) | 0.04 (2.7% / 67.8%) | 0.37 (7.3% / 19.7%) | 0.26 (9.2% / 35.6%) | 0.29 (18.5% / 64.0%) |
| RSI, today | 0.02 (0.4% / 24.9% / 148) | 0.00 (0.0% / 25.0% / 51) | 0.36 (4.1% / 11.5% / 39) | 0.04 (1.1% / 27.1% / 45) | 0.11 (3.3% / 29.6% / 184) |
| RSI, new rule | 0.01 (0.2% / 24.9% / 130) | 0.06 (0.8% / 12.2% / 51) | 0.25 (2.5% / 9.9% / 39) | 0.03 (0.5% / 19.5% / 45) | 0.14 (1.8% / 13.3% / 161) |
| RSI, flat cut | 0.02 (0.5% / 23.6% / 148) | 0.00 (0.1% / 18.7% / 51) | 0.35 (3.4% / 9.9% / 39) | 0.04 (0.9% / 23.8% / 45) | 0.08 (1.4% / 17.4% / 160) |
| `trend_hold`, today | 0.20 (3.4% / 17.3% / 170) | 0.10 (2.1% / 20.7% / 90) | 0.20 (2.5% / 12.1% / 101) | 0.36 (5.9% / 16.4% / 69) | 0.37 (13.7% / 37.4% / 551) |
| `trend_hold`, new rule | 0.23 (3.1% / 13.3% / 170) | 0.11 (1.5% / 13.6% / 90) | 0.19 (1.7% / 8.8% / 101) | 0.30 (3.2% / 10.9% / 69) | 0.39 (7.0% / 18.0% / 400) |
| `trend_hold`, flat cut | 0.21 (2.6% / 12.5% / 170) | 0.11 (1.3% / 11.2% / 90) | 0.23 (1.7% / 7.4% / 101) | 0.34 (4.3% / 12.6% / 69) | 0.48 (8.3% / 17.4% / 429) |
| Mid-term, today | 0.16 (2.9% / 18.4% / 144) | 0.07 (1.8% / 23.9% / 62) | 0.13 (1.6% / 12.3% / 74) | 0.22 (3.8% / 17.1% / 59) | 0.38 (11.5% / 30.5% / 333) |
| Mid-term, new rule | 0.15 (2.8% / 18.7% / 144) | 0.08 (1.4% / 16.9% / 62) | 0.14 (1.1% / 8.1% / 74) | 0.22 (3.3% / 14.6% / 59) | 0.34 (6.0% / 17.7% / 273) |
| Mid-term, flat cut | 0.16 (2.7% / 17.2% / 144) | 0.07 (1.3% / 17.8% / 62) | 0.13 (1.3% / 10.0% / 74) | 0.23 (3.4% / 14.8% / 59) | 0.36 (7.6% / 21.4% / 284) |
| `core_trend`, today | 0.17 (4.1% / 23.9% / 202) | 0.12 (3.0% / 25.5% / 113) | 0.35 (3.8% / 10.7% / 119) | 0.31 (6.0% / 19.3% / 79) | 0.40 (15.5% / 39.1% / 661) |
| `core_trend`, new rule | 0.17 (3.0% / 17.9% / 195) | 0.12 (1.8% / 15.0% / 113) | 0.31 (2.5% / 8.3% / 119) | 0.25 (4.5% / 18.2% / 77) | 0.32 (8.7% / 27.0% / 476) |
| `core_trend`, flat cut | 0.20 (3.2% / 16.2% / 202) | 0.13 (1.9% / 14.5% / 113) | 0.36 (2.9% / 8.0% / 119) | 0.29 (4.9% / 17.1% / 77) | 0.32 (10.0% / 31.0% / 521) |

| Pass mark | Needed | Result | |
|---|---|---|---|
| RSI better | 4 of 5 | 2 of 5 | Failed |
| All strategies better | 14 of 20 | 8 of 20 | Failed |
| Return given up, per year | at most 1 point | 1.66 points | Failed |
| Better than the flat cut | 11 of 20 | 6 of 20 | Failed |

- The largest fall was 6.8 points smaller on average, but the flat cut kept a better ratio in most pairs: the smaller falls come from investing less, not from choosing where.
- **How sure:** in 400 reshuffles in blocks of 21 days, the rule was at least 90% sure to be better in 1 pair (RSI on D) and at least 90% sure to be worse in 2.
- **Neighbours**, pairs better than today: target 10% 9 of 20, target 20% 11, 21 days 11, 126 days 6. None reaches 14.

## Data gaps

- **The owner's own stocks (VTI, SPY, IWM, XLF, VB) were not tested as a list**: no source for VTI, IWM and VB is reachable here.
- Index prices leave out dividends. Set S holds only companies that survived. The same five sets were used in earlier studies, so they are not fresh evidence.
- Daily closing prices only, so a fall and recovery within one day is invisible.

The protocol, scripts and raw output are in the Trader project's shared files under `idea-tests/`, not in this repository.
