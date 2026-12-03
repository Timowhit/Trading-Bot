"""Notifications: channels, toggles, error de-duplication, bot hooks and the API."""

import datetime as dt
import json
import threading

import pytest
from test_app_security import load_app  # noqa: F401  (fixture)

import tradingbot.notify as notify
from tradingbot.bot import BotRunner
from tradingbot.market_clock import ET
from tradingbot.notify import (
    DiscordChannel,
    Notifier,
    NtfyChannel,
    TelegramChannel,
    channels_from_env,
    daily_summary_message,
    trade_message,
)
from tradingbot.paper import PaperPortfolio
from tradingbot.settings import SettingsFile
from tradingbot.storage import Store


class Recorder:
    name = 'recorder'

    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def send(self, title, message, priority='default'):
        if self.fail:
            raise notify.NotifyError('boom')
        self.sent.append((title, message, priority))


@pytest.fixture
def posts(monkeypatch):
    calls = []
    monkeypatch.setattr(notify, '_post', lambda url, data, headers, timeout=10: calls.append((url, data, headers)))
    return calls


def test_channels_from_env():
    assert channels_from_env({}) == []
    env = {
        'NOTIFY_NTFY_TOPIC': 'my-bot',
        'NOTIFY_DISCORD_WEBHOOK': 'https://discord.com/api/webhooks/1/x',
        'NOTIFY_TELEGRAM_BOT_TOKEN': 't',
        'NOTIFY_TELEGRAM_CHAT_ID': '42',
        'NOTIFY_SMTP_HOST': 'smtp.example.com',
        'NOTIFY_EMAIL_TO': 'me@example.com',
    }
    assert [c.name for c in channels_from_env(env)] == ['ntfy', 'discord', 'telegram', 'email']
    # Telegram needs both values
    assert channels_from_env({'NOTIFY_TELEGRAM_BOT_TOKEN': 't'}) == []


def test_ntfy_request(posts):
    NtfyChannel('my bot/topic').send('🟢 PAPER BUY QQQ', 'Bought 5 QQQ', 'high')
    url, data, headers = posts[0]
    assert url == 'https://ntfy.sh/my%20bot%2Ftopic'
    assert data.decode() == 'Bought 5 QQQ'
    assert headers['Priority'] == '4'
    headers['Title'].encode('latin-1')  # emoji stripped: header must be latin-1
    assert headers['Title'] == 'PAPER BUY QQQ'


def test_discord_and_telegram_requests(posts):
    DiscordChannel('https://discord.com/api/webhooks/1/x').send('T', 'x' * 5000)
    body = json.loads(posts[0][1])
    assert len(body['content']) <= 1900 and body['allowed_mentions'] == {'parse': []}
    TelegramChannel('tok', '42').send('T', 'hi', 'low')
    url, data, _ = posts[1]
    assert url == 'https://api.telegram.org/bottok/sendMessage'
    assert json.loads(data) == {'chat_id': '42', 'text': 'T\nhi', 'disable_notification': True}


def test_post_refuses_plain_http():
    with pytest.raises(notify.NotifyError):
        notify._post('http://example.com/hook', b'x', {})


def test_toggles_and_test_event():
    rec = Recorder()
    settings = {'notify_trades': False}
    n = Notifier([rec], settings_loader=lambda: settings, background=False)
    assert not n.notify('trade', 't', 'm')
    assert n.notify('halt', 'h', 'm')
    assert n.notify('test', 'x', 'y')
    assert not n.notify('unknown-event', 'x', 'y')
    assert [s[0] for s in rec.sent] == ['h', 'x']


def test_no_channels_sends_nothing():
    assert not Notifier([], background=False).notify('halt', 'h', 'm')


def test_repeated_error_is_rate_limited():
    rec, now = Recorder(), [0]
    n = Notifier([rec], background=False, error_repeat_seconds=1800, clock=lambda: now[0])
    assert n.notify('error', 'e', 'Not authenticated')
    assert not n.notify('error', 'e', 'Not authenticated')
    assert n.notify('error', 'e', 'A different error')
    now[0] = 1801
    assert n.notify('error', 'e', 'Not authenticated')
    assert len(rec.sent) == 3


def test_failing_channel_is_logged_and_others_still_send():
    good, logs = Recorder(), []
    n = Notifier([Recorder(fail=True), good], background=False, log=logs.append)
    results = n.send_now('t', 'm')
    assert results == [('recorder', 'boom'), ('recorder', None)]
    assert good.sent and 'failed: boom' in logs[0]


def test_background_delivery():
    rec = Recorder()
    n = Notifier([rec])
    assert n.notify('halt', 'h', 'm')
    n.wait()
    assert rec.sent == [('h', 'm', 'default')]


def test_message_text():
    title, text = trade_message('SELL', 'QQQ', 5, 100.0, 'Price above SMA band', pnl=12.5)
    assert title == '🔴 PAPER SELL QQQ'
    assert '$500.00' in text and '+12.50' in text
    trades = [{'side': 'BUY', 'pnl': None}, {'side': 'SELL', 'pnl': 12.5}, {'side': 'SELL', 'pnl': -2.5}]
    title, text = daily_summary_message(dt.date(2026, 12, 1), trades, 1010.0, 1000.0)
    assert title == '📊 Daily summary Tue Dec 01'
    assert 'Trades: 3 (1 buys, 2 sells)' in text and '+10.00' in text and '1/2 winning' in text
    assert 'No trades today.' in daily_summary_message(dt.date(2026, 12, 1), [], None, None)[1]


@pytest.fixture
def runner(tmp_path):
    store = Store.next_to(str(tmp_path / 'bot_settings.json'))
    rec = Recorder()
    r = BotRunner(
        broker=None,
        settings=SettingsFile(str(tmp_path / 'bot_settings.json')),
        store=store,
        paper=PaperPortfolio(store),
        paper_lock=threading.Lock(),
        login_check=lambda: None,
        log=lambda *a: None,
        notifier=Notifier([rec], background=False),
    )
    r.rec = rec
    return r


def test_halt_and_login_failure_notify(runner):
    runner.halt('Daily loss limit hit')
    assert runner.rec.sent[-1][0] == '🛑 Trading halted' and runner.rec.sent[-1][2] == 'urgent'
    runner.login_check = lambda: 'Missing credentials'
    runner.set(running=True)
    runner.run()
    assert runner.rec.sent[-1][1] == 'Missing credentials'


def test_daily_summary_uses_that_days_trades_and_equity(runner):
    day = dt.date(2026, 12, 1)

    def at(hour):
        return dt.datetime(2026, 12, 1, hour, 0, tzinfo=ET)

    runner.store.record_trade(at(10), 'QQQ', 'BUY', 2, 100, 'x')
    runner.store.record_trade(at(11), 'QQQ', 'SELL', 2, 110, 'y', pnl=20.0)
    runner.store.record_trade(dt.datetime(2026, 12, 2, 10, tzinfo=ET), 'QQQ', 'BUY', 1, 1, 'next day')
    runner.store.record_equity(at(10), 1000, 800)
    runner.store.record_equity(at(15), 1020, 1020)
    runner.send_daily_summary(day)
    title, text, _ = runner.rec.sent[-1]
    assert 'Dec 01' in title and 'Trades: 2' in text and '+20.00' in text and '+2.00%' in text


def test_api_status_and_test(load_app):
    m, c, _ = load_app()
    assert c.get('/api/notifications').get_json()['channels'] == []
    assert c.post('/api/notifications/test').status_code == 400
    rec = Recorder()
    m.NOTIFIER.channels = [rec]
    data = c.get('/api/notifications').get_json()
    assert data['channels'] == ['recorder'] and data['events']['notify_trades'] is True
    r = c.post('/api/notifications/test')
    assert r.get_json()['success'] and rec.sent[0][0] == '✅ Trading bot test'
    m.NOTIFIER.channels = [Recorder(fail=True)]
    r = c.post('/api/notifications/test')
    assert r.status_code == 502 and 'boom' not in r.get_data(as_text=True)


def test_notification_toggles_save_through_settings_api(load_app):
    m, c, _ = load_app()
    assert c.post('/api/settings', json={'notify_trades': False}).get_json()['success']
    assert c.get('/api/notifications').get_json()['events']['notify_trades'] is False
