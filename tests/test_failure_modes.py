"""
Break things on purpose and check that the bot fails safely: no order, halts kept, money
reconciled, owner told. Each test matches a row in docs/architecture/failure-modes.md.
"""

import datetime as dt
import json
import os
import random
import socket
import threading

import pytest
from conftest import OutsideNetworkBlocked
from test_app_security import load_app  # noqa: F401  (fixture)

from tradingbot.bot import BotRunner
from tradingbot.broker import RobinhoodBroker
from tradingbot.market_clock import MarketClock
from tradingbot.notify import Notifier
from tradingbot.paper import PaperPortfolio
from tradingbot.secret_store import SecretStore
from tradingbot.settings import SettingsFile, default_settings, validate_risk_settings
from tradingbot.storage import Store

BUY_SETTINGS = {
    'sma_window': 3,
    'trading_buffer': 0.01,
    'check_interval': 5,
    'max_cash_per_stock': 0.25,
    'paper_starting_cash': 1_000,
    'stop_loss_pct': 0,
    'max_daily_loss_pct': 0,
    'pdt_guard': False,
}
# Three flat prices fill the SMA window, then a dip that makes the strategy buy
DIP = [100, 100, 100, 95]


class AlwaysOpen:
    def status(self):
        return {'open': True, 'reason': 'Open', 'closes_at': None, 'next_open': None, 'early_close': False}

    def trading_days_back(self, day, count):
        return [day - dt.timedelta(days=i) for i in range(count)]


class ScriptedBroker:
    """Plays one step per loop pass: {symbol: price}, or an exception to raise from `fail_in`."""

    def __init__(self, steps, fail_in='latest_prices'):
        self.steps = list(steps)
        self.fail_in = fail_in
        self.step = None

    def _call(self, name, value):
        if self.fail_in == name and isinstance(self.step, Exception):
            raise self.step
        return value

    def account(self):
        self.step = self.steps.pop(0)
        return self._call('account', {'cash': 50_000.0, 'equity': 50_000.0})

    def latest_prices(self, symbols):
        return self._call('latest_prices', dict(self.step) if isinstance(self.step, dict) else {})

    def holdings(self, symbols):
        return self._call('holdings', dict.fromkeys(symbols, 0))


class Recorder:
    name = 'recorder'

    def __init__(self):
        self.titles = []

    def send(self, title, message, priority='default'):
        self.titles.append(title)


@pytest.fixture
def make_bot(tmp_path):
    """make_bot(steps, stocks, fail_in, **settings) -> a runner that stops when the steps run out."""
    stores = []

    def _make(steps, stocks=('AAA',), fail_in='latest_prices', **settings):
        path = tmp_path / 'bot_settings.json'
        path.write_text(json.dumps({**BUY_SETTINGS, 'stocks': list(stocks), **settings}))
        store = Store(str(tmp_path / 'bot.sqlite3'))
        stores.append(store)
        broker = ScriptedBroker(steps, fail_in)
        runner = BotRunner(
            broker=broker,
            settings=SettingsFile(str(path)),
            store=store,
            paper=PaperPortfolio(store),
            paper_lock=threading.Lock(),
            login_check=lambda: None,
            clock_factory=lambda settings: AlwaysOpen(),
            log=lambda message: None,
        )
        recorder = Recorder()
        runner.notifier = Notifier([recorder], background=False, settings_loader=runner.settings.load)
        runner.sent = recorder.titles

        def sleep(seconds):
            if not broker.steps:
                runner.stop_event.set()

        runner.sleep = sleep
        return runner

    yield _make
    for store in stores:
        store.close()


def sides(runner):
    return [t['side'] for t in reversed(runner.store.trades())]


def steps(prices, symbol='AAA'):
    return [{symbol: p} for p in prices]


# ---------------- broker and market data ----------------


@pytest.mark.parametrize('call', ['account', 'latest_prices', 'holdings'])
def test_broker_outage_places_no_order_tells_the_owner_and_recovers(make_bot, call):
    outage = [ConnectionError('Robinhood is down')] * 2
    runner = make_bot(steps(DIP[:3]) + outage + steps([95]), fail_in=call)
    runner.run()
    assert sides(runner) == ['BUY']  # only after the outage, from a real price
    assert runner.sent.count('⚠️ Bot error') == 1  # told once, not on every pass
    assert runner.running is False


def test_missing_price_never_trades_a_held_position(make_bot):
    """A missing quote must not look like a crash to $0 and trigger the stop-loss."""
    runner = make_bot(steps(DIP + [0.0, 0.0]), stop_loss_pct=0.05, max_daily_loss_pct=0.05)
    runner.run()
    assert sides(runner) == ['BUY']
    assert runner.paper.shares('AAA') > 0
    assert 'trading_halted' not in runner.settings.load()


@pytest.mark.parametrize('raw', [None, '', 'n/a', 'nan', 'inf', '-inf', '-5'])
def test_broker_turns_unusable_quotes_into_no_price(raw):
    class RH:
        class stocks:
            get_latest_price = staticmethod(lambda symbols: [raw])

    assert RobinhoodBroker(RH).latest_prices(['AAA']) == {'AAA': 0.0}


def test_short_quote_list_leaves_the_rest_without_a_price():
    class RH:
        class stocks:
            get_latest_price = staticmethod(lambda symbols: ['10'])

    assert RobinhoodBroker(RH).latest_prices(['AAA', 'BBB']) == {'AAA': 10.0, 'BBB': 0.0}


def test_one_broken_symbol_does_not_stop_the_others(make_bot):
    both = [{'BBB': p} for p in DIP]  # AAA has no entry at all
    runner = make_bot(both, stocks=('AAA', 'BBB'))
    runner.run()
    assert [t['symbol'] for t in runner.store.trades()] == ['BBB']


# ---------------- halts ----------------


def test_daily_loss_limit_halts_before_any_other_order_and_survives_a_restart(make_bot):
    crash = steps(DIP + [60, 60])
    runner = make_bot(crash, max_cash_per_stock=1, max_daily_loss_pct=0.05)
    runner.run()
    assert sides(runner) == ['BUY']
    assert '🛑 Trading halted' in runner.sent
    restarted = make_bot(steps(DIP), trading_halted=runner.settings.load()['trading_halted'])
    assert restarted.start()[0] is False


def test_halt_during_a_pass_stops_the_remaining_symbols(make_bot):
    """The kill switch is pressed just as the first of two orders is filled."""
    runner = make_bot([{'AAA': p, 'BBB': p} for p in DIP], stocks=('AAA', 'BBB'))
    record = runner.store.record_trade

    def record_then_halt(*args, **kwargs):
        record(*args, **kwargs)
        runner.halt('Kill switch pressed')

    runner.store.record_trade = record_then_halt
    runner.run()
    assert [t['symbol'] for t in runner.store.trades()] == ['AAA']


def test_halt_while_starting_wins(make_bot):
    """A halt that lands between the 'is it halted?' check and the start must not be cleared."""
    runner = make_bot(steps(DIP))
    load, ran = runner.settings.load, []
    runner.run = lambda: ran.append(runner.stop_event.is_set())

    def load_then_halt():
        settings = load()
        runner.settings.load = load
        runner.halt('Kill switch pressed')
        return settings

    runner.settings.load = load_then_halt
    started, _ = runner.start()
    if started:
        runner.thread.join(2)
    assert ran in ([], [True])  # never started, or started with the stop already set


def test_settings_save_that_overlaps_the_kill_switch_keeps_the_halt(load_app, monkeypatch):
    m, c, _ = load_app()
    from tradingbot.web import api

    def validate_while_halting(settings):
        m.RUNNER.halt('Kill switch pressed')
        return validate_risk_settings(settings)

    monkeypatch.setattr(api, 'validate_risk_settings', validate_while_halting)
    assert c.post('/api/settings', json={'stop_loss_pct': 0.07}).get_json()['success']
    saved = m.SETTINGS.load()
    assert saved['stop_loss_pct'] == 0.07
    assert saved['trading_halted']['reason'] == 'Kill switch pressed'


@pytest.mark.parametrize('strategy', ['saved', 'bullish'])
def test_applying_a_strategy_keeps_the_halt(load_app, strategy):
    m, c, _ = load_app()
    m.RUNNER.halt('test')
    assert c.post('/api/apply-strategy', json={'strategy': strategy}).get_json()['success']
    assert m.SETTINGS.load()['trading_halted']['reason'] == 'test'


# ---------------- settings file ----------------


def test_simultaneous_settings_updates_lose_nothing(tmp_path):
    settings = SettingsFile(str(tmp_path / 's.json'))
    errors = []

    def write(n):
        try:
            for i in range(20):
                settings.update(**{f'key_{n}_{i}': i})
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=write, args=(n,)) for n in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors
    saved = settings.load()
    assert [k for n in range(6) for i in range(20) if (k := f'key_{n}_{i}') not in saved] == []


def test_failed_save_leaves_the_old_settings(tmp_path):
    settings = SettingsFile(str(tmp_path / 's.json'))
    settings.update(trading_halted={'reason': 'keep me'})
    with pytest.raises(TypeError):
        settings.update(stocks=object())  # json fails half way through writing
    assert settings.load()['trading_halted'] == {'reason': 'keep me'}


def test_unreadable_settings_refuse_to_start(make_bot):
    """Falling back to defaults would drop a halt and the owner's risk limits."""
    runner = make_bot(steps(DIP))
    with open(runner.settings.path, 'w') as f:
        f.write('{"trading_halted": {"rea')
    started, message = runner.start()
    assert not started and 'settings' in message.lower()
    assert runner.running is False


@pytest.mark.parametrize(
    'bad',
    [
        {'check_interval': 0},  # would hammer Robinhood without a pause
        {'check_interval': -30},
        {'check_interval': 'soon'},
        {'check_interval': None},
        {'sma_window': 0},  # divides by zero
        {'sma_window': 1},  # a price is never above or below its own average
        {'trading_buffer': -0.01},  # buys and sells on the same price
        {'trading_buffer': float('nan')},
        {'min_shares_to_buy': -1},
        {'stocks': 'QQQ'},  # would trade the tickers Q, Q and Q
        {'stocks': ['QQQ', 5]},
        {'stocks': ['QQQ; DROP']},
        {'stop_loss_pct': float('inf')},
    ],
)
def test_settings_that_would_break_the_loop_are_refused(bad):
    assert validate_risk_settings({**default_settings(), **bad}) is not None


def test_default_and_preset_settings_are_valid():
    from tradingbot.presets import MARKET_PRESETS, preset_changes

    assert validate_risk_settings(default_settings()) is None
    for name in MARKET_PRESETS:
        assert validate_risk_settings({**default_settings(), **preset_changes(name)}) is None, name


# ---------------- secrets file ----------------

SECRET = 'scrypt-do-not-show-me'
DAMAGED_SECRETS = {
    'half written': f'{{"dashboard_password_hash": "{SECRET}'.encode(),
    'empty': b'',
    'zeros after a power cut': b'\0' * 64,
    'not text': b'\xff\xfe' + SECRET.encode(),
    'not a set of values': f'["{SECRET}"]'.encode(),
    'just null': b'null',
    'nested too deeply': b'[' * 200_000,
    'password erased': b'{"dashboard_password_hash": ""}',
    'password is null': b'{"dashboard_password_hash": null}',
    'password is not text': b'{"dashboard_password_hash": 12345}',
}


@pytest.fixture
def secrets_file(tmp_path):
    """Where load_app's dashboard keeps its secrets."""
    path = tmp_path / 'data' / '.bot_secrets.json'
    path.parent.mkdir()
    return path


@pytest.mark.parametrize('damage', DAMAGED_SECRETS)
def test_damaged_secrets_file_refuses_to_open_the_dashboard(load_app, secrets_file, capfd, damage):
    """QA-015: read as empty, it would turn off the password. The file is kept so it can be repaired."""
    secrets_file.write_bytes(DAMAGED_SECRETS[damage])
    with pytest.raises(SystemExit) as stopped:
        load_app()
    message = str(stopped.value.code)
    assert str(secrets_file) in message and 'did not start' in message
    out, err = capfd.readouterr()
    assert SECRET not in message + out + err
    assert secrets_file.read_bytes() == DAMAGED_SECRETS[damage]


def test_damaged_secrets_file_refuses_to_open_in_the_cloud_even_with_a_password_set(load_app, secrets_file):
    secrets_file.write_bytes(DAMAGED_SECRETS['half written'])
    with pytest.raises(SystemExit):
        load_app(cloud=True, password='hunter22')


def test_secrets_file_that_cannot_be_opened_refuses_to_open_the_dashboard(load_app, secrets_file):
    secrets_file.mkdir()  # like a permission problem, but also works when the tests run as root
    with pytest.raises(SystemExit) as stopped:
        load_app()
    assert 'could not be opened' in str(stopped.value.code)


def test_damaged_secrets_file_keeps_secrets_still_in_the_settings_file(load_app, secrets_file):
    """An old install's secrets move across at startup; a failed move must not lose them."""
    secrets_file.write_bytes(DAMAGED_SECRETS['half written'])
    old = {'stocks': ['QQQ'], 'dashboard_password_hash': 'old-hash'}
    with pytest.raises(SystemExit):
        load_app(settings=old)
    assert json.loads((secrets_file.parent / 'bot_settings.json').read_text()) == old


def test_new_install_without_a_secrets_file_still_opens(load_app, secrets_file):
    _, client, _ = load_app()
    assert client.get('/api/status').status_code == 200


@pytest.mark.parametrize('damage', DAMAGED_SECRETS)
def test_secrets_file_damaged_while_running_keeps_the_dashboard_closed(load_app, secrets_file, damage):
    m, client, _ = load_app()
    m.set_dashboard_password('correct horse')
    client.application.config['PROPAGATE_EXCEPTIONS'] = False  # answer as the real server does
    secrets_file.write_bytes(DAMAGED_SECRETS[damage])
    answers = [
        client.get('/api/status'),
        client.get('/settings'),
        client.post('/api/setup-password', json={'password': 'intruder'}),
        client.post('/api/skip-password'),
    ]
    assert [r.status_code for r in answers] == [500] * 4
    assert all(SECRET not in r.get_data(as_text=True) for r in answers)
    assert secrets_file.read_bytes() == DAMAGED_SECRETS[damage]  # nothing was saved over it


def test_failed_secrets_save_leaves_the_old_secrets(tmp_path):
    store = SecretStore(str(tmp_path / '.bot_secrets.json'))
    store.set('dashboard_password_hash', 'keep me')
    with pytest.raises(TypeError):
        store.set('rh_token', object())  # json fails half way through writing
    assert store.get('dashboard_password_hash') == 'keep me'
    assert [p.name for p in tmp_path.iterdir()] == ['.bot_secrets.json']  # no half-written copy of the secrets


def test_secrets_are_on_disk_before_they_replace_the_old_file(tmp_path, monkeypatch):
    """Otherwise a power cut can leave the new name pointing at an empty file."""
    steps_taken = []
    real_fsync, real_replace = os.fsync, os.replace
    monkeypatch.setattr(os, 'fsync', lambda fd: (steps_taken.append('flush'), real_fsync(fd)))
    monkeypatch.setattr(os, 'replace', lambda a, b: (steps_taken.append('replace'), real_replace(a, b)))
    SecretStore(str(tmp_path / '.bot_secrets.json')).set('rh_token', 'abc')
    assert steps_taken == ['flush', 'replace']


@pytest.mark.skipif(os.name == 'nt', reason='Windows has no owner-only file modes')
def test_leftover_temporary_file_does_not_loosen_the_secrets_permissions(tmp_path):
    leftover = tmp_path / '.bot_secrets.json.tmp'
    leftover.write_text('{"half')
    leftover.chmod(0o644)
    store = SecretStore(str(tmp_path / '.bot_secrets.json'))
    store.set('rh_token', 'abc')
    assert os.stat(store.path).st_mode & 0o777 == 0o600


def test_moving_secrets_out_of_the_settings_keeps_the_settings_if_it_fails(tmp_path, monkeypatch):
    settings = tmp_path / 'bot_settings.json'
    old = {'trading_halted': {'reason': 'keep me'}, 'rh_token': 'abc'}
    settings.write_text(json.dumps(old))
    store = SecretStore(str(tmp_path / '.bot_secrets.json'))
    real_replace = os.replace

    def crash_on_settings(source, target):
        if str(target) == str(settings):
            raise OSError('power cut')
        real_replace(source, target)

    monkeypatch.setattr(os, 'replace', crash_on_settings)
    with pytest.raises(OSError):
        store.migrate_from_settings(str(settings))
    assert json.loads(settings.read_text()) == old


# ---------------- money ----------------


def test_paper_money_reconciles_after_every_fill(tmp_path):
    """starting cash + realized P/L == cash + cost of open positions, whatever the order of fills."""
    store = Store(str(tmp_path / 'p.sqlite3'))
    paper = PaperPortfolio(store)
    paper.start(10_000)
    rng, realized = random.Random(7), 0.0
    for _ in range(400):
        symbol, price = rng.choice(['A', 'B', 'C']), round(rng.uniform(90, 110), 2)
        if rng.random() < 0.5:
            shares = int(paper.cash * rng.random() / price)
            if shares:
                paper.buy(symbol, shares, price)
        elif paper.shares(symbol):
            shares = rng.randint(1, int(paper.shares(symbol)))
            pnl, average = paper.sell(symbol, shares, price)
            realized += (price - average) * shares
            assert pnl == pytest.approx((price - average) * shares, abs=0.01)
        cost = sum(p['shares'] * p['avg_cost'] for p in paper.positions.values())
        assert paper.cash >= -1e-6
        assert paper.cash + cost == pytest.approx(10_000 + realized, rel=1e-9)
    reloaded = PaperPortfolio(store)
    assert (reloaded.cash, reloaded.positions) == (paper.cash, paper.positions)
    store.close()


# ---------------- time ----------------


@pytest.mark.parametrize(
    'day,open_utc_hour',
    [('2026-03-06', 14), ('2026-03-09', 13), ('2026-10-30', 13), ('2026-11-02', 14)],
)
def test_market_opens_at_930_eastern_on_both_sides_of_a_clock_change(day, open_utc_hour):
    opening = dt.datetime.fromisoformat(f'{day}T{open_utc_hour}:30:00+00:00')
    clock = MarketClock()
    assert clock.is_open(opening)
    assert not clock.is_open(opening - dt.timedelta(minutes=1))


# ---------------- the tests themselves ----------------


def test_tests_cannot_reach_a_real_service():
    with pytest.raises(OutsideNetworkBlocked):
        socket.create_connection(('api.robinhood.com', 443), timeout=1)
