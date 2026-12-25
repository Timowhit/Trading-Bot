"""
Notifications: tell you about trades, halts, errors and the day's results.

Channels are turned on with environment variables (they hold webhook URLs and
tokens, so they're secrets and never go in bot_settings.json):

    ntfy (phone push, no account)  NOTIFY_NTFY_TOPIC, optional NOTIFY_NTFY_SERVER
    Discord                        NOTIFY_DISCORD_WEBHOOK
    Telegram                       NOTIFY_TELEGRAM_BOT_TOKEN + NOTIFY_TELEGRAM_CHAT_ID
    Email (SMTP)                   NOTIFY_SMTP_HOST, NOTIFY_SMTP_USER, NOTIFY_SMTP_PASSWORD,
                                   NOTIFY_EMAIL_TO, optional NOTIFY_SMTP_PORT (587), NOTIFY_EMAIL_FROM

Which events are sent is a setting (Settings page → Notifications). Messages are
sent from a background thread, so a slow or broken channel never delays trading.
"""

import json
import logging
import os
import queue
import smtplib
import threading
import time
import urllib.parse
import urllib.request
from email.message import EmailMessage

log = logging.getLogger(__name__)

# Event kinds and the setting that turns each on (all on by default)
EVENTS = {
    'trade': 'notify_trades',
    'halt': 'notify_halts',
    'error': 'notify_errors',
    'daily_summary': 'notify_daily_summary',
    'strategy': 'notify_strategy',
    'test': None,  # always sent
}

DEFAULT_TOGGLES = {setting: True for setting in EVENTS.values() if setting}

USER_AGENT = 'trading-bot-notifier/1.0'


class NotifyError(Exception):
    pass


def _post(url, data, headers, timeout=10):
    """POST bytes; raise NotifyError on a non-2xx answer or a network failure."""
    if not url.startswith('https://'):
        raise NotifyError('only https URLs are allowed')
    req = urllib.request.Request(url, data=data, headers={'User-Agent': USER_AGENT, **headers}, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if not 200 <= resp.status < 300:
                raise NotifyError(f'HTTP {resp.status}')
    except NotifyError:
        raise
    except Exception as e:  # URLError, HTTPError, timeouts
        raise NotifyError(str(e)) from None


# ---------------- channels ----------------


class NtfyChannel:
    name = 'ntfy'

    def __init__(self, topic, server='https://ntfy.sh'):
        self.url = server.rstrip('/') + '/' + urllib.parse.quote(topic, safe='')

    def send(self, title, message, priority='default'):
        prio = {'low': '2', 'default': '3', 'high': '4', 'urgent': '5'}.get(priority, '3')
        # HTTP headers must be latin-1: emoji titles go in the body instead
        safe_title = title.encode('latin-1', 'ignore').decode('latin-1').strip() or 'Trading bot'
        _post(
            self.url,
            message.encode('utf-8'),
            {'Title': safe_title, 'Priority': prio, 'Content-Type': 'text/plain; charset=utf-8'},
        )


class DiscordChannel:
    name = 'discord'

    def __init__(self, webhook_url):
        self.url = webhook_url

    def send(self, title, message, priority='default'):
        content = f'**{title}**\n{message}'[:1900]  # Discord limit is 2000 characters
        body = json.dumps({'content': content, 'allowed_mentions': {'parse': []}}).encode()
        _post(self.url, body, {'Content-Type': 'application/json'})


class TelegramChannel:
    name = 'telegram'

    def __init__(self, bot_token, chat_id):
        self.url = f'https://api.telegram.org/bot{bot_token}/sendMessage'
        self.chat_id = chat_id

    def send(self, title, message, priority='default'):
        body = json.dumps(
            {'chat_id': self.chat_id, 'text': f'{title}\n{message}'[:4000], 'disable_notification': priority == 'low'}
        ).encode()
        _post(self.url, body, {'Content-Type': 'application/json'})


class EmailChannel:
    name = 'email'

    def __init__(self, host, port, user, password, to_addr, from_addr=None):
        self.host, self.port = host, int(port)
        self.user, self.password = user, password
        self.to_addr, self.from_addr = to_addr, from_addr or user

    def send(self, title, message, priority='default'):
        msg = EmailMessage()
        msg['Subject'] = title
        msg['From'] = self.from_addr
        msg['To'] = self.to_addr
        msg.set_content(message)
        try:
            if self.port == 465:
                server = smtplib.SMTP_SSL(self.host, self.port, timeout=15)
            else:
                server = smtplib.SMTP(self.host, self.port, timeout=15)
                server.starttls()
            with server:
                if self.user:
                    server.login(self.user, self.password)
                server.send_message(msg)
        except Exception as e:
            raise NotifyError(str(e)) from None


def channels_from_env(env=None):
    """The channels whose environment variables are set."""
    env = os.environ if env is None else env

    def get(key):
        return (env.get(key) or '').strip()

    channels = []
    if get('NOTIFY_NTFY_TOPIC'):
        channels.append(NtfyChannel(get('NOTIFY_NTFY_TOPIC'), get('NOTIFY_NTFY_SERVER') or 'https://ntfy.sh'))
    if get('NOTIFY_DISCORD_WEBHOOK'):
        channels.append(DiscordChannel(get('NOTIFY_DISCORD_WEBHOOK')))
    if get('NOTIFY_TELEGRAM_BOT_TOKEN') and get('NOTIFY_TELEGRAM_CHAT_ID'):
        channels.append(TelegramChannel(get('NOTIFY_TELEGRAM_BOT_TOKEN'), get('NOTIFY_TELEGRAM_CHAT_ID')))
    if get('NOTIFY_SMTP_HOST') and get('NOTIFY_EMAIL_TO'):
        channels.append(
            EmailChannel(
                get('NOTIFY_SMTP_HOST'),
                get('NOTIFY_SMTP_PORT') or 587,
                get('NOTIFY_SMTP_USER'),
                get('NOTIFY_SMTP_PASSWORD'),
                get('NOTIFY_EMAIL_TO'),
                get('NOTIFY_EMAIL_FROM') or None,
            )
        )
    return channels


# ---------------- notifier ----------------


class Notifier:
    """
    notify(event, title, message) queues a message for every channel, if that event
    is turned on in settings. Repeated identical errors are sent at most once per
    `error_repeat_seconds`.

    Args:
        channels: list of channel objects (see channels_from_env)
        settings_loader: callable returning the settings dict (for the on/off toggles)
        background: False sends inline (tests)
    """

    def __init__(
        self,
        channels,
        settings_loader=dict,
        background=True,
        error_repeat_seconds=1800,
        clock=time.monotonic,
    ):
        self.channels = list(channels)
        self.settings_loader = settings_loader
        self.background = background
        self.error_repeat_seconds = error_repeat_seconds
        self.clock = clock
        self._last_error = {}  # message -> time last sent
        self._lock = threading.Lock()
        self._queue = queue.Queue(maxsize=200)
        self._worker = None
        self.last_result = None  # {'channel': ..., 'ok': bool, 'error': str} of the latest send

    @property
    def enabled(self):
        return bool(self.channels)

    def channel_names(self):
        return [c.name for c in self.channels]

    def event_enabled(self, event):
        setting = EVENTS.get(event)
        if setting is None:
            return event in EVENTS
        try:
            return bool(self.settings_loader().get(setting, DEFAULT_TOGGLES[setting]))
        except Exception:
            return DEFAULT_TOGGLES[setting]

    def notify(self, event, title, message, priority='default'):
        """Queue a notification. Returns True if it will be sent."""
        if not self.channels or not self.event_enabled(event):
            return False
        if event == 'error':
            now = self.clock()
            with self._lock:
                last = self._last_error.get(message)
                if last is not None and now - last < self.error_repeat_seconds:
                    return False
                self._last_error[message] = now
        item = (title, message, priority)
        if not self.background:
            self._deliver(*item)
            return True
        self._ensure_worker()
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            log.warning('Notification queue full; dropping a message')
            return False
        return True

    def send_now(self, title, message, priority='default'):
        """Send synchronously to every channel; returns [(channel name, error or None)]."""
        return self._deliver(title, message, priority)

    def _ensure_worker(self):
        with self._lock:
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._run, name='notifier', daemon=True)
                self._worker.start()

    def _run(self):
        while True:
            item = self._queue.get()
            try:
                self._deliver(*item)
            finally:
                self._queue.task_done()

    def wait(self, timeout=5):
        """Block until queued messages are sent (tests and shutdown)."""
        end = time.monotonic() + timeout
        while self._queue.unfinished_tasks and time.monotonic() < end:
            time.sleep(0.01)

    def _deliver(self, title, message, priority):
        results = []
        for channel in self.channels:
            try:
                channel.send(title, message, priority)
                results.append((channel.name, None))
            except Exception as e:
                # Never log the URL or token: the error text only
                log.warning(f'Notification via {channel.name} failed: {e}')
                results.append((channel.name, str(e)))
        if results:
            name, error = results[-1]
            self.last_result = {'channel': name, 'ok': error is None, 'error': error}
        return results


class NullNotifier(Notifier):
    """Used when nothing is configured (and as the default in tests)."""

    def __init__(self):
        super().__init__([], background=False)


# ---------------- message text ----------------


def trade_message(side, symbol, shares, price, reason, pnl=None, mode='PAPER'):
    emoji = '🟢' if side == 'BUY' else '🔴'
    title = f'{emoji} {mode} {side} {symbol}'
    text = f'{side} {shares:g} {symbol} @ ${price:,.2f} (${shares * price:,.2f})\nWhy: {reason}'
    if pnl is not None:
        text += f'\nRealized P/L: ${pnl:+,.2f}'
    return title, text


def daily_summary_message(day, trades, equity, start_equity, mode='PAPER'):
    """Text for the end-of-day summary. `trades` are journal rows for that day."""
    buys = sum(1 for t in trades if t['side'] == 'BUY')
    sells = [t for t in trades if t['side'] == 'SELL']
    realized = sum(t.get('pnl') or 0 for t in sells)
    wins = sum(1 for t in sells if (t.get('pnl') or 0) > 0)
    lines = [f'Trades: {len(trades)} ({buys} buys, {len(sells)} sells)']
    if sells:
        lines.append(f'Realized P/L: ${realized:+,.2f} · {wins}/{len(sells)} winning sells')
    if equity is not None:
        if start_equity:
            change = equity - start_equity
            lines.append(f'{mode.title()} equity: ${equity:,.2f} ({change:+,.2f}, {change / start_equity:+.2%} today)')
        else:
            lines.append(f'{mode.title()} equity: ${equity:,.2f}')
    if not trades:
        lines.append('No trades today.')
    return f'📊 Daily summary {day:%a %b %d}', '\n'.join(lines)
