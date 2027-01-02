# Buying and selling in steps

Evidence for CLD-039, 2027-01-02. Not a promise of future results. **Verdict: failed the pass mark. Not recommended, and nothing in the bot changed.**

## How it was tested

- **Rule:** three equal parts, 5 trading days apart. A signal starts the steps, and they go on until the strategy says the opposite. A part is a third of what today's rule would spend. The stop-loss still sells everything at once, and every money limit stays.
- **Pass mark, set beforehand:** a better ratio (yearly return divided by largest fall) than today for RSI in at least 4 of 5 price sets, in at least 14 of all 20 pairs, and at most 1 point a year less return on average.
- **Engine:** `replay()` with $10,000, 25% of cash per buy, 80% invested at most, 80% in similar stocks, an 8% stop-loss, 0.1% limit offset and the assumed 0.05% spread. The first 253 days are not counted. With one part instead of three, the test gives exactly today's results in all 20 pairs.
- **Prices**, from PyPI packages, each scaled to start at $50: **L** S&P 500 and Dow 1950 to 2010, **D** S&P 500 and Nasdaq 1999 to 2018, **M** SPY EFA XLE XLK TLT 2008 to 2016, **F** MTUM QUAL SIZE USMV VLUE 2014 to 2022, **S** AAPL BBY HD KO PEP 1990 to 2022 (companies known to have lasted).
- **Strategies:** RSI 21, 35, 65 (the paper setup), `trend_hold`, mid-term and long-term. `core_trend` is left out because it already trades in parts.

## Results: ratio (return per year / largest fall / sales)

| | L | D | M | F | S |
|---|---|---|---|---|---|
| Buy and hold | 0.12 (6.7% / 55.5%) | 0.04 (2.7% / 67.8%) | 0.37 (7.3% / 19.7%) | 0.26 (9.2% / 35.6%) | 0.29 (18.5% / 64.0%) |
| RSI, today | 0.02 (0.4% / 24.9% / 148) | 0.00 (0.0% / 25.0% / 51) | 0.36 (4.1% / 11.5% / 39) | 0.04 (1.1% / 27.1% / 45) | 0.11 (3.3% / 29.6% / 184) |
| RSI, in steps | 0.02 (0.4% / 21.3% / 261) | 0.02 (0.6% / 26.5% / 102) | 0.30 (4.0% / 13.5% / 92) | 0.05 (0.9% / 17.0% / 86) | 0.09 (2.1% / 23.1% / 270) |
| `trend_hold`, today | 0.20 (3.4% / 17.3% / 170) | 0.10 (2.1% / 20.7% / 90) | 0.20 (2.5% / 12.1% / 101) | 0.36 (5.9% / 16.4% / 69) | 0.37 (13.7% / 37.4% / 551) |
| `trend_hold`, in steps | 0.17 (3.3% / 19.0% / 338) | 0.11 (2.5% / 23.2% / 166) | 0.22 (2.8% / 13.0% / 180) | 0.26 (5.1% / 19.3% / 128) | 0.44 (12.8% / 29.4% / 743) |
| Mid-term, today | 0.16 (2.9% / 18.4% / 144) | 0.07 (1.8% / 23.9% / 62) | 0.13 (1.6% / 12.3% / 74) | 0.22 (3.8% / 17.1% / 59) | 0.38 (11.5% / 30.5% / 333) |
| Mid-term, in steps | 0.14 (2.9% / 20.7% / 317) | 0.12 (2.3% / 18.3% / 112) | 0.19 (2.1% / 11.4% / 138) | 0.21 (3.9% / 18.2% / 110) | 0.36 (10.8% / 29.9% / 495) |
| Long-term, today | 0.14 (3.0% / 21.2% / 62) | 0.17 (2.4% / 14.5% / 22) | 0.25 (2.7% / 10.4% / 27) | 0.21 (4.4% / 20.7% / 27) | 0.23 (11.8% / 50.9% / 154) |
| Long-term, in steps | 0.14 (2.5% / 17.9% / 155) | 0.15 (2.4% / 15.7% / 47) | 0.22 (2.8% / 12.7% / 60) | 0.20 (4.6% / 23.0% / 66) | 0.34 (14.6% / 43.3% / 252) |

| Pass mark | Needed | Result | |
|---|---|---|---|
| RSI better | 4 of 5 | 2 of 5 | Failed |
| All strategies better | 14 of 20 | 9 of 20 | Failed |
| Return given up, per year | at most 1 point | none (0.05 points more) | Passed |

- **How sure:** in 400 reshuffles in blocks of 21 days, steps were at least 90% sure to be better in 2 pairs and to be worse in none.
- **Neighbours**, pairs better than today: 2 parts 11 of 20, 4 parts 10, 2 days apart 9, **10 days apart 15**, only buying in steps 10, only selling in steps 5.

## The one neighbour that looked good

Three parts 10 days apart would have met all three marks. One good result among six neighbours can be luck, so it got one more test, with its own mark written first, on 15 large US stocks from 1990 to 2022 that none of these five sets contain.

| Mark | Needed | Result | |
|---|---|---|---|
| RSI better | 2 of 3 | 1 of 3 | Failed |
| All strategies better | 9 of 12 | 8 of 12 | Failed |
| Return given up, per year | at most 1 point | none (0.37 points more) | Passed |

It failed narrowly. Slower steps may help the trend strategies a little and did not reliably help RSI: not enough evidence to build it.

## Data gaps

- The owner's own stocks (VTI, SPY, IWM, XLF, VB) were not tested as a list: no source for VTI, IWM and VB is reachable here.
- Index prices leave out dividends. The stocks are companies that survived. Daily closing prices only.

The protocol, scripts and raw output are in the Trader project's shared files under `idea-tests/` (`PROTOCOL-2.txt`), not in this repository.
