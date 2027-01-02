# A trailing stop-loss

Evidence for CLD-037, 2027-01-01. Not a promise of future results. **Verdict: failed the pass mark. Not recommended, and nothing in the bot changed.**

## How it was tested

- **Rule:** sell when the price is 8% below its highest close since the buy, in place of 8% below the average cost.
- **Pass mark, set beforehand:** a better ratio (yearly return divided by largest fall) than today's stop-loss for RSI in at least 4 of 5 price sets, in at least 14 of all 20 pairs, and at most 1 point a year less return on average.
- **Engine:** `replay()` at commit `5363aa8` with $10,000, 25% of cash per buy, 80% invested at most, 80% in similar stocks, an 8% stop-loss, 0.1% limit offset and the assumed 0.05% spread. The first 253 days are not counted. The rule was added only inside the test script; the bot's code is unchanged.
- **Prices**, from PyPI packages, each scaled to start at $50: **L** S&P 500 and Dow 1950 to 2010, **D** S&P 500 and Nasdaq 1999 to 2018, **M** SPY EFA XLE XLK TLT 2008 to 2016, **F** MTUM QUAL SIZE USMV VLUE 2014 to 2022, **S** AAPL BBY HD KO PEP 1990 to 2022 (companies known to have lasted).
- **Strategies:** RSI 21, 35, 65 (the paper setup), `trend_hold`, mid-term and `core_trend`, each with its default settings: 20 strategy and price-set pairs.

## Results: ratio (return per year / largest fall / closed trades)

| | L | D | M | F | S |
|---|---|---|---|---|---|
| Buy and hold | 0.12 (6.7% / 55.5%) | 0.04 (2.7% / 67.8%) | 0.37 (7.3% / 19.7%) | 0.26 (9.2% / 35.6%) | 0.29 (18.5% / 64.0%) |
| RSI, today | 0.02 (0.4% / 24.9% / 148) | 0.00 (0.0% / 25.0% / 51) | 0.36 (4.1% / 11.5% / 39) | 0.04 (1.1% / 27.1% / 45) | 0.11 (3.3% / 29.6% / 184) |
| RSI, new rule | 0.02 (0.5% / 26.9% / 186) | 0.12 (1.5% / 12.3% / 64) | 0.44 (4.4% / 9.9% / 54) | 0.06 (1.5% / 26.8% / 56) | 0.05 (1.4% / 28.3% / 220) |
| `trend_hold`, today | 0.20 (3.4% / 17.3% / 170) | 0.10 (2.1% / 20.7% / 90) | 0.20 (2.5% / 12.1% / 101) | 0.36 (5.9% / 16.4% / 69) | 0.37 (13.7% / 37.4% / 551) |
| `trend_hold`, new rule | 0.18 (3.1% / 17.0% / 228) | 0.10 (1.9% / 18.4% / 124) | 0.20 (2.6% / 12.6% / 135) | 0.28 (4.3% / 15.6% / 94) | 0.27 (9.8% / 36.7% / 1009) |
| Mid-term, today | 0.16 (2.9% / 18.4% / 144) | 0.07 (1.8% / 23.9% / 62) | 0.13 (1.6% / 12.3% / 74) | 0.22 (3.8% / 17.1% / 59) | 0.38 (11.5% / 30.5% / 333) |
| Mid-term, new rule | 0.17 (2.8% / 17.1% / 196) | 0.07 (1.6% / 21.2% / 96) | 0.06 (0.9% / 14.2% / 107) | 0.18 (2.9% / 16.5% / 83) | 0.43 (9.9% / 22.8% / 746) |
| `core_trend`, today | 0.17 (4.1% / 23.9% / 202) | 0.12 (3.0% / 25.5% / 113) | 0.35 (3.8% / 10.7% / 119) | 0.31 (6.0% / 19.3% / 79) | 0.40 (15.5% / 39.1% / 661) |
| `core_trend`, new rule | 0.17 (3.0% / 17.5% / 277) | 0.08 (1.6% / 19.9% / 162) | 0.20 (2.6% / 13.1% / 163) | 0.23 (4.2% / 17.7% / 118) | 0.25 (9.9% / 39.3% / 1115) |

| Pass mark | Needed | Result | |
|---|---|---|---|
| RSI better | 4 of 5 | 4 of 5 | Passed |
| All strategies better | 14 of 20 | 8 of 20 | Failed |
| Return given up, per year | at most 1 point | 1.02 points | Failed |

- It helped RSI in four sets and hurt it in S. It hurt the trend strategies most: they already leave a falling trend, and the closer stop sells on dips and buys back.
- **How sure:** in 400 reshuffles in blocks of 21 days, it was at least 90% sure to be better in 1 pair (RSI on D) and at least 90% sure to be worse in 3.
- **Neighbours**, pairs better than today: 5% 2 of 20, 12% 11, 15% 13. None reaches 14.
- **Added after seeing these results:** a wider stop may be what helps, not the trailing. Against a fixed stop of the same width, the trailing one was better in 9 of 20 pairs at 12% and 13 of 20 at 15%, and earned 0.46 and 0.16 points a year less.

## Data gaps

- **The owner's own stocks (VTI, SPY, IWM, XLF, VB) were not tested as a list**: no source for VTI, IWM and VB is reachable here.
- Index prices leave out dividends. Set S holds only companies that survived. The same five sets were used in earlier studies, so they are not fresh evidence.
- Daily closing prices only, so a fall and recovery within one day is invisible.

The protocol, scripts and raw output are in the Trader project's shared files under `idea-tests/`, not in this repository.
