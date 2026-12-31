"""The bot running unattended: starting itself, recovering, following settings, and trading a real account."""

import datetime as dt
import sqlite3
import threading
from pathlib import Path

import pytest
from fake_rh import FakeRobinhood
from test_app_security import load_app, login  # noqa: F401  (fixture)

from tradingbot.autopilot import MAX_RETRY_SECONDS, Autopilot
from tradingbot.bot import MAX_FAILED_CHECKS, BotRunner
from tradingbot.broker import RobinhoodBroker
from tradingbot.market_clock import MarketClock
from tradingbot.paper import PaperPortfolio
from tradingbot.rh_session import limit_request_time
from tradingbot.risk import PDTGuard
from tradingbot.settings import SettingsFile, trading_mode, trading_settings
from tradingbot.storage import Store

SETTINGS = {
    'stocks': ['AAA'],
    'sma_window': 3,
    'trading_buffer': 0.01,
    'check_interval': 1,
    'max_cash_per_stock': 0.5,
    'paper_starting_cash': 1_000,
    'stop_loss_pct': 0,
    'max_daily_loss_pct': 0,
    'pdt_guard': False,
}


class OpenClock:
    minutes_to_close = 60

    def status(self):
        closes = MarketClock.now() + dt.timedelta(minutes=self.minutes_to_close)
        return {'open': True, 'reason': 'Open', 'closes_at': closes.isoformat(), 'next_open': None}

    def trading_days_back(self, day, count):
        return [day - dt.timedelta(days=i) for i in range(count)]


class Bot:
    """A runner on a fake Robinhood. play() feeds it one set of prices per check, then stops it."""

    def __init__(self, folder, **settings):
        self.rh = FakeRobinhood(prices={'AAA': 100, 'BBB': 100})
        self.settings = SettingsFile(str(folder / 'bot_settings.json'))
        if not (folder / 'bot_settings.json').exists():  # a program that died left its own
            self.settings.save({**SETTINGS, **settings})
        self.folder = folder
        self.restart()

    def restart(self):
        """What a crash or a redeploy does: every object is new, only the files remain."""
        self.store = Store.next_to(self.settings.path)
        self.sent = []
        broker = RobinhoodBroker(self.rh)
        self.runner = BotRunner(
            broker,
            self.settings,
            self.store,
            PaperPortfolio(self.store),
            threading.Lock(),
            lambda: None,
            clock_factory=lambda settings: OpenClock(),
            order_connection=self.rh,
        )
        self.runner.notifier.notify = lambda event, title, text, priority='default': self.sent.append((event, text))

    def play(self, *steps):
        """Each step is a price for AAA, a dict of prices, or a function to call between checks."""
        steps = list(steps)

        def advance():
            while steps and callable(steps[0]):
                steps.pop(0)()
            if not steps:
                self.runner.stop_event.set()
                return
            step = steps.pop(0)
            self.rh.prices.update(step if isinstance(step, dict) else {'AAA': step})

        self.runner.sleep = lambda seconds: advance()
        advance()
        self.runner.stop_event.clear()
        self.runner.set(running=True)
        self.runner.run()
        return self

    def trades(self):
        return [(t['mode'], t['side'], t['symbol'], t['shares']) for t in reversed(self.store.trades())]


@pytest.fixture
def bot(tmp_path):
    return lambda **settings: Bot(tmp_path, **settings)


# ---------------- following the chosen strategy ----------------
def test_running_bot_switches_to_a_newly_chosen_strategy(bot):
    b = bot()
    b.play(100, 100, lambda: b.settings.update(strategy='rsi', rsi_period=5), 100)
    assert b.runner.snapshot()['triggers']['AAA']['needed'] == 6


def test_saving_unrelated_settings_does_not_restart_the_strategy(bot):
    b = bot()
    starts = []
    b.runner.clock_factory = lambda settings: starts.append(1) or OpenClock()
    b.play(100, lambda: b.settings.update(notify_trades=False, preferences={'horizon': 'days'}), 100, 100)
    assert len(starts) == 1


def test_position_in_a_dropped_symbol_is_still_sold_but_never_bought_again(bot):
    b = bot()
    b.play(100, 100, 100, 95, lambda: b.settings.update(stocks=['BBB']), 95, 110, 90, 90)
    assert b.trades() == [('PAPER', 'BUY', 'AAA', 5), ('PAPER', 'SELL', 'AAA', 5)]


# ---------------- risk limits survive restarts ----------------
def test_daily_loss_limit_counts_from_the_start_of_the_day_across_restarts(bot):
    b = bot(max_daily_loss_pct=0.05)
    b.play(100, 100, 100, 95, 91)  # 5 shares lose about $20 of $1,000
    assert not b.settings.load().get('trading_halted')
    b.restart()
    b.play(84)  # another $35: over 5% for the day, but not since the restart
    assert 'Daily loss limit' in b.settings.load()['trading_halted']['reason']


def test_resuming_after_a_loss_halt_starts_a_new_baseline(bot):
    b = bot(max_daily_loss_pct=0.05)
    b.play(100, 100, 100, 95, 80)
    assert b.settings.load().get('trading_halted')
    b.runner.resume()
    b.play(80, 80)
    assert not b.settings.load().get('trading_halted')


def test_no_rebuying_after_a_stop_loss_even_after_a_restart(bot):
    b = bot(stop_loss_pct=0.05)
    b.play(100, 100, 100, 95, 88)
    assert [t[1] for t in b.trades()] == ['BUY', 'SELL']
    b.restart()
    b.play(88, 88, 88, 80, 80)
    assert [t[1] for t in b.trades()] == ['BUY', 'SELL']


class Killed(BaseException):
    """The program dies: nothing in the bot catches this."""


def kill_after_next_trade(b):
    """Die in the first thing the bot does once a trade is in the journal: telling the owner."""

    def notify(event, title, text, priority='default'):
        if event == 'trade':
            raise Killed

    b.runner.notifier.notify = notify


def three_day_trades():
    return {'buys': {}, 'day_trades': [MarketClock.now().date().isoformat()] * 3}


@pytest.fixture(params=['PAPER', 'LIVE'])
def small_account(request, bot):
    """A bot with every risk rule on, in an account under $25,000. Real orders fill at the next check."""
    live = request.param == 'LIVE'
    b = bot(pdt_guard=True, stop_loss_pct=0.05, max_daily_loss_pct=0.5, trading_mode=request.param.lower())
    b.rh.cash = b.rh.equity = 10_000
    if live:
        b.runner.live.set_allocation(1_000)
    b.fills = [b.rh.fill] if live else []
    return b


def test_a_crash_right_after_a_buy_still_counts_the_day_trade(small_account):
    """QA-018: the sale would be the 4th day trade, so it must wait even if the bot died after buying."""
    b = small_account
    if b.settings.load()['trading_mode'] == 'live':
        b.store.set_json('pdt:LIVE', three_day_trades())
    else:
        b.settings.update(pdt_state=three_day_trades())
    kill_after_next_trade(b)
    with pytest.raises(Killed):
        b.play(100, 100, 100, 95, *b.fills, 95)
    b.restart()
    b.play(88, *b.fills, 88)
    assert [t[1] for t in b.trades()] == ['BUY']


def test_a_crash_right_after_a_stop_loss_is_remembered(small_account):
    """QA-018: the day trade is counted, and the stock is not bought again today."""
    b = small_account
    b.play(100, 100, 100, 95, *b.fills, 95)
    kill_after_next_trade(b)
    with pytest.raises(Killed):
        b.play(88, *b.fills, 88)
    b.restart()
    b.play(88, 88, 88, 80, *b.fills, 80, *b.fills, 80)
    assert [t[1] for t in b.trades()] == ['BUY', 'SELL']
    assert b.runner.snapshot()['pdt']['day_trades_in_window'] == 1


@pytest.mark.parametrize('record', ['pdt:PAPER', 'day:PAPER'])
def test_a_trade_is_undone_when_its_risk_record_cannot_be_saved(bot, monkeypatch, record):
    b = bot(pdt_guard=True, stop_loss_pct=0.05)
    b.play(100, 100, 100, 95)
    before = b.runner.paper.cash
    save = b.store.set_json

    def full_disk(key, value):
        if key == record:
            raise sqlite3.OperationalError('database or disk is full')
        save(key, value)

    monkeypatch.setattr(b.store, 'set_json', full_disk)
    b.play(88)
    assert [t[1] for t in b.trades()] == ['BUY'] and b.runner.paper.cash == before
    monkeypatch.undo()
    b.play(88, 88, 88, 80, 80)  # sold once it can be saved, and not bought again
    assert [t[1] for t in b.trades()] == ['BUY', 'SELL']
    assert b.runner.snapshot()['pdt']['day_trades_in_window'] == 1


def test_day_trades_saved_by_an_older_version_still_count(bot):
    """Paper day trades used to be kept in the settings file."""
    b = bot(pdt_guard=True, stop_loss_pct=0.05, pdt_state=three_day_trades())
    b.rh.cash = b.rh.equity = 10_000
    b.play(100, 100, 100, 95, 88)
    assert [t[1] for t in b.trades()] == ['BUY']
    b.restart()
    b.play(88, 88)
    assert [t[1] for t in b.trades()] == ['BUY']


def test_resetting_the_paper_portfolio_forgets_the_day(bot):
    b = bot(max_daily_loss_pct=0.05)
    b.play(100, 100)
    b.runner.paper.reset(500)
    b.play(100, 100)
    assert not b.settings.load().get('trading_halted')


# ---------------- stopping and failing ----------------
def test_halt_is_obeyed_even_if_the_stop_signal_was_missed(bot):
    b = bot()
    b.settings.update(trading_halted={'at': 'now', 'reason': 'kill switch'})
    b.play(100, 100, 100, 95, 95)
    assert b.trades() == [] and b.store.last_prices(['AAA']) == {}


def test_bot_gives_up_after_repeated_failures_and_drops_the_session(bot):
    b = bot()
    lost = []
    b.runner.on_connection_lost = lambda: lost.append(1)
    b.rh.build_user_profile = lambda: {}
    checks = []
    b.play(*[lambda: checks.append(1)] + [100] * 50)
    assert lost == [1] and not b.runner.running
    assert 'Robinhood' in b.runner.snapshot()['error']


def test_one_failed_check_does_not_stop_the_bot(bot):
    b = bot()
    good = b.rh.build_user_profile
    answers = iter([{}] * (MAX_FAILED_CHECKS - 1))
    b.rh.build_user_profile = lambda: next(answers, None) or good()
    b.play(*[100] * 20)
    assert b.runner.snapshot().get('error') is None


def test_expired_login_is_noticed_told_once_and_trading_resumes_after_reconnecting(bot):
    """QA-011: Robinhood answered 401 for days while the bot kept trying with a dead session."""
    b = bot()
    session = {'cached': True, 'valid': True}

    def login_check():
        session['cached'] = session['cached'] or session['valid']
        return None if session['cached'] else 'Not authenticated'

    def account():
        if not session['valid']:
            raise TypeError("'NoneType' object is not subscriptable")
        return {'cash': '50000', 'equity': '50000'}

    b.runner.login_check, b.rh.build_user_profile = login_check, account
    b.runner.on_connection_lost = lambda: session.update(cached=False)
    b.play(100, 100, 100, lambda: session.update(valid=False), *[95] * 30)
    for _ in range(3):  # automatic retries while nobody has reconnected
        b.play(95)
    assert b.trades() == [] and b.runner.snapshot()['error'] == 'Not authenticated'
    assert [text for _, text in b.sent].count('Not authenticated') == 1
    session['valid'] = True
    b.play(95, 95)
    assert b.trades() == [('PAPER', 'BUY', 'AAA', 5)] and b.runner.snapshot()['error'] is None


def test_forgotten_session_is_checked_again(load_app):
    m, c, _ = load_app()
    m.RH_SESSION.logged_in = True
    m.RH_SESSION.forget()
    m.RH_SESSION._profile_ok = lambda: False
    assert not m.RH_SESSION.is_logged_in()  # so Connect Robinhood starts a new login


SWING = {'timeframe': 'swing', 'swing_sma_days': 20, 'swing_buffer': 0.03}


def test_swing_decision_is_retried_when_the_first_try_fails(bot):
    b = bot(**SWING)
    OpenClock.minutes_to_close = 10
    try:
        today = MarketClock.now().date()
        b.runner.broker.daily_bars = lambda s, n: [(today - dt.timedelta(days=i), 100.0) for i in range(25, 0, -1)]
        good = b.rh.build_user_profile
        answers = iter([{}])
        b.rh.build_user_profile = lambda: next(answers, None) or good()
        b.play(*[90] * 20)
        assert b.trades() == [('PAPER', 'BUY', 'AAA', 5)]
        b.restart()
        calls = []
        b.rh.build_user_profile = lambda: calls.append(1) or good()
        b.play(*[120] * 20)
        assert calls == []  # today's decision is remembered after a restart
    finally:
        OpenClock.minutes_to_close = 60


# ---------------- starting itself ----------------
class FakeRunner:
    def __init__(self, settings):
        self.settings, self.running, self.starts, self.answer = settings, False, 0, (True, 'Bot started')

    def start(self):
        self.starts += 1
        self.running = self.answer[0]
        return self.answer

    def stop(self):
        was, self.running = self.running, False
        return was, 'Stop signal sent' if was else 'Bot is not running'


@pytest.fixture
def pilot(tmp_path):
    def make(default=False, **settings):
        sf = SettingsFile(str(tmp_path / 's.json'))
        sf.save(settings)
        time = {'now': 0.0}
        p = Autopilot(FakeRunner(sf), sf, enabled_by_default=default, clock=lambda: time['now'])
        p.time = time
        return p

    return make


def test_autopilot_stays_off_until_the_user_presses_start(pilot):
    p = pilot()
    p.check()
    assert p.runner.starts == 0
    assert p.enable() == (True, 'Bot started')
    assert p.settings.load()['automation_enabled'] is True


def test_autopilot_starts_the_bot_after_a_restart_and_a_crash(pilot):
    p = pilot(automation_enabled=True)
    p.check()
    assert p.runner.running
    p.runner.running = False  # crashed
    p.time['now'] += 10_000
    p.check()
    assert p.runner.running and p.runner.starts == 2


def test_autopilot_waits_longer_after_each_failure(pilot):
    p = pilot(automation_enabled=True)
    p.runner.answer = (False, 'Not connected')
    for _ in range(3600):
        p.time['now'] += 1
        p.check()
    assert 5 <= p.runner.starts <= 3600 / MAX_RETRY_SECONDS + 8


def test_stopping_is_respected_even_while_waiting_to_retry(pilot):
    p = pilot(automation_enabled=True)
    p.runner.answer = (False, 'Not connected')
    p.check()
    assert p.disable()[0] is True
    p.time['now'] += 10_000
    p.check()
    assert p.runner.starts == 1
    assert p.disable()[0] is False  # nothing left to stop


def test_reconnecting_skips_the_waiting_time(pilot):
    p = pilot(automation_enabled=True)
    p.runner.answer = (False, 'Not connected')
    p.check()
    p.check()
    assert p.runner.starts == 1
    p.retry_now()
    p.check()
    assert p.runner.starts == 2


def test_autopilot_never_overrides_a_halt(pilot):
    p = pilot(automation_enabled=True, trading_halted={'reason': 'x'})
    p.check()
    assert p.runner.starts == 0


def test_users_choice_wins_over_the_server_default(pilot):
    assert pilot(default=True).enabled
    assert not pilot(default=True, automation_enabled=False).enabled


def test_halting_turns_automation_off_until_the_user_starts_again(bot):
    b = bot(automation_enabled=True)
    b.runner.halt('test')
    b.runner.resume()
    assert b.settings.load()['automation_enabled'] is False


def test_requests_to_robinhood_cannot_hang_forever():
    seen = []

    class Session:
        def request(self, method, url, **kwargs):
            seen.append(kwargs)

    session = Session()
    limit_request_time(session, 20)
    session.request('GET', 'x')
    session.request('POST', 'x', timeout=5)
    assert [k['timeout'] for k in seen] == [20, 5]


# ---------------- real account ----------------
@pytest.fixture
def live_bot(bot):
    b = bot(trading_mode='live', max_daily_loss_pct=0.2)
    b.runner.live.set_allocation(1_000)
    return b


def test_trading_mode_is_paper_unless_exactly_live():
    assert trading_mode({'trading_mode': 'live'}) == 'LIVE'
    for value in (None, '', 'LIVE!', True, 1, 'paper', 'real'):
        assert trading_mode({'trading_mode': value}) == 'PAPER'
    assert trading_mode({}) == 'PAPER'


def test_paper_bot_never_places_a_real_order(bot):
    b = bot().play(100, 100, 100, 95, 110)
    assert len(b.trades()) == 2 and b.rh.placed == []


def test_live_bot_trades_the_real_account_within_its_limit(live_bot):
    b = live_bot
    b.play(100, 100, 100, 95, lambda: b.rh.fill(price=95), 95, 110, lambda: b.rh.fill(price=111), 110)
    assert b.trades() == [('LIVE', 'BUY', 'AAA', 5), ('LIVE', 'SELL', 'AAA', 5)]
    assert [(o['side'], float(o['quantity'])) for o in b.rh.placed] == [('BUY', 5), ('SELL', 5)]
    assert b.runner.live.cash == pytest.approx(1_080)
    assert not b.runner.paper.initialized
    assert b.store.equity_curve('LIVE') and not b.store.equity_curve('PAPER')


def test_live_bot_leaves_the_users_own_shares_alone(live_bot):
    b = live_bot
    b.rh.held = {'AAA': 50}
    b.play(100, 100, 100, 130, 130)
    assert b.rh.placed == []


def test_stopping_a_live_bot_cancels_its_open_order(live_bot):
    b = live_bot
    b.play(100, 100, 100, 95)
    [order] = b.rh.placed
    assert order['state'] == 'cancelled' and b.trades() == [] and b.runner.live.orders == []


def test_kill_switch_stops_orders_in_the_middle_of_a_check(live_bot):
    b = live_bot
    b.settings.update(stocks=['AAA', 'BBB'])
    place = b.rh.place

    def place_then_halt(*args, **kwargs):
        b.runner.halt('kill')
        return place(*args, **kwargs)

    b.rh.place = place_then_halt
    both = lambda p: {'AAA': p, 'BBB': p}  # noqa: E731
    b.play(both(100), both(100), both(100), both(95), both(95))
    assert len(b.rh.placed) == 1


def test_rejected_order_is_notified(live_bot):
    b = live_bot
    b.play(100, 100, 100, lambda: setattr(b.rh, 'next_order', 'reject'), 95, 95, 95)
    assert b.rh.placed == [] and any('buying power' in text for _, text in b.sent)


def sold_by_hand(b, shares, price):
    return lambda: b.rh.trade_by_hand('SELL', 'AAA', shares, price)


def test_live_bot_goes_on_trading_after_the_owner_sells_its_shares(live_bot):
    b = live_bot
    b.settings.update(stocks=['AAA', 'BBB'])
    both = lambda a, b: {'AAA': a, 'BBB': b}  # noqa: E731
    b.play(
        *[both(100, 100)] * 3,
        both(95, 100),
        lambda: b.rh.fill(price=95),
        both(95, 100),
        sold_by_hand(b, 5, 96),
        both(95, 90),
        lambda: b.rh.fill(),
        both(95, 90),
    )
    assert [t[1:3] for t in b.trades()] == [('BUY', 'AAA'), ('SELL', 'AAA'), ('BUY', 'BBB')]
    assert any('by hand' in text for event, text in b.sent if event == 'trade')
    assert 'reconciled' in [e['kind'] for e in b.store.events()]
    assert not [text for event, text in b.sent if event == 'error']


def test_live_bot_buys_nothing_while_shares_are_missing_without_a_sale(live_bot):
    b = live_bot
    b.settings.update(stocks=['AAA', 'BBB'])
    both = lambda a, b: {'AAA': a, 'BBB': b}  # noqa: E731
    b.play(
        *[both(100, 100)] * 3,
        both(95, 100),
        lambda: b.rh.fill(price=95),
        both(95, 100),
        lambda: b.rh.outside.update(AAA=-2),  # a transfer
        both(110, 90),  # sells AAA and would buy BBB in the same check
        both(110, 90),
    )
    assert [(o['side'], o['symbol']) for o in b.rh.placed] == [('BUY', 'AAA'), ('SELL', 'AAA')]
    assert b.trades() == [('LIVE', 'BUY', 'AAA', 5)] and b.runner.live.shares('AAA') == 5
    assert len([text for event, text in b.sent if event == 'error' and 'brokerage shows 3' in text]) == 1


def test_a_stock_the_owner_sold_is_not_bought_back_that_day(live_bot):
    b = live_bot
    b.play(100, 100, 100, 95, lambda: b.rh.fill(price=95), 95, sold_by_hand(b, 5, 95), 95, 100, 100, 100, 90, 90)
    assert [t[1:3] for t in b.trades()] == [('BUY', 'AAA'), ('SELL', 'AAA')]
    assert 'sold by hand' in b.runner.snapshot()['decisions']['AAA']


def test_a_hand_sale_on_the_day_of_the_purchase_counts_as_a_day_trade(live_bot):
    b = live_bot
    b.settings.update(pdt_guard=True)
    b.play(100, 100, 100, 95, lambda: b.rh.fill(price=95), 95, sold_by_hand(b, 5, 95), 95)
    assert len(b.store.get_json('pdt:LIVE')['day_trades']) == 1


def test_a_hand_sale_found_days_later_still_counts_on_the_day_it_was_made():
    guard = PDTGuard(OpenClock())
    monday = dt.date(2026, 12, 21)
    guard.record_buy('AAA', monday)
    guard.record_sell('AAA', monday + dt.timedelta(days=1), sold_on=monday)
    assert guard.day_trades == ['2026-12-21']


@pytest.mark.parametrize('missing', ['allocation', 'loss limit'])
def test_live_refuses_to_start_without_its_safety_limits(bot, missing):
    b = bot(trading_mode='live', max_daily_loss_pct=0 if missing == 'loss limit' else 0.05)
    if missing != 'allocation':
        b.runner.live.set_allocation(1_000)
    started, message = b.runner.start()
    assert not started and 'real' in message


# ---------------- uncertain state: no new positions ----------------
def test_no_new_positions_while_settings_cannot_be_read(bot):
    b = bot()
    b.play(100, 100, 100, lambda: Path(b.settings.path).write_text('{broken'), 95, 95)
    assert b.trades() == [] and any('settings' in text for _, text in b.sent)


def test_a_missing_quote_does_not_hide_a_loss(bot):
    b = bot(max_daily_loss_pct=0.05)
    b.play(100, 100, 100, {'AAA': 95}, {'AAA': 86.5})  # down about 4.3%
    b.settings.update(max_daily_loss_pct=0.04)
    b.play({'AAA': 0})
    assert b.settings.load().get('trading_halted')


def test_no_new_positions_while_a_held_position_has_no_quote(bot):
    b = bot(stocks=['AAA', 'BBB'])
    both = {'AAA': 100, 'BBB': 100}
    b.play(both, both, both, {'AAA': 95}, {'AAA': 0, 'BBB': 95}, {'AAA': 0, 'BBB': 95})
    assert [t[2] for t in b.trades()] == ['AAA']


def test_what_the_bot_was_told_to_do_is_recorded(live_bot):
    b = live_bot
    b.play(100, 100, 100, 95, 95)
    b.runner.halt('test halt')
    kinds = [e['kind'] for e in reversed(b.store.events())]
    assert kinds == ['start', 'order', 'cancel', 'stop', 'halt']


# ---------------- API ----------------
REAL = {'mode': 'live', 'confirm': 'REAL MONEY', 'max_capital': 500}


@pytest.fixture
def web(load_app):
    m, c, _ = load_app(password='correct-horse')
    login(c, 'correct-horse')
    m.RUNNER.order_connection = FakeRobinhood()  # the app itself has none yet
    return m, c


@pytest.mark.parametrize(
    'permitted,why',
    [(False, 'not available yet'), (True, 'not connected for real orders')],
    ids=['off', 'not-connected'],
)
def test_the_app_starts_on_paper_and_cannot_trade_a_real_account(load_app, permitted, why):
    """Allowing real orders in the code is not enough: the owner still has to connect the account."""
    m, c, settings_file = load_app(password='correct-horse')
    login(c, 'correct-horse')
    m.RH_AGENT.permitted = permitted
    status = c.get('/api/status').get_json()
    assert status['mode'] == 'PAPER' and status['live']['available'] is False
    r = c.post('/api/trading-mode', json=REAL)
    assert r.status_code == 409 and why in r.get_json()['message']
    m.RUNNER.live.set_allocation(500)
    m.SETTINGS.update(trading_mode='live')  # even a hand-edited file starts nothing
    r = c.post('/api/bot/start').get_json()
    assert not r['success'] and why in r['message']


def test_switching_to_the_real_account_and_back(web):
    m, c = web
    assert c.get('/api/status').get_json()['mode'] == 'PAPER'
    assert c.post('/api/trading-mode', json=REAL).get_json()['success']
    status = c.get('/api/status').get_json()
    assert m.STORE.events()[0]['kind'] == 'mode'
    assert '$500' in c.get('/api/activity').get_json()['events'][0]['detail']
    assert status['mode'] == 'LIVE' and status['live']['starting_cash'] == 500 and status['live']['orders'] == []
    assert b'LIVE' in c.get('/performance').data
    assert c.post('/api/trading-mode', json={'mode': 'paper'}).get_json()['success']
    assert c.get('/api/status').get_json()['mode'] == 'PAPER'


@pytest.mark.parametrize(
    'change',
    [{'confirm': 'yes'}, {'confirm': None}, {'max_capital': 0}, {'max_capital': 'x'}, {'max_capital': 'nan'}]
    + [{'mode': 'LIVE'}, {'mode': None}],
)
def test_real_account_needs_a_clear_confirmation_and_a_limit(web, change):
    m, c = web
    assert c.post('/api/trading-mode', json={**REAL, **change}).status_code == 400
    assert m.RUNNER.mode == 'PAPER'


@pytest.mark.parametrize('body', [[], 'live', None])
def test_malformed_mode_request_is_refused(web, body):
    m, c = web
    assert c.post('/api/trading-mode', json=body).status_code == 400


def test_real_account_needs_a_loss_limit(web):
    m, c = web
    m.SETTINGS.update(max_daily_loss_pct=0)
    r = c.post('/api/trading-mode', json=REAL)
    assert r.status_code == 400 and 'daily loss' in r.get_json()['message']


def test_real_account_needs_a_dashboard_password(load_app):
    m, c, _ = load_app()
    m.RUNNER.order_connection = FakeRobinhood()
    r = c.post('/api/trading-mode', json=REAL)
    assert r.status_code == 403 and 'password' in r.get_json()['message']


def test_mode_cannot_change_while_the_bot_runs(web):
    m, c = web
    m.RUNNER.set(running=True)
    try:
        assert c.post('/api/trading-mode', json=REAL).status_code == 409
    finally:
        m.RUNNER.set(running=False)


def test_mode_switch_requires_login(load_app):
    m, c, _ = load_app(password='correct-horse')
    assert c.post('/api/trading-mode', json=REAL).status_code == 401


def test_settings_page_cannot_switch_to_real_money(web):
    m, c = web
    c.post('/api/settings', json={'trading_mode': 'live', 'automation_enabled': True, 'stocks': ['SPY']})
    saved = m.SETTINGS.load()
    assert m.RUNNER.mode == 'PAPER' and 'automation_enabled' not in saved and saved['stocks'] == ['SPY']


def test_performance_uses_the_active_account(web):
    m, c = web
    m.PAPER.start(9_000, MarketClock.now())
    c.post('/api/trading-mode', json=REAL)
    data = c.get('/api/performance').get_json()
    assert data['mode'] == 'LIVE' and data['stats']['starting_value'] == 500


def test_start_and_stop_turn_automation_on_and_off(web):
    m, c = web
    m.RUNNER.run = lambda: m.RUNNER.set(running=False)
    assert c.post('/api/bot/start').get_json()['success']
    assert c.get('/api/status').get_json()['automation']['enabled'] is True
    assert c.post('/api/bot/stop').get_json()['success']
    assert c.get('/api/status').get_json()['automation']['enabled'] is False


def test_performance_page_names_the_account_it_shows(web):
    m, c = web
    m.SETTINGS.update(trading_mode='live')
    page = c.get('/performance').get_data(as_text=True)
    assert 'Real money equity' in page and 'Reset paper portfolio' not in page
    m.SETTINGS.update(trading_mode='paper')
    page = c.get('/performance').get_data(as_text=True)
    assert 'Paper equity' in page and 'Reset paper portfolio' in page


def test_editing_the_file_to_live_while_running_places_no_orders(tmp_path):
    b = Bot(tmp_path)
    b.runner.order_connection = None
    b.runner.live.start(500, MarketClock.now())
    b.play(100, lambda: b.settings.update(trading_mode='live'), 97, 97, 97)
    assert b.rh.placed == [] and b.runner.live.positions == {} and b.runner.live.orders == []
    assert not b.runner.running


def test_backtest_choices_do_not_restart_the_strategy():
    settings = {'stocks': ['AAA'], 'strategy': 'sma', 'auto_backtest': True, 'auto_apply_backtest': True}
    changed = {**settings, 'auto_backtest': False, 'auto_apply_backtest': False, 'preferences': {'risk': 'low'}}
    assert trading_settings(settings) == trading_settings(changed)
    assert trading_settings(settings) != trading_settings({**settings, 'strategy': 'rsi'})


def test_a_strategy_applied_by_backtesting_reaches_the_running_bot(tmp_path):
    b = Bot(tmp_path)
    b.play(100, lambda: b.settings.update(strategy='rsi', strategy_source='backtest'), 100, 100)
    starts = [e['detail'] for e in reversed(b.store.events()) if e['kind'] == 'start']
    assert len(starts) == 2 and 'RSI' in starts[1] and 'paper account' in starts[1]
