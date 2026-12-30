# Which way of choosing strategies fits the owner's goal

Evidence for REQ-007, 2026-12-30. The goal: the highest ratio of profit to loss within the owner's risk limit. Not a promise of future results.

## How it was tested

- **Rule set beforehand:** keep an approach only if its ratio (yearly return divided by largest fall) beats both buy and hold and RSI in at least 4 of 5 price sets, with falls of at most 20% in at least 4.
- **Engine:** `replay()` at commit `3f55e5c` with 25% of cash per buy, 80% invested at most, an 8% stop-loss (none for buy and hold), 0.1% limit offset and the assumed 0.05% spread. Switching cost 0.25%. The first 756 days of each set are not counted.
- **Prices**, from PyPI packages, each scaled to start at $50: **L** S&P 500 and Dow 1950 to 2010, **D** S&P 500 and Nasdaq 1999 to 2018, **M** SPY EFA XLE XLK TLT 2008 to 2016, **F** MTUM QUAL SIZE USMV VLUE 2014 to 2022, **S** AAPL BBY HD KO PEP 1990 to 2022 (companies known to have lasted). The owner's own stocks were not available.

## Results: ratio (return per year / largest fall)

| | L | D | M | F | S |
|---|---|---|---|---|---|
| Buy and hold, no limits | 0.12 (6.6% / 56%) | 0.11 (6.0% / 56%) | 0.43 (6.3% / 15%) | 0.28 (10.0% / 36%) | 0.24 (15.6% / 64%) |
| RSI 21, 35, 65 (running now) | 0.01 (0.3% / 25%) | 0.03 (0.6% / 19%) | 0.19 (2.2% / 12%) | 0.00 (0.1% / 27%) | 0.10 (2.9% / 30%) |
| Rules by market state | 0.10 (3.4% / 34%) | 0.15 (2.3% / 15%) | 0.18 (2.5% / 14%) | 0.38 (6.4% / 17%) | 0.08 (4.9% / 64%) |
| Last two years' best, today's score | 0.09 (2.8% / 33%) | 0.06 (1.0% / 16%) | 0.23 (3.0% / 13%) | -0.03 (-0.8% / 25%) | 0.16 (8.5% / 52%) |
| Last two years' best, by ratio | 0.01 (0.3% / 33%) | 0.05 (0.9% / 19%) | 0.30 (2.9% / 10%) | 0.04 (1.1% / 25%) | 0.12 (5.2% / 42%) |
| Equal blend of nine strategies | 0.13 (2.3% / 18%) | 0.14 (2.1% / 15%) | 0.28 (2.4% / 9%) | 0.24 (4.4% / 19%) | 0.34 (9.3% / 28%) |
| 60% held, 40% `trend_hold` | 0.11 (4.7% / 42%) | 0.12 (3.0% / 24%) | 0.29 (3.4% / 12%) | 0.38 (8.5% / 23%) | 0.32 (15.9% / 50%) |
| Machine-learning picker | 0.03 (1.6% / 51%) | 0.04 (0.8% / 21%) | 0.57 (5.5% / 10%) | 0.11 (1.9% / 17%) | 0.22 (10.3% / 48%) |
| `trend_hold` alone (reference) | 0.20 (3.4% / 17%) | 0.14 (2.8% / 20%) | 0.13 (1.6% / 12%) | 0.46 (7.6% / 16%) | 0.34 (12.6% / 37%) |

**Verdict: none of the approaches passed the rule.** `trend_hold` alone looked best, but it was tuned on 1999 to 2009 prices, which overlap D, and was a reference, not a candidate. Outside S, no approach was 90% sure to beat buy and hold's ratio.

## The 90% proof bar

How sure: the share of 400 reshuffles of the unseen days, in blocks of 21, in which the new setup has the better ratio.

| Bar | False alarms, 300 random price sets | Switches, 202 real five-year windows | Earned more the next year |
|---|---|---|---|
| Checks at `3f55e5c` | 8.0% | 24% | 65% |
| Also 80% sure and ratio above buy and hold | 4.0% | 16% | 62% |
| Also 90% sure and ratio above buy and hold | 2.7% | 10% | 55% |
| Also 95% sure and ratio above buy and hold | 2.3% | 4% | 67% (9 switches) |

It cuts false alarms by two thirds. It did not show better switches on real prices: the windows overlap and only 20 passed.

The finished checks (CLD-031, every style compared, ranked by ratio) gave 9 recommendations on 300 random price sets, 3.0%: 6 of 150 without a rise and 3 of 150 with a rise of 0.03% a day. Not repeated on real prices.

## The finished core style (CLD-032)

Through the real engine, with 35% of cash per buy and a 10% stop-loss, on the same five price sets. Ratio (return per year / largest fall):

| | L | D | M | F | S |
|---|---|---|---|---|---|
| Buy and hold | 0.12 (6.6% / 55%) | 0.11 (6.0% / 56%) | 0.43 (6.3% / 15%) | 0.28 (10.0% / 36%) | 0.24 (15.6% / 64%) |
| `trend_hold` | 0.19 (4.3% / 23%) | 0.14 (3.4% / 25%) | 0.10 (1.8% / 18%) | 0.39 (7.7% / 20%) | 0.29 (13.3% / 46%) |
| `core_trend`, 50% core | 0.17 (4.9% / 29%) | 0.17 (4.7% / 28%) | 0.65 (5.6% / 9%) | 0.37 (7.4% / 20%) | 0.29 (14.8% / 51%) |

It had a better ratio than buy and hold in all five and earned less a year in all five. Against `trend_hold` alone it was better in two, worse in two and level in one, and it fell further in three. A 70% core also beat buy and hold's ratio in all five, a 30% core in four; without a stop-loss the 50% core lost to buy and hold in M. These are the prices the idea was found on, so this is a reason to try it on paper, not proof.

## Suggested stocks

Picking 5 of 20 large US stocks each quarter from 1995 to 2022, against the average of all 20 over the next quarter: by past periods with the same market state +0.32% (t 0.5), by four-year ratio +0.63% (t 1.0), by six-month rise +0.87% (t 1.2). None is reliable, so suggestions are ideas for the owner and are never added automatically.
