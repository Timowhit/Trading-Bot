# Do the market-mood rules say anything useful?

Evidence for CLD-038, 2027-01-01. Not a promise of future results. **Verdict: failed the pass mark. The moods should not pick a preset automatically. Nothing in the bot changed.**

## How it was tested

- **Rules:** `classify()` in `tradingbot/presets.py` at commit `5363aa8`, as it is, once a day at the close of the S&P 500. The weekly change is over 5 trading days.
- **Periods:** 1950 to 1979, 1980 to 1998, 1999 to 2018. Prices from the PyPI packages `statsmodels` and `arch`.
- **Pass mark, set beforehand:** all four checks below in the last period and in at least one earlier one. How sure: 1,000 reshuffles in blocks of 63 days.

## Results

| Check | Needed | 1950-1979 | 1980-1998 | 1999-2018 |
|---|---|---|---|---|
| Next 21 days, after "bullish" minus after "bearish" | above 0, 90% sure | +0.21% (66%) | -0.93% (2%) | -1.21% (0%) |
| Movement in the next 21 days after "volatile", against other days | 25% higher | +89% | +88% | +118% |
| Days between changes of mood | 10 or more | 2.9 | 2.3 | 2.0 |
| Ratio when in cash after "bearish" and "volatile" days, 0.125% per switch | above buy and hold | 0.13 (5.3% / 40.5%) | 0.20 (6.4% / 32.2%) | -0.07 (-5.4% / 82.2%) |
| Buy and hold, for comparison | | 0.13 (6.4% / 48.2%) | 0.40 (13.6% / 33.5%) | 0.06 (3.4% / 56.8%) |

Brackets in the last two rows: return per year / largest fall. 1950 to 1979 fails the last check before rounding.

- **Only "volatile" means what it says**, and it is rare: 67, 88 and 221 days. Large moves tend to be followed by large moves.
- **"Bullish" and "bearish" had the wrong sign since 1980:** prices rose more after "bearish" days.
- **The mood changes every 2 to 3 days**, so following it would mean swapping the stock list about 90 to 120 times a year.
- Without costs, stepping aside beat buy and hold only in 1950 to 1979 and was about level in 1980 to 1998.

## Data gaps

- **VIXY is not available here.** The main test leaves its level at 20, as the app does without a VIXY quote. For 2014 to 2018 VIXY's move was assumed to be 0.45 times that of VIX, leaving out 45 days without a VIX value. With it "volatile" covered 34 days instead of 16, and the same three checks failed.
- **The presets themselves were not tested:** there are no prices here for most of their funds. This tests the moods, not the stock lists.
- The app can read the mood at any time of day; the test reads it at the close. Index prices leave out dividends.

## Left for the owner

The Strategy page still suggests a preset from these moods, and nothing applies one without the owner pressing a button. Wording that stops short of a forecast, or a suggestion based only on "volatile", would be honest options. Not built.

The protocol, scripts and raw output are in the Trader project's shared files under `idea-tests/`, not in this repository.
