"""BotRunner, RobinhoodBroker and SettingsFile on their own, without Flask."""

import threading

import pytest

from tradingbot.bot import BotRunner
from tradingbot.broker import LiveTradingDisabled, RobinhoodBroker
from tradingbot.paper import PaperPortfolio
from tradingbot.settings import SettingsFile, default_settings, stocks_from, validate_risk_settings
from tradingbot.storage import Store


@pytest.fixture
def runner(tmp_path):
    store = Store.next_to(str(tmp_path / 'bot_settings.json'))
    settings = SettingsFile(str(tmp_path / 'bot_settings.json'))
    logs = []
    r = BotRunner(
        broker=None,
        settings=settings,
        store=store,
        paper=PaperPortfolio(store),
        paper_lock=threading.Lock(),
        login_check=lambda: None,
        log=logs.append,
    )
    r.logs = logs
    return r


def test_settings_defaults_and_update(tmp_path):
    sf = SettingsFile(str(tmp_path / 's.json'))
    assert sf.load() == default_settings()
    sf.update(stocks=['ABC'], pdt_state={'x': 1})
    assert sf.load()['stocks'] == ['ABC']
    sf.update(pdt_state=None)
    assert 'pdt_state' not in sf.load()
    assert stocks_from({'stocks': []}) == default_settings()['stocks']


def test_validate_risk_settings():
    s = default_settings()
    assert validate_risk_settings(s) is None
    s['stop_loss_pct'] = 0.9
    assert 'stop_loss_pct' in validate_risk_settings(s)
    s['stop_loss_pct'] = 'abc'
    assert 'number' in validate_risk_settings(s)


def test_login_failure_stops_with_error(runner):
    runner.login_check = lambda: 'Missing credentials'
    runner.set(running=True)
    runner.run()
    snap = runner.snapshot()
    assert snap['running'] is False and snap['error'] == 'Missing credentials'


def test_start_refused_when_halted_and_resume_clears(runner):
    runner.halt('test halt')
    assert runner.stop_event.is_set()
    started, message = runner.start()
    assert not started and 'test halt' in message
    runner.resume()
    assert 'trading_halted' not in runner.settings.load()


def test_start_is_single_instance(runner):
    gate = threading.Event()
    runner.run = lambda: gate.wait(2)
    assert runner.start() == (True, 'Bot started')
    assert runner.start() == (False, 'Bot is already running')
    gate.set()
    runner.thread.join(2)


def test_stop_when_not_running(runner):
    assert runner.stop() == (False, 'Bot is not running')


def test_trade_log_keeps_50_newest(runner):
    for i in range(60):
        runner.add_trade_log('X', 'BUY', 1, i)
    log = runner.snapshot()['trade_log']
    assert len(log) == 50 and log[0]['price'] == 59


class FakeRH:
    class account:
        build_user_profile = staticmethod(lambda: {'cash': '12.5', 'equity': '100'})
        build_holdings = staticmethod(
            lambda: {'AAA': {'quantity': '3', 'average_buy_price': '10', 'equity': '33', 'percent_change': '10'}}
        )

    class stocks:
        get_latest_price = staticmethod(lambda symbols: ['1.5', None, 'bad'][: len(symbols)])

    class options:
        get_open_option_positions = staticmethod(
            lambda: [
                {'quantity': '2', 'chain_symbol': 'AAA', 'option_id': 'o1', 'average_price': '150'},
                {'quantity': '0', 'chain_symbol': 'ZZZ'},
            ]
        )
        get_option_instrument_data_by_id = staticmethod(
            lambda i: {'type': 'call', 'strike_price': '20', 'expiration_date': '2027-01-15'}
        )
        get_option_market_data_by_id = staticmethod(lambda i: [{'adjusted_mark_price': '3.0'}])


def test_broker_reads():
    b = RobinhoodBroker(FakeRH)
    assert b.account() == {'cash': 12.5, 'equity': 100.0}
    assert b.latest_prices(['A', 'B', 'C']) == {'A': 1.5, 'B': 0.0, 'C': 0.0}
    assert b.holdings(['AAA', 'BBB']) == {'AAA': 3.0, 'BBB': 0}
    holdings, info = b.holdings_detail(['BBB'])
    assert holdings == {'AAA': 3.0, 'BBB': 0}
    assert info['AAA']['configured'] is False and info['BBB']['configured'] is True
    [opt] = b.options_positions()
    assert opt['type'] == 'CALL' and opt['avg_price'] == 1.5 and opt['current_price'] == 3.0
    assert opt['percent_change'] == 100 and opt['equity'] == 600


def test_broker_orders_disabled():
    b = RobinhoodBroker(FakeRH)
    with pytest.raises(LiveTradingDisabled):
        b.buy_limit('AAA', 1, 1.0)
    with pytest.raises(LiveTradingDisabled):
        b.sell_limit('AAA', 1, 1.0)
