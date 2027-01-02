# Options income: covered calls and cash-secured puts

Evidence for CLD-044, 2027-01-02. Not a promise of future results. **Verdict: not built. There is no evidence of an edge, and one contract does not fit a $10,000 account.**

A covered call sells someone the right to buy your stock at a set price. A cash-secured put sells them the right to sell you theirs. You receive money now, and in return give up large gains or must buy during a fall.

## 1. It does not fit the account

One contract is for 100 shares. The bot puts at most 25% in one stock, so with $10,000 that is $2,500, or a share price of $25 at most. SPY at about $680 (an assumption, not a quote) needs $68,000. This was one of the two conditions set beforehand, and it fails whatever the returns are.

## 2. What the published indexes show

Cboe publishes indexes that sell one-month options on the S&P 500 at the current price. These are their figures, dividends included:

| Period | | Return a year | Largest fall | Return per fall |
| --- | --- | --- | --- | --- |
| June 1986 to 2026 ([Cboe](https://cdn.cboe.com/resources/indices/factsheet/CboeGlobalIndices_BXM-Index.pdf)) | S&P 500 | 11.1% | 50.9% | 0.22 |
| | Covered calls (BXM) | 8.4% | 35.8% | 0.23 |
| 2007 to November 2026 ([OptionsPilot](https://optionspilot.app/blog/bxm-put-index-covered-calls-cash-secured-puts-historical-performance)) | S&P 500 | 10.7% | 55.3% | 0.19 |
| | Covered calls (BXM) | 5.9% | 40.1% | 0.15 |
| | Cash-secured puts (PUT) | 7.1% | 37.1% | 0.19 |

Falls are smaller, but the return drops about as much. A [2015 to 2025 study](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=7763620) found that a plain mix of stocks and Treasury bills did at least as well with smaller falls. Holding more cash is simpler.

## 3. Claude's own test: not enough evidence

- **Data:** S&P 500 and VIX closes, 2014 to 2018, the only years available here. Options last 21 trading days at prices 2% away, with 5% of each premium lost to the spread. Dividends and interest are left out.
- **Option prices are estimated** with the Black-Scholes formula and the VIX, because no real ones are available here.
- **Pass mark, set beforehand:** a better ratio than holding in at least 60% of three-year windows, on average, and at three assumed price levels. Five years hold only one such window, so this could not be judged.
- **The check against reality failed.** At the three planned price levels, at-the-money calls earned 4.1%, 6.1% and 8.2% a year. The published index earned about 3% without dividends. The estimates were too generous, so their good-looking results don't count.

With prices lowered until the check matched (done after seeing that result):

| 2014 to 2018 | Return a year | Largest fall | Return per fall |
| --- | --- | --- | --- |
| Holding | 6.5% | 19.8% | 0.33 |
| Covered call, 2% above | 6.4% | 17.7% | 0.36 |
| Cash-secured put, 2% below | 1.0% | 12.9% | 0.07 |

With prices slightly lower again, the covered call's ratio is 0.31. So the result depends on the assumed option price, which is no evidence of an edge.

## If it ever comes up again

- Robinhood's agent connection [can place options orders](https://robinhood.com/us/en/support/articles/trading-with-your-agent), so the connection is not what stops it.
- It would need real option prices for testing, an account that fits 100 shares within the limits, and new rules for assignment, expiry and early exercise.

Script, pass mark and full output: `options.py`, `PROTOCOL-3.txt` and `options.txt` in the project's shared files.
