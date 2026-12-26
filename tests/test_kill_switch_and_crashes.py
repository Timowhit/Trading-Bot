"""
Condition 3 before real orders (docs/architecture/automated-trading.md): the kill switch stops new
orders, and no trade is lost in a crash. The whole bot runs, on paper and on a simulated real account.
"""

import datetime as dt
import json
import os
import subprocess
import sys

import pytest
from crash_bot_child import CRASHED, ORDERS_FILE
from test_app_security import load_app, login  # noqa: F401  (fixture)
from test_automation import Bot

from tradingbot.autopilot import Autopilot
from tradingbot.execution import LOST_ORDER_SECONDS

TESTS = os.path.dirname(os.path.abspath(__file__))
KILL = 'Kill switch pressed'
DIP = (100, 100, 100, 95)  # the last price makes the bot buy 5 AAA


@pytest.fixture(params=['PAPER', 'LIVE'])
def mode(request):
    return request.param


@pytest.fixture
def make(tmp_path, mode):
    """make(**settings) -> a Bot in the test's folder, on paper or on the simulated real account."""

    def _make(**settings):
        b = Bot(tmp_path, trading_mode=mode.lower(), max_daily_loss_pct=0.5, **settings)
        if mode == 'LIVE' and not b.runner.live.initialized:
            b.runner.live.set_allocation(1_000)
        return b

    return _make


def orders(b):
    """Everything that was bought or sold, or sent to be."""
    return b.trades() + b.rh.placed


def halt_inside(b, owner, name):
    """Press the kill switch while the bot is inside owner.<name>, once."""
    original = getattr(owner, name)

    def halt_then_answer(*args, **kwargs):
        setattr(owner, name, original)
        b.runner.halt(KILL)
        return original(*args, **kwargs)

    setattr(owner, name, halt_then_answer)


def assert_halted_for_good(b):
    """No restart, automatic or by hand, trades again until Resume."""
    before = list(orders(b))
    assert b.settings.load()['trading_halted']['reason'] == KILL
    b.restart()
    b.settings.update(automation_enabled=True)  # even if something turned it back on
    Autopilot(b.runner, b.settings).check()
    assert not b.runner.running
    started, message = b.runner.start()
    assert not started and KILL in message
    b.play(*DIP, 80, 80)
    assert orders(b) == before
    b.runner.resume()
    assert not b.settings.load().get('trading_halted')


# ---------------- the kill switch during a buy ----------------
@pytest.mark.parametrize('step', ['latest_prices', 'holdings', 'daily_bars'])
def test_kill_switch_while_the_bot_prepares_a_buy_stops_that_buy(make, mode, step):
    """Pressed while the bot waits for Robinhood's answer, before the order for BBB exists."""
    b = make(stocks=['AAA', 'BBB'])
    b.rh.prices['BBB'] = 100
    fills = [b.rh.fill] if mode == 'LIVE' else []
    b.play(*DIP, *fills, 95)
    before = list(orders(b))
    assert b.runner.book.shares('AAA') == 5
    b.runner.broker.daily_bars = lambda symbol, count: []  # asked for before a second position
    b.play(95, 95, 95, lambda: halt_inside(b, b.runner.broker, step), {'BBB': 95})
    assert orders(b) == before
    assert_halted_for_good(b)


@pytest.mark.parametrize('mode', ['LIVE'], indirect=True)
@pytest.mark.parametrize('step', ['get_stock_quote_by_symbol', 'positions'])
def test_kill_switch_during_the_last_checks_before_a_real_order_stops_it(make, step):
    b = make()
    halt_inside(b, b.rh, step)
    b.play(*DIP, 95)
    assert b.rh.placed == [] and b.runner.live.orders == []
    assert_halted_for_good(b)


@pytest.mark.parametrize('mode', ['LIVE'], indirect=True)
@pytest.mark.parametrize('filled', [0, 2, 5])
def test_kill_switch_while_a_real_order_is_being_sent_cancels_what_is_left(make, filled):
    """Too late to stop the order, so what already filled is booked and the rest is cancelled."""
    b = make()
    place = b.rh.place

    def place_then_halt(*args):
        order_id = place(*args)
        if filled:
            b.rh.fill(shares=filled)
        b.runner.halt(KILL)
        return order_id

    b.rh.place = place_then_halt
    b.play(*DIP, 95)
    [order] = b.rh.placed
    assert order['state'] == ('filled' if filled == 5 else 'cancelled')
    assert b.runner.live.orders == [] and b.runner.live.shares('AAA') == filled
    assert b.runner.live.cash == pytest.approx(1_000 - filled * order['price'])
    assert_halted_for_good(b)


def test_kill_switch_stops_a_sale_too(make, mode):
    b = make()
    fills = [b.rh.fill] if mode == 'LIVE' else []
    b.play(*DIP, *fills, 95)
    before = list(orders(b))
    b.play(95, 95, 95, lambda: halt_inside(b, b.runner.broker, 'holdings'), 110)
    assert orders(b) == before
    assert_halted_for_good(b)


# ---------------- the kill switch during a restart ----------------
def test_kill_switch_while_the_login_is_checked_after_a_restart(make):
    b = make(automation_enabled=True)
    b.play(100, 100, 100)
    b.restart()  # the last prices are kept, so the next dip would be bought at once
    halt_inside(b, b.runner, 'login_check')
    b.play(95, 95)
    assert orders(b) == []
    assert_halted_for_good(b)


def test_kill_switch_that_overlaps_an_automatic_start_wins(make):
    """The bot starts after the switch is pressed, but before the halt is in the settings file."""
    b = make(automation_enabled=True)
    b.play(100, 100, 100)
    b.restart()
    pilot = Autopilot(b.runner, b.settings)
    save = b.settings.save
    ran = []

    def start_then_save(settings):
        b.settings.save = save
        # The pass reads the settings before the halt is in them, and trades after
        b.runner.run = lambda: ran.append(b.runner.stop_event.is_set())
        pilot.check()
        if b.runner.thread:
            b.runner.thread.join(5)
        save(settings)

    b.settings.save = start_then_save
    b.runner.halt(KILL)
    assert ran in ([], [True])  # never started, or started with the stop already set
    assert_halted_for_good(b)


def test_kill_switch_holds_while_the_program_runs_even_if_it_cannot_be_saved(make, monkeypatch):
    """A full disk: the automatic start must not bring the bot back, and the owner is told."""
    b = make(automation_enabled=True)
    b.play(100, 100, 100)

    def full_disk(settings):
        raise OSError('No space left on device')

    monkeypatch.setattr(b.settings, 'save', full_disk)
    with pytest.raises(OSError):
        b.runner.halt(KILL)
    assert [text for event, text in b.sent if event == 'halt' and 'could not be saved' in text]
    b.runner.set(running=False)
    Autopilot(b.runner, b.settings).check()
    if b.runner.thread:
        b.runner.stop_event.set()
        b.runner.thread.join(5)
    assert b.runner.thread is None
    started, message = b.runner.start()
    assert not started and KILL in message
    monkeypatch.undo()
    b.runner.halt(KILL)  # pressed again once there is room
    assert_halted_for_good(b)


def test_the_page_shows_a_halt_that_could_not_be_saved(load_app, monkeypatch):
    m, c, _ = load_app()

    def full_disk(settings):
        raise OSError('No space left on device')

    monkeypatch.setattr(m.SETTINGS, 'save', full_disk)
    answer = c.post('/api/bot/halt').get_json()
    assert not answer['success'] and 'space' not in answer['message']
    halted = c.get('/api/status').get_json()['halted']
    assert halted['reason'].startswith(KILL) and halted['unsaved']  # so the button can be pressed again
    monkeypatch.undo()
    assert c.post('/api/bot/halt').get_json()['success']
    assert 'unsaved' not in c.get('/api/status').get_json()['halted']
    assert c.post('/api/bot/resume').get_json()['success']
    assert c.get('/api/status').get_json()['halted'] is None


# ---------------- the program dies ----------------
def die(folder, mode, moment):
    """Run the bot in its own process until it dies. Returns the bot as it starts again."""
    env = {**os.environ, 'PYTHONPATH': os.pathsep.join([os.path.dirname(TESTS), TESTS])}
    child = [sys.executable, os.path.join(TESTS, 'crash_bot_child.py'), str(folder), mode, moment]
    done = subprocess.run(child, env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == CRASHED, done.stderr
    b = Bot(folder)
    b.rh.placed = json.loads((folder / ORDERS_FILE).read_text())
    return b


def test_a_crash_right_after_a_trade_keeps_it_once(tmp_path, mode):
    b = die(tmp_path, mode, 'trade saved')
    assert b.trades() == [(mode, 'BUY', 'AAA', 5)]
    price = b.store.trades()[0]['price']
    assert b.runner.book.shares('AAA') == 5
    assert b.runner.book.cash == pytest.approx(1_000 - 5 * price)
    b.play(95, 95)  # still a dip: not bought again
    assert b.trades() == [(mode, 'BUY', 'AAA', 5)]
    fills = [b.rh.fill] if mode == 'LIVE' else []
    b.play(100, 100, 100, 110, *fills, 110)  # and the position can still be sold
    assert [t[1] for t in b.trades()] == ['BUY', 'SELL']


def test_a_crash_right_after_a_sale_keeps_it_once(tmp_path, mode):
    b = die(tmp_path, mode, 'sale saved')
    assert [t[1] for t in b.trades()] == ['BUY', 'SELL']
    sale, purchase = b.store.trades()
    assert b.runner.book.shares('AAA') == 0
    assert b.runner.book.cash == pytest.approx(1_000 + 5 * (sale['price'] - purchase['price']))
    b.play(110, 110)
    assert len(b.trades()) == 2


@pytest.mark.parametrize('filled', [True, False])
def test_a_crash_right_after_a_real_order_is_sent_never_sends_it_again(tmp_path, filled):
    """The bot died before it learned the order's number, so it has to find the order again."""
    b = die(tmp_path, 'LIVE', 'order sent')
    [order] = b.rh.placed
    assert b.trades() == [] and b.runner.live.orders[0]['id'] is None
    if filled:
        b.rh.fill()
    b.play(95, 95)
    assert b.rh.placed[0] is order and len([o for o in b.rh.placed if o['state'] != 'cancelled']) == filled
    assert b.trades() == ([('LIVE', 'BUY', 'AAA', 5)] if filled else [])
    assert b.runner.live.shares('AAA') == (5 if filled else 0)


def test_a_crash_right_after_the_kill_switch_stays_halted(tmp_path, mode):
    b = die(tmp_path, mode, 'halted')
    assert orders(b) == []
    assert_halted_for_good(b)


# ---------------- a real order left open while the bot may not run (QA-021) ----------------
@pytest.fixture
def left_open(tmp_path):
    """The bot died right after sending an order for 5 AAA, trading is halted, and the program is back."""
    b = die(tmp_path, 'LIVE', 'order sent')
    b.settings.update(trading_halted={'at': '2026-12-26T10:00:00', 'reason': KILL}, automation_enabled=False)
    b.restart()
    b.time = 0.0
    b.pilot = Autopilot(b.runner, b.settings, clock=lambda: b.time)

    def restart():
        b.restart()
        b.pilot = Autopilot(b.runner, b.settings, clock=lambda: b.time)

    def look(after=0):
        """One round of the background thread, `after` seconds later. No order may come out of it."""
        b.time += after
        b.pilot.check()
        b.pilot.check_orders()
        assert not b.runner.running and len(b.rh.placed) == 1
        assert b.settings.load()['trading_halted']['reason'] == KILL

    b.look, b.restart_program = look, restart
    return b


def told(b):
    return [text for event, text in b.sent if event == 'error']


@pytest.mark.parametrize('filled', [0, 2, 5])
def test_a_halted_restart_cancels_the_order_a_crash_left_open(left_open, filled):
    b = left_open
    if filled:
        b.rh.fill(shares=filled)
    b.look()
    [order] = b.rh.placed
    assert order['state'] == ('filled' if filled == 5 else 'cancelled')
    assert b.runner.live.orders == [] and b.runner.live.shares('AAA') == filled
    assert b.runner.live.cash == pytest.approx(1_000 - filled * order['price'])
    assert b.trades() == ([('LIVE', 'BUY', 'AAA', filled)] if filled else [])
    assert [e['kind'] for e in b.store.events()].count('cancel') == (filled < 5)
    [message] = told(b)
    assert 'No real order is open' in message and 'BUY 5 AAA' in message
    b.look(3600)
    assert len(told(b)) == 1 and len(b.trades()) == bool(filled)  # nothing twice
    assert_halted_for_good(b)


def test_the_background_thread_looks_for_open_orders_also_when_the_settings_are_unreadable(left_open, monkeypatch):
    b = left_open
    b.rh.fill(shares=2)
    (b.folder / 'bot_settings.json').write_text('{broken')

    class OneRound(Exception):
        pass

    def end(seconds):
        raise OneRound

    monkeypatch.setattr('tradingbot.autopilot.time.sleep', end)
    with pytest.raises(OneRound):
        b.pilot._run()
    assert b.rh.placed[0]['state'] == 'cancelled' and b.trades() == [('LIVE', 'BUY', 'AAA', 2)]


def test_an_open_order_is_cancelled_after_a_switch_to_paper_too(left_open):
    b = left_open
    b.settings.update(trading_mode='paper')
    b.look()
    assert b.rh.placed[0]['state'] == 'cancelled' and b.runner.live.orders == []


def test_a_cancel_that_fails_is_repeated_and_the_owner_is_told_once(left_open):
    b = left_open
    cancel, tries = b.rh.cancel, []

    def broken(order_id):
        tries.append(order_id)
        raise ConnectionError('no route')

    b.rh.cancel = broken
    b.look()
    assert tries and b.rh.placed[0]['state'] == 'confirmed' and b.runner.live.orders
    [message] = told(b)
    assert 'may still be open' in message and 'BUY 5 AAA' in message and 'no route' not in message
    assert 'cancel' not in [e['kind'] for e in b.store.events()]  # not recorded as done
    seen = len(tries)
    b.look(1)
    assert len(tries) == seen  # waits before asking again
    b.look(3600)
    assert len(tries) > seen and len(told(b)) == 1
    b.rh.fill(shares=3)  # meanwhile part of it filled
    b.rh.cancel = cancel
    b.restart_program()  # and the program restarted once more
    b.look()
    assert b.rh.placed[0]['state'] == 'cancelled' and b.runner.live.orders == []
    assert b.trades() == [('LIVE', 'BUY', 'AAA', 3)]


def test_a_cancel_that_is_accepted_but_not_done_yet_is_not_taken_for_done(left_open):
    b = left_open
    b.rh.cancel = lambda order_id: None  # Robinhood's answer when a cancellation is only requested
    b.look()
    assert b.runner.live.orders and 'may still be open' in told(b)[0]
    b.rh.fill()  # it filled before the cancellation got through
    b.look(3600)
    assert b.runner.live.orders == [] and b.trades() == [('LIVE', 'BUY', 'AAA', 5)]


def test_an_order_that_cannot_be_looked_up_stays_on_record_until_it_can(left_open):
    b = left_open
    b.rh.lookups_fail = True
    b.look()
    b.look(3600)
    assert b.runner.live.orders[0]['id'] is None and len(told(b)) == 1
    b.rh.lookups_fail = False
    b.look(3600)
    assert b.rh.placed[0]['state'] == 'cancelled' and b.runner.live.orders == []
    assert len(told(b)) == 2


def test_an_order_with_an_unreadable_status_is_cancelled_anyway_but_kept_on_record(left_open):
    b = left_open
    b.runner.live.orders[0]['id'] = b.rh.placed[0]['id']
    b.runner.live.save()
    b.rh.lookups_fail = True
    b.look()
    assert b.rh.placed[0]['state'] == 'cancelled'
    assert b.runner.live.orders and 'may still be open' in told(b)[0]  # not confirmed, so not forgotten
    b.rh.lookups_fail = False
    b.look(3600)
    assert b.runner.live.orders == []


def test_an_order_robinhood_never_got_is_forgotten_only_after_a_while(left_open):
    b = left_open
    [sent] = b.rh.placed
    b.rh.placed = [{**sent, 'key': 'an order of the owner'}]
    b.look()
    assert b.runner.live.orders  # it may still show up
    order = b.runner.live.orders[0]
    placed = dt.datetime.fromisoformat(order['placed_at'])
    order['placed_at'] = (placed - dt.timedelta(seconds=LOST_ORDER_SECONDS)).isoformat()
    b.look(3600)
    assert b.runner.live.orders == [] and b.trades() == []
    assert b.rh.placed[0]['state'] == 'confirmed'  # the owner's own order is left alone


def test_without_a_connection_nothing_is_asked_and_the_owner_is_told_why(left_open):
    b = left_open
    b.rh.problem = lambda: 'Connect Robinhood again.'
    b.rh.find = b.rh.status = b.rh.cancel = lambda *args: pytest.fail('asked without a connection')
    b.look()
    assert b.runner.live.orders and told(b)[0].endswith('Reason: Connect Robinhood again.')


def test_an_order_is_cancelled_even_if_the_activity_record_cannot_be_written(left_open, monkeypatch):
    b = left_open

    def full_disk(*args):
        raise OSError('No space left on device')

    monkeypatch.setattr(b.store, 'record_event', full_disk)
    b.look()
    assert b.rh.placed[0]['state'] == 'cancelled' and b.runner.live.orders == []


def test_open_orders_are_never_handled_twice_at_once(left_open):
    """Start and a second look are refused while orders are being cancelled, and the locks stay free."""
    b = left_open
    b.settings.update(trading_halted=None)
    b.rh.fill(shares=2)
    status, seen = b.rh.status, []

    def look_around(order_id):
        assert not b.runner.lock.locked() and not b.runner.paper_lock.locked() and not b.pilot.lock.locked()
        seen.append(b.runner.start())
        assert b.runner.clear_open_orders()
        return status(order_id)

    b.rh.status = look_around
    b.pilot.check_orders()
    assert seen and all(not started and 'cancelling' in message for started, message in seen)
    assert b.trades() == [('LIVE', 'BUY', 'AAA', 2)] and b.runner.thread is None
    b.rh.status = status
    started, _ = b.runner.start()  # possible again afterwards
    b.runner.stop_event.set()
    b.runner.thread.join(5)
    assert started


def test_a_running_bot_keeps_its_own_orders(left_open):
    b = left_open
    b.runner.set(running=True)
    b.pilot.check_orders()
    assert b.rh.placed[0]['state'] == 'confirmed' and b.runner.live.orders and not told(b)


def test_on_paper_the_brokerage_is_not_asked_about_orders(tmp_path):
    b = Bot(tmp_path)
    b.rh.problem = b.rh.find = b.rh.status = b.rh.cancel = lambda *args: pytest.fail('asked about real orders')
    b.play(*DIP, 95)
    b.runner.halt(KILL)
    Autopilot(b.runner, b.settings).check_orders()
    assert b.trades() == [('PAPER', 'BUY', 'AAA', 5)] and not told(b)
