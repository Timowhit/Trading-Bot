# Why the bot earns less than buy and hold, and what can be done

Study of 2026-12-26 for the owner's question: "There is still a large gap of missed out profit." Not an approved change to any limit.

## Answer

- **The investment limits explain a large part.** Five broad funds count as one group, so the bot buys at most 50% of the portfolio. Holding them all the time under that rule, with no signals at all, already gives up about 1.5 to 4 points a year.
- **RSI, the strategy running now, misses more.** It made 0.4% to 3.0% a year on the unseen periods.
- **The gap cannot be closed without larger falls.** Everything that earned clearly more also fell further, or did so in only some periods.

## How it was tested

- Rule fixed beforehand: keep a new strategy only if, in both main unseen periods, it earns at least 1 point a year more than RSI with a largest fall of at most 60% of buy and hold's.
- Engine: `run_backtest` in daily swing mode with the bot's limits (25% of cash per buy, 80% in total, 50% in similar stocks), 0.1% limit offset and the assumed 0.05% spread. $10,000. Idle cash earns nothing.
- Tuned on: S&P 500 (SPY), Dow and Nasdaq, December 1999 to 2009. 108 combinations of slow average, buffer and rebound, with and without a stop-loss or funds that are always held.
- Unseen: **A** 2010 to July 2016, SPY DIA XLF XLB XLK. **B** 2015 to 2022, five broad US stock funds (SIZE QUAL VLUE USMV MTUM). **C** 1960 to 1998, S&P 500 and Dow.
- Prices: files inside the PyPI packages `pandas_ta`, `arch`, `statsmodels`, `mlfinpy` and `skfolio`, each scaled to start at $50. **VTI, IWM and VB could not be tested here**; the hosted bot tests them. Only `pandas_ta`'s SPY and `skfolio`'s funds include dividends.

## Results: return per year / largest fall / closed trades

| | A 2010-2016 | B 2015-2022 | C 1960-1998 |
|---|---|---|---|
| Buy and hold | 8.6% / 21.5% | 9.2% / 35.6% | 7.5% / 46.5% |
| Always hold, within the bot's limits | 4.7% / 9.5% / 0 | 5.4% / 24.7% / 0 | 6.0% / 30.8% / 0 |
| RSI (running now: 21, 35, 65, 8% stop) | 3.0% / 10.3% / 31 | 0.5% / 22.8% / 40 | 0.4% / 25.5% / 104 |
| `trend_hold` (200, 5%, 8%), added | 1.7% / 15.9% / 46 | 4.2% / 11.9% / 55 | 3.6% / 17.0% / 111 |
| The same with one fund always held | 3.0% / 11.6% / 40 | 5.5% / 18.5% / 27 | 4.5% / 21.7% / 48 |
| `trend_hold`, similar-stock limit 80% | 2.7% / 18.3% / 61 | 5.2% / 15.3% / 69 | 3.6% / 17.0% / 111 |
| RSI, similar-stock limit 80% | 3.8% / 12.3% / 35 | 0.4% / 27.6% / 45 | 0.4% / 25.5% / 104 |
| Always hold, similar-stock limit 80% | 6.6% / 15.6% / 0 | 7.4% / 31.3% / 0 | 6.0% / 30.8% / 0 |

C has two stocks, so 25% of the cash per buy keeps it under both limits.

- **Sensitivity:** slow averages of 150 to 250, buffers of 3% to 7% and rebounds of 0 to 10% gave 1.7% to 2.5% in A, 3.6% to 4.7% in B and 3.1% to 3.8% in C. In C some of them fell 28% instead of 17%. With one fund always held, the choice of fund moved the return between 2.1% and 3.6% in A and between 3.9% and 5.5% in B; the table shows the first by name, which was the best one in B.
- **The bot's own quarterly test, with `trend_hold` added to the choices:** A fell from 2.5% to 0.8% a year, B rose from -0.9% to 0.4%, C rose from 0.4% to 2.0%. It would not have recommended a switch at the end of any of them. On 60 sets of random prices it gave 10 false recommendations, against 11 before.

## Verdict

`trend_hold` **failed the rule**: it did better than RSI in B and C and worse in A, a calm climb with sharp dips. It is not a proven replacement. It is offered as one more choice for the bot's own test, which switches only if it wins on the owner's funds.

## Left for the owner

- Raising the similar-stock limit is the most direct way to capture more, and falls grow with it. **Decided 2026-12-26:** raised to 80% (SHR-008).
- Always holding one fund earned 0.9 to 1.3 points a year more than `trend_hold` alone, as tabled, with larger falls in B and C. The engine can do it with a small change. Not built.
