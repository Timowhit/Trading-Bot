"""Limits on how much is invested in total and in stocks that move together (the owner's numbers: 80% each)."""

import datetime as dt
import random

import pytest
from test_automation import bot, live_bot  # noqa: F401  (fixtures)

from tradingbot.engine import decide
from tradingbot.market_clock import MarketClock
from tradingbot.risk import MIN_SIMILAR_DAYS, Room, buy_room, correlation, moving_together
from tradingbot.settings import default_settings, validate_risk_settings

OWNER_LIMITS = {'max_invested_pct': 0.8, 'max_similar_pct': 0.8}
LIMITS = {**OWNER_LIMITS, 'max_similar_pct': 0.5}  # lower, so that the similar-stock rule is the one that acts
YESTERDAY = dt.date(2026, 12, 10)


def closes_from(returns, last_day=YESTERDAY):
    """[(date, close)] with these daily returns, ending on last_day."""
    price, out = 100.0, [(last_day - dt.timedelta(days=len(returns)), 100.0)]
    for i, r in enumerate(returns, 1):
        price *= 1 + r
        out.append((last_day - dt.timedelta(days=len(returns) - i), price))
    return out


def market(last_day=YESTERDAY, days=130):
    """AAA and BBB move together; CCC does not move with them."""
    rng = random.Random(1)
    moves = [rng.gauss(0, 0.01) for _ in range(days)]
    return {
        'AAA': closes_from(moves, last_day),
        'BBB': closes_from([m + rng.gauss(0, 0.002) for m in moves], last_day),
        'CCC': closes_from([rng.gauss(0, 0.01) for _ in range(days)], last_day),
    }


# ---------------- which stocks move together ----------------
def test_correlation_of_a_hand_worked_example():
    # returns +1, -1, +1, -1... against +1, +1, -1, -1...: no relation; against itself 1, against its mirror -1
    a = closes_from([0.01, -0.01] * 40)
    b = closes_from([0.01, 0.01, -0.01, -0.01] * 20)
    mirror = closes_from([-0.01, 0.01] * 40)
    assert correlation(a, a) == pytest.approx(1)
    assert correlation(a, b) == pytest.approx(0, abs=1e-9)
    assert correlation(a, mirror) == pytest.approx(-1)


def test_only_the_last_six_months_count():
    old_twins = [0.01, -0.01] * 100
    a = closes_from(old_twins + [0.01, -0.01] * 63)
    b = closes_from(old_twins + [0.01, 0.01, -0.01, -0.01] * 31 + [0.01, 0.01])
    assert abs(correlation(a, b)) < 0.1


def test_too_little_or_flat_history_cannot_be_compared():
    enough, short = closes_from([0.01, -0.01] * 40), closes_from([0.01, -0.01] * (MIN_SIMILAR_DAYS // 2 - 1))
    assert correlation(enough, short) is None
    assert correlation(enough, []) is None
    assert correlation(enough, closes_from([0.0] * 80)) is None


def test_groups_are_alike_stocks_plus_any_that_cannot_be_compared():
    closes = market()
    assert moving_together('BBB', ['AAA', 'CCC'], closes) == ['AAA']
    assert moving_together('CCC', ['AAA', 'BBB'], closes) == []
    assert sorted(moving_together('NEW', ['AAA', 'CCC'], closes)) == ['AAA', 'CCC']


# ---------------- how much is left ----------------
def test_similar_stocks_share_half_the_money_and_others_can_use_the_rest():
    held = {'AAA': 4_000}
    room = buy_room('BBB', 10_000, held, market(), LIMITS)
    assert room.dollars == 1_000 and 'AAA' in room.reason and '50%' in room.reason
    assert buy_room('CCC', 10_000, held, market(), LIMITS).dollars == 4_000  # 80% less what is invested
    assert buy_room('CCC', 10_000, {'AAA': 5_000, 'BBB': 2_900}, market(), LIMITS).dollars == 100


def test_similar_stocks_can_fill_the_owners_total():
    room = buy_room('BBB', 10_000, {'AAA': 5_000}, market(), OWNER_LIMITS)
    assert room.dollars == 3_000 and '80%' in room.reason
    assert buy_room('BBB', 10_000, {'AAA': 8_000}, market(), OWNER_LIMITS).dollars == 0


def test_nothing_is_left_when_prices_carried_the_portfolio_past_a_limit():
    room = buy_room('CCC', 10_000, {'AAA': 9_000}, market(), LIMITS)
    assert room.dollars == 0 and '80%' in room.reason


def test_a_buy_is_made_smaller_or_skipped_with_the_reason():
    settings = {'max_cash_per_stock': 0.25, 'min_shares_to_buy': 2}
    assert decide('BUY', 100, 0, 0, 10_000, settings, room=Room(5_000, 'why')).shares == 25
    assert decide('BUY', 100, 0, 0, 10_000, settings, room=Room(350, 'why')).shares == 3
    skipped = decide('BUY', 100, 0, 0, 10_000, settings, room=Room(150, 'why'))
    assert skipped.action is None and skipped.reason.startswith('why')


def test_no_room_never_holds_back_a_sale():
    settings = {'max_cash_per_stock': 0.25, 'stop_loss_pct': 0.05}
    assert decide('HOLD', 90, 5, 100, 0, settings, room=Room(0, 'why')).action == 'SELL'


@pytest.mark.parametrize('key', ['max_invested_pct', 'max_similar_pct'])
def test_limits_are_checked_and_an_old_settings_file_gets_them(key):
    assert default_settings()[key] == OWNER_LIMITS[key]
    for bad in (0, 1.2, 'x', None):
        assert validate_risk_settings({**default_settings(), key: bad})
    old = {k: v for k, v in default_settings().items() if k != key}
    assert validate_risk_settings(old) is None and old[key] == OWNER_LIMITS[key]


# ---------------- the running bot ----------------
def give_history(b, fail=False):
    """Daily closes for the fake Robinhood, counting the requests."""
    history, asked = market(MarketClock.now().date() - dt.timedelta(days=1)), []

    def daily_bars(symbol, days):
        asked.append(symbol)
        if fail:
            raise ConnectionError('no history')
        return history[symbol]

    b.runner.broker.daily_bars = daily_bars
    return asked


FLAT = {'AAA': 100, 'BBB': 100, 'CCC': 100}
DIP = {'AAA': 95, 'BBB': 95, 'CCC': 95}


def bought(b):
    return {symbol: shares for _, side, symbol, shares in b.trades() if side == 'BUY'}


def test_bot_holds_back_a_similar_stock_but_buys_a_different_one(bot):
    b = bot(stocks=['AAA', 'BBB', 'CCC'], max_cash_per_stock=0.45, max_similar_pct=0.5)
    asked = give_history(b)
    b.play(FLAT, FLAT, FLAT, DIP, DIP, DIP)
    # $1,000: AAA $380, then BBB may add only $120, and CCC a share of the cash that is left
    assert bought(b) == {'AAA': 4, 'BBB': 1, 'CCC': 2}
    assert sorted(asked) == ['AAA', 'BBB', 'CCC']  # once a day each, not at every check


def test_bot_treats_stocks_as_similar_when_history_cannot_be_loaded(bot):
    b = bot(stocks=['AAA', 'BBB', 'CCC'], max_cash_per_stock=0.45, max_similar_pct=0.5)
    asked = give_history(b, fail=True)
    b.play(FLAT, FLAT, FLAT, DIP)
    assert len(asked) == 3
    assert '50%' in b.runner.snapshot()['decisions']['CCC']
    b.play(DIP, DIP)
    assert len(asked) <= 6  # a new session asks once more, not at every check
    assert bought(b) == {'AAA': 4, 'BBB': 1}


def test_an_open_real_order_counts_as_invested(live_bot):
    b = live_bot
    b.settings.update(stocks=['AAA', 'BBB'], max_cash_per_stock=0.45, max_similar_pct=0.5)
    give_history(b, fail=True)
    b.play(FLAT, FLAT, FLAT, DIP, DIP)
    spent = sum(order['quantity'] * 95 for order in b.rh.placed)
    assert b.rh.placed and spent <= 0.5 * b.runner.live.starting_cash
