# Longer holding styles and suggested stocks: what past prices say

Evidence for REQ-005, 2026-12-26. Not a promise of future results, and no reason by itself to change a default.

## How it was tested

- The settings were chosen before looking at any result and not tuned: mid-term 126 days with a 3% buffer, long-term 252 days with 5%.
- Engine: `replay()` in daily mode with the bot's default limits (25% of cash per buy, 80% invested, 80% in stocks that move together), 0.1% limit offset, the assumed 0.05% spread, $10,000. The first 253 days only warm up and are not counted.
- **A** 2009 to July 2016: SPY DIA XLF XLB XLK. **B** 2015 to 2022: five US stock funds (MTUM QUAL SIZE USMV VLUE). **D** 2000 to 2018: S&P 500 and Nasdaq. **S1** 1991 to 1999 and **S2** October 2012 to 2022: AAPL BBY HD KO PEP.
- Prices: files in the PyPI packages `mlfinpy`, `skfolio` and `arch`, each scaled to start at $50. S1 and S2 are companies known today to have done well, so those columns flatter everything.

## Results: return per year / largest fall / closed trades

| | A | B | D | S1 | S2 |
|---|---|---|---|---|---|
| Owning everything, no limits | 11.3% / 29% | 9.2% / 36% | 2.7% / 68% | 42.3% / 42% | 17.7% / 35% |
| Buy and hold style, no stop-loss | 7.9% / 19% / 0 | 8.1% / 31% / 0 | 1.6% / 37% / 0 | 40.8% / 48% / 0 | 16.8% / 33% / 0 |
| Buy and hold style, 5% stop-loss | 9.1% / 25% / 66 | 7.7% / 30% / 2 | 2.5% / 39% / 20 | 37.4% / 39% / 15 | 15.4% / 33% / 9 |
| Long-term, 5% stop-loss | 5.1% / 14% / 23 | 4.2% / 21% / 29 | 2.6% / 13% / 22 | 18.2% / 25% / 66 | 8.1% / 22% / 54 |
| Mid-term, 5% stop-loss | 4.3% / 18% / 73 | 4.1% / 17% / 64 | 1.7% / 26% / 68 | 18.2% / 23% / 156 | 8.6% / 15% / 104 |
| RSI 21, 35, 65 with 8% stop-loss (running now) | 4.5% / 15% / 62 | 1.1% / 27% / 52 | 0.0% / 25% / 51 | 4.2% / 30% / 82 | 5.1% / 21% / 69 |

- **Sensitivity:** mid-term with 100 or 150 days and long-term with 200 or 300 days, without a stop-loss, gave 3.3% to 4.7% in B, 1.2% to 2.7% in D and 2.6% to 4.7% in A.
- **Stop-loss:** for mid-term and long-term, a 5%, 8%, 20% or no stop-loss changed the return by less than 1 point a year in every period. For buy and hold it moved it by up to 4 points, in both directions.

## Verdict

Mid-term and long-term fell less than owning everything and earned less in every period. They beat RSI in four of five periods, long-term in all five. Buy and hold earned the most in four of five, with the largest falls in all of them. Choosing between them is a choice about how large a fall the owner can live with.

## Suggested stocks

The ranking was replayed on 20 large companies for 28 five-year windows ending 1994 to 2021: rank on the earlier years, look at the last. Windows overlap, and all 20 companies survived, so this is weak evidence.

| Strategy | Windows with picks | Picks, last year | All 20, last year | Picks did better in |
|---|---|---|---|---|
| Mid-term | 25 | 18.4% | 11.5% | 16 |
| Long-term | 25 | 17.4% | 13.6% | 14 |
| Buy and hold | 22 | 21.5% | 19.9% | 12 |
| RSI | 25 | 3.9% | 5.2% | 9 |

It may help a little for the longer styles and not for RSI. That is why the page shows this comparison with every search. Funds were not part of this check.
