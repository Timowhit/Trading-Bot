"""New buys pause once the portfolio has fallen as far as the owner accepts, until Resume buying."""

import datetime as dt

import pytest
from test_app_security import load_app  # noqa: F401  (fixture)
from test_automation import bot  # noqa: F401  (fixture)

from tradingbot.fall_state import FallState
from tradingbot.market_clock import ET
from tradingbot.paper import PaperPortfolio
from tradingbot.risk import fall_from_best
from tradingbot.storage import Store

LIMIT = {'preferences': {'max_drawdown_pct': 0.10}}
NOW = dt.datetime(2026, 12, 30, 15, 45, tzinfo=ET)


def fall(b):
    """Buy 5 AAA at about $95 with $1,000, then let it drop to $70: about 12% off the best value."""
    b.play(100, 100, 100, 95, 70)


def buys(b):
    return [trade for trade in b.trades() if trade[1] == 'BUY']


def pauses_told(b):
    return [text for event, text in b.sent if event == 'halt' and 'largest fall you accept' in text]


def buy_signal_for_bbb(b):
    """Prices that make the strategy want BBB, which the bot does not hold."""
    b.play({'BBB': 100}, {'BBB': 100}, {'BBB': 100}, {'BBB': 90})


# ---------------- the rule ----------------
@pytest.mark.parametrize(
    'profit, best, expected',
    [(0, 0, 0), (-100, 0, 0.1), (100, 100, 0), (0, 250, 0.2), (300, 100, 0)],
)
def test_fall_is_measured_from_the_highest_value(profit, best, expected):
    assert fall_from_best(profit, best, 1_000) == pytest.approx(expected)


@pytest.fixture
def state(tmp_path):
    store = Store(str(tmp_path / 'bot.sqlite3'))
    book = PaperPortfolio(store)
    book.start(1_000, NOW)
    return FallState(store, 'PAPER', book)


def test_pause_starts_exactly_at_the_limit_and_not_before(state):
    assert state.check(1_000, 0.2, NOW) == (None, False)
    assert state.check(801, 0.2, NOW) == (None, False)
    paused, started = state.check(800, 0.2, NOW)
    assert started and '20.0% below its highest value of $1,000.00' in paused['reason']


def test_a_recovery_or_a_higher_limit_does_not_end_a_pause(state):
    state.check(1_000, 0.2, NOW)
    first, _ = state.check(700, 0.2, NOW)
    assert state.check(1_500, 0.9, NOW) == (first, False)


def test_after_resume_the_next_fall_counts_from_the_value_then(state):
    state.check(1_000, 0.2, NOW)
    state.check(700, 0.2, NOW)
    assert state.resume()
    assert state.check(700, 0.2, NOW) == (None, False)
    assert state.check(561, 0.2, NOW) == (None, False)
    assert state.check(560, 0.2, NOW)[1]


def test_resume_without_a_pause_keeps_the_highest_value(state):
    state.check(1_000, 0.2, NOW)
    assert state.resume() is False
    assert state.check(800, 0.2, NOW)[1]


def test_changing_the_money_the_bot_may_use_is_not_a_fall(state):
    state.check(1_000, 0.2, NOW)
    state.book.set_allocation(500)
    assert state.check(500, 0.2, NOW) == (None, False)


def test_a_portfolio_older_than_the_rule_is_measured_from_its_history(state):
    state.store.record_equity(NOW - dt.timedelta(days=9), 1_250, 1_250)
    assert state.check(1_000, 0.2, NOW)[1]


def test_a_reset_portfolio_starts_afresh(state):
    state.check(1_000, 0.2, NOW)
    state.check(700, 0.2, NOW)
    state.book.reset(500, NOW + dt.timedelta(minutes=1))
    assert state.paused is None
    assert state.check(500, 0.2, NOW) == (None, False)


# ---------------- the running bot ----------------
def test_at_the_limit_the_bot_holds_buys_nothing_and_tells_the_owner_once(bot):
    b = bot(stocks=['AAA', 'BBB'], **LIMIT)
    fall(b)
    assert buys(b) == [('PAPER', 'BUY', 'AAA', 5)] and b.runner.paper.shares('AAA') == 5
    buy_signal_for_bbb(b)
    assert buys(b) == [('PAPER', 'BUY', 'AAA', 5)]
    assert b.runner.snapshot()['decisions']['BBB'].startswith('New buys are paused')
    assert len(pauses_told(b)) == 1
    assert [e['kind'] for e in b.store.events()].count('pause_buys') == 1
    assert not b.settings.load().get('trading_halted')  # the bot goes on running


def test_the_same_prices_do_buy_without_a_pause(bot):
    """Guards the test above: the signal it withholds is real."""
    b = bot(stocks=['AAA', 'BBB'], preferences={'max_drawdown_pct': 0.5})
    fall(b)
    buy_signal_for_bbb(b)
    assert len(buys(b)) == 2


def test_a_stop_loss_still_sells_during_a_pause(bot):
    b = bot(stocks=['AAA', 'BBB'], **LIMIT)
    fall(b)
    b.settings.update(stop_loss_pct=0.05)
    b.play(70)
    assert b.trades()[-1] == ('PAPER', 'SELL', 'AAA', 5)
    assert b.runner.buying_paused()


def test_the_pause_survives_a_restart_a_settings_save_and_a_new_strategy(bot):
    b = bot(stocks=['AAA', 'BBB'], **LIMIT)
    fall(b)
    b.restart()
    b.settings.update(strategy='sma', max_cash_per_stock=0.4, preferences={'max_drawdown_pct': 0.5})
    buy_signal_for_bbb(b)
    assert b.runner.buying_paused() and len(buys(b)) == 1
    assert not pauses_told(b)  # told before the restart


def test_resume_buying_lets_the_bot_buy_again(bot):
    b = bot(stocks=['AAA', 'BBB'], **LIMIT)
    fall(b)
    assert b.runner.resume_buying()
    buy_signal_for_bbb(b)
    assert b.runner.buying_paused() is None and len(buys(b)) == 2


def test_a_new_limit_counts_without_restarting_the_strategy(bot):
    b = bot(preferences={'max_drawdown_pct': 0.5})
    b.play(100, 100, 100, 95, 70, lambda: b.settings.update(**LIMIT), 70)
    assert b.runner.buying_paused()
    assert [e['kind'] for e in b.store.events()].count('start') == 1


def test_no_buy_when_the_pause_cannot_be_saved(bot, monkeypatch):
    b = bot(stocks=['AAA', 'BBB'], **LIMIT)
    b.play(100, 100, 100, 95)
    save = b.store.set_json

    def full_disk(key, value):
        if key.startswith('fall:') and value['paused']:
            raise OSError('disk full')
        save(key, value)

    monkeypatch.setattr(b.store, 'set_json', full_disk)
    b.play({'AAA': 70, 'BBB': 100}, {'BBB': 100}, {'BBB': 90})
    assert len(buys(b)) == 1
    assert any(event == 'error' for event, _ in b.sent)


def test_clearing_a_halt_keeps_the_pause(bot):
    b = bot(**LIMIT)
    fall(b)
    b.runner.halt('test')
    b.runner.resume()
    assert b.runner.buying_paused()


def test_paper_and_real_account_are_paused_apart(bot):
    b = bot(**LIMIT)
    fall(b)
    assert b.runner.buying_paused()
    b.settings.update(trading_mode='live')
    assert b.runner.buying_paused() is None


# ---------------- the page ----------------
def test_the_page_shows_the_pause_and_its_button_ends_it(load_app, monkeypatch):
    m, c, _ = load_app()
    assert c.get('/api/status').get_json()['buying_paused'] is None
    assert c.post('/api/bot/resume-buying').status_code == 409
    runner = m.RUNNER
    runner.paper.start(1_000, NOW)
    state = runner._fall_state('PAPER')
    state.check(1_000, 0.2, NOW)
    state.check(700, 0.2, NOW)
    assert 'largest fall you accept' in c.get('/api/status').get_json()['buying_paused']['reason']
    assert c.post('/api/bot/resume-buying').get_json()['success']
    assert c.get('/api/status').get_json()['buying_paused'] is None
    monkeypatch.setattr('tradingbot.web.pages.credentials_exist', lambda path: True)
    assert b'data-click="resumeBuying"' in c.get('/').data
