"""Preferences and walk-forward testing (tradingbot/preferences.py, optimizer.py)."""

import datetime as dt
import math
import random

import pytest

from tradingbot import optimizer
from tradingbot.optimizer import chance_better, evaluate, fold_starts, measure, replay, to_bars
from tradingbot.preferences import (
    HORIZONS,
    RISK_PROFILES,
    candidates,
    default_preferences,
    drawdown_limit,
    preferences_from,
    score,
    validate_preferences,
)
from tradingbot.settings import SettingsFile, default_settings, validate_risk_settings
from tradingbot.strategy import STRATEGIES


def trading_days(count, start=dt.date(2021, 1, 4)):
    days = []
    while len(days) < count:
        if start.weekday() < 5:
            days.append(start)
        start += dt.timedelta(days=1)
    return days


def waves(count=1260, seed=1):
    """Long up and down swings with noise: trend following should beat holding here."""
    rng = random.Random(seed)
    prices, price = [], 100.0
    for i in range(count):
        price *= 1 + 0.006 * math.sin(i / 10) + rng.gauss(0, 0.004)
        prices.append(price)
    return list(zip(trading_days(count), prices))


def noise(count=900, seed=1):
    rng = random.Random(seed)
    prices, price = [], 100.0
    for _ in range(count):
        price *= 1 + rng.gauss(0, 0.01)
        prices.append(price)
    return list(zip(trading_days(count), prices))


def swing_settings(**changes):
    return {**default_settings(), 'timeframe': 'swing', **changes}


# ---------------- preferences ----------------


def test_missing_preferences_are_filled_in():
    assert validate_preferences(None) == (default_preferences(), None)
    prefs, error = validate_preferences({'risk_tolerance': 'aggressive', 'strategies': ['macd', 'sma', 'macd']})
    assert error is None and prefs['horizon'] == 'any'
    assert prefs['goal'] == 'ratio' and prefs['confidence'] == 0.9 and prefs['decide_every'] == 'quarter'
    assert prefs['strategies'] == ['sma', 'macd']
    assert validate_preferences({'strategies': list(STRATEGIES)})[0]['strategies'] is None  # all, also later ones


@pytest.mark.parametrize(
    'bad',
    [
        'aggressive',
        {'risk_tolerance': 'yolo'},
        {'risk_tolerance': ['balanced']},
        {'horizon': None},
        {'max_drawdown_pct': 0},
        {'max_drawdown_pct': 'ten'},
        {'max_drawdown_pct': float('nan')},
        {'strategies': []},
        {'strategies': ['sma', 'astrology']},
        {'strategies': [['sma']]},
        {'favourite_color': 'green'},
        {'goal': 'get rich'},
        {'decide_every': 'hour'},
        {'confidence': 0.4},
        {'confidence': 1},
        {'confidence': float('nan')},
        {'confidence': 'very'},
    ],
)
def test_bad_preferences_are_refused_and_never_used(bad):
    prefs, error = validate_preferences(bad)
    assert prefs is None and error
    assert validate_risk_settings({**default_settings(), 'preferences': bad}) == error
    assert preferences_from({'preferences': bad}) == default_preferences()


@pytest.mark.parametrize('risk', RISK_PROFILES)
@pytest.mark.parametrize('horizon', HORIZONS)
def test_every_candidate_is_a_valid_swing_setup(risk, horizon):
    tested = candidates({**default_preferences(), 'risk_tolerance': risk, 'horizon': horizon})
    assert len(tested) >= 10
    for changes in tested:
        assert changes['timeframe'] == 'swing'
        assert validate_risk_settings({**default_settings(), **changes}) is None


@pytest.mark.parametrize('risk, cores', [('conservative', set()), ('balanced', set()), ('aggressive', {0.5})])
def test_the_core_follows_the_risk_level(risk, cores):
    tested = candidates({**default_preferences(), 'risk_tolerance': risk})
    assert {c['core_pct'] for c in tested if c['strategy'] == 'core_trend'} == cores


def test_the_core_style_is_not_tested_for_a_real_account():
    settings = swing_settings(preferences={'risk_tolerance': 'aggressive', 'strategies': ['core_trend', 'rsi']})
    paper, live = (evaluate({'X': waves()}, {**settings, 'trading_mode': mode}) for mode in ('paper', 'live'))
    assert paper['setups_tested'] - live['setups_tested'] == 6


def test_candidates_respect_the_strategy_choice():
    tested = candidates({**default_preferences(), 'strategies': ['rsi']})
    assert tested and {c['strategy'] for c in tested} == {'rsi'}


def test_score_depends_on_risk_tolerance():
    """A bold and a steady result rank differently for different people."""
    bold, steady = (0.20, 0.30), (0.08, 0.05)
    careful = {**default_preferences(), 'goal': 'balance', 'risk_tolerance': 'conservative'}
    daring = {**careful, 'risk_tolerance': 'aggressive'}
    assert score(*steady, careful) > score(*bold, careful)
    assert score(*bold, daring) > score(*steady, daring)
    assert drawdown_limit({**careful, 'max_drawdown_pct': 0.25}) == 0.25


def test_the_default_goal_ranks_by_return_per_fall_within_the_limit():
    prefs = default_preferences()  # balanced: falls up to 20%
    assert score(0.10, 0.20, prefs) == pytest.approx(0.5)
    assert score(0.08, 0.10, prefs) > score(0.10, 0.20, prefs)  # less profit, but much less fall
    assert score(0.30, 0.40, prefs) == pytest.approx(0.75 / 4)  # past the limit: the ratio no longer counts in full
    assert score(0.01, 0.0, prefs) == pytest.approx(0.5)  # a setup that hardly traded has no endless ratio
    assert score(0.0, 0.0, prefs) == 0 and score(-0.1, 0.5, prefs) < 0


def test_any_holding_time_compares_every_style():
    tested = candidates({**default_preferences(), 'horizon': 'any', 'risk_tolerance': 'aggressive'})
    assert {c['strategy'] for c in tested} == set(STRATEGIES)
    assert len({tuple(sorted(c.items())) for c in tested}) == len(tested)


OLD = ['sma', 'rsi', 'bollinger', 'sma_cross', 'macd', 'trend_hold']


@pytest.mark.parametrize(
    'saved, horizon, strategies',
    [
        ({'horizon': 'weeks', 'strategies': OLD}, 'any', None),  # never touched: the new defaults
        ({'horizon': 'days', 'strategies': ['rsi']}, 'days', ['rsi']),  # the user's own choices stay
        ({'goal': 'ratio', 'horizon': 'weeks', 'strategies': OLD}, 'weeks', OLD),  # picked since
    ],
)
def test_preferences_saved_before_goals_existed(tmp_path, saved, horizon, strategies):
    file = SettingsFile(str(tmp_path / 's.json'))
    file.save({**default_settings(), 'preferences': {'risk_tolerance': 'aggressive', 'max_drawdown_pct': 0.3, **saved}})
    file.update(check_interval=60)  # rewriting the file keeps the answer
    prefs = preferences_from(file.load())
    assert (prefs['horizon'], prefs['strategies']) == (horizon, strategies)
    assert (prefs['risk_tolerance'], prefs['max_drawdown_pct']) == ('aggressive', 0.3)


# ---------------- walk-forward ----------------


def test_how_sure_a_test_is():
    prefs = default_preferences()
    rng = random.Random(3)
    returns = [rng.gauss(0.0005, 0.01) for _ in range(750)]
    assert chance_better(returns, returns, prefs) == 0  # the same is not better
    assert chance_better([r + 0.002 for r in returns], returns, prefs) > 0.99
    assert chance_better([r - 0.002 for r in returns], returns, prefs) < 0.01
    slightly = [r + rng.gauss(0.0001, 0.01) for r in returns]
    assert 0.05 < chance_better(slightly, returns, prefs) < 0.95
    assert optimizer._fit(returns, prefs) == pytest.approx(measure(returns, prefs)['score'])


def test_a_switch_needs_the_confidence_and_a_better_ratio_than_holding():
    prefs = default_preferences()
    good, held = ({**measure([0.001] * 9, prefs), **change} for change in ({'ratio': 0.6}, {'ratio': 0.5}))
    folds = [{'return': 0.1, 'current_return': 0.0}] * 4

    def failed(chance, **held_changes):
        checks = optimizer._checks(good, {**held, **held_changes}, held, folds, 50, prefs, chance)
        return [c['key'] for c in checks if not c['passed']]

    assert failed(0.9) == []
    assert failed(0.89) == ['current']
    # Buying and holding fell past the limit, so its score is low, but its ratio is still the better one
    assert failed(0.95, ratio=0.7, score=0.0) == ['buy_and_hold']


def test_measure_matches_hand_calculation():
    stats = measure([0.10, -0.50, 0.0, 1.0], default_preferences())
    assert stats['total_return'] == pytest.approx(0.10)
    assert stats['max_drawdown'] == pytest.approx(0.50)


def test_quarters_are_unseen_and_end_on_the_newest_day():
    starts = fold_starts(900)
    assert starts[0] >= optimizer.TRAIN_DAYS
    assert starts[-1] + optimizer.TEST_DAYS == 900
    assert all(b - a == optimizer.TEST_DAYS for a, b in zip(starts, starts[1:]))


def test_a_pick_never_uses_prices_from_the_quarter_it_is_judged_on():
    """Change every price from one quarter on: earlier results and that quarter's pick stay the same."""
    history = waves()
    cut = fold_starts(len(history))[3]
    changed = history[:cut] + [(day, 500 - i % 7 * 40) for i, (day, _) in enumerate(history[cut:])]
    before = evaluate({'X': history}, swing_settings())['folds']
    after = evaluate({'X': changed}, swing_settings())['folds']
    assert before[:3] == after[:3]
    assert before[3]['picked'] == after[3]['picked']
    assert before[3]['return'] != after[3]['return']


def test_replay_returns_add_up_to_the_backtest():
    from tradingbot.backtest import run_backtest

    bars = to_bars({'A': waves(300, 1), 'B': waves(300, 2)}, ['A', 'B'])
    settings = swing_settings(strategy='sma_cross')
    track = replay(bars, settings)
    result = run_backtest(bars, {**settings, 'max_daily_loss_pct': 0}, optimizer.STARTING_CASH)
    assert len(track.returns) == 300
    assert result['round_trips'] > 0
    assert optimizer.growth(track.returns)[-1] == pytest.approx(
        result['final_equity'] / optimizer.STARTING_CASH, rel=1e-4
    )


def test_recommends_a_clearly_better_strategy():
    # Mean reversion with a buffer it never crosses: the current strategy does nothing
    settings = swing_settings(swing_buffer=0.5, preferences={'risk_tolerance': 'aggressive'})
    run = evaluate({'X': waves()}, settings)
    assert run['verdict'] == 'switch', run['summary']
    assert all(c['passed'] for c in run['checks'])
    changes = run['recommendation']['changes']
    assert changes['strategy'] in ('sma_cross', 'macd')
    assert validate_risk_settings({**settings, **changes}) is None
    # Once applied, the same data gives no further advice
    assert evaluate({'X': waves()}, {**settings, **changes})['verdict'] == 'keep'


def test_random_prices_rarely_produce_a_recommendation():
    """There is nothing to find in noise, so advice here is a false alarm."""
    verdicts = [evaluate({'X': noise(seed=seed)}, swing_settings())['verdict'] for seed in range(20)]
    assert verdicts.count('switch') <= 2


def test_too_little_history_gives_no_advice():
    run = evaluate({'X': waves(700)}, swing_settings())
    assert run['verdict'] == 'insufficient_data' and run['recommendation'] is None
    assert evaluate({}, swing_settings())['verdict'] == 'insufficient_data'


def test_intraday_strategy_is_not_judged_on_daily_prices():
    run = evaluate({'X': waves()}, default_settings())
    assert run['current']['comparable'] is False and run['current']['stats'] is None
    assert 'current' not in [c['key'] for c in run['checks']]
    assert run['tested']['stats'] and run['chart'][0]['current'] is None


def test_same_input_gives_same_output_and_stop_is_honoured():
    history = {'X': waves()}
    assert evaluate(history, swing_settings()) == evaluate(history, swing_settings())
    with pytest.raises(optimizer.Cancelled):
        evaluate(history, swing_settings(), should_stop=lambda: True)
