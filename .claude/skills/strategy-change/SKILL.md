---
name: strategy-change
description: Use when adding, tuning, comparing or judging a trading strategy, preset, position size or risk rule, or when asked whether a strategy makes money.
argument-hint: '[strategy, setting or question]'
---

# Strategy change

Subject: $ARGUMENTS. Read `docs/architecture/trading-engine.md` first. The aim is a true answer, not a good-looking one.

## 1. State the idea before looking at results

- What market behavior should make this work, and when should it fail?
- Which symbols, period, timeframe and settings will decide it? What result would make you drop it?
- Fix these before running anything. Choosing them after seeing results is how noise becomes a strategy.

## 2. Build it once, for live and backtest

- Signals in `tradingbot/strategy.py`, built by `make_strategy()`; sizing and exits in `tradingbot/engine.py` and `tradingbot/risk.py`.
- A signal uses only prices up to now. Return `WAIT` until there is enough history.
- Refuse settings that can never trigger or that contradict each other.
- Do not loosen a default risk limit without the owner's approval.

## 3. Test the behavior

- A published or hand-worked example for the indicator, with the numbers in the test.
- Each signal, exact thresholds, flat prices, a gap, too little history, a missing price.
- Live equals backtest, day by day: extend the parity test in `tests/test_swing.py`.

## 4. Measure honestly

- Tune on the earlier part of the history; report on the later part you did not touch.
- Compare with buy-and-hold and with the current strategy, on the same data, after costs, with the live risk settings.
- Try neighbouring settings and more than one market period.
- No real price data available? Say the result is NOT RUN on real prices. Synthetic prices only show that the code works.

## 5. Report

```
Idea and decision rule set beforehand:
Data: symbols, period, bar size, source; which part was held out
Settings and command to reproduce:
| | Strategy | Buy and hold | Current strategy |
| Return / max drawdown / trades / win rate | … |
Sensitivity: neighbouring settings and other periods
Limits: what the backtest does not model
Verdict: keep, reject, or not enough evidence
```

Too few trades, or a result that depends on one setting or one period, is "not enough evidence". Changing what the bot trades by default is the owner's decision.
