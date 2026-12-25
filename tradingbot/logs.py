"""
The program's log: where messages go, how a line looks, and what must never appear in one.

Modules write with `log = logging.getLogger(__name__)`. Levels:
    debug     what happens at every price check (console only)
    info      what the bot did
    warning   something failed and the bot carried on
    error     something stopped working; log.exception() adds the traceback

A log that can't be written never stops the bot.
"""

import datetime as dt
import logging
import os
import re
import sys
import threading
from logging.handlers import RotatingFileHandler

from .market_clock import ET

LOG_FILE_NAME = 'bot.log'
MAX_FILE_BYTES = 2_000_000
OLD_FILES = 4  # bot.log.1 to bot.log.4, so about 10 MB in total

HIDDEN = '***'
# Environment variables whose values must not be logged, wherever they turn up
SECRET_VARIABLES = (
    'ROBINHOOD_USERNAME',
    'ROBINHOOD_PASSWORD',
    'ROBINHOOD_TOKEN',
    'ROBINHOOD_MFA_CODE',
    'DASHBOARD_PASSWORD',
    'FLASK_SECRET_KEY',
    'NOTIFY_NTFY_TOPIC',
    'NOTIFY_DISCORD_WEBHOOK',
    'NOTIFY_TELEGRAM_BOT_TOKEN',
    'NOTIFY_TELEGRAM_CHAT_ID',
    'NOTIFY_SMTP_USER',
    'NOTIFY_SMTP_PASSWORD',
    'NOTIFY_EMAIL_TO',
    'NOTIFY_EMAIL_FROM',
)
MIN_SECRET_LENGTH = 6  # hiding a shorter value would blank out ordinary words and numbers
# Errors from requests quote the address, and Robinhood's addresses hold the account number
SECRET_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r'(/(?:accounts|portfolios)/)[^/\s?&\'"]+',
        r'(\baccount[_ ]?(?:number|id|numbers)?[\'"]?\s*[=:]\s*[\'"]?)[A-Z0-9-]*\d[A-Z0-9-]*',
        r'(\bBearer\s+)[^\s\'",]+',
        r'(/api/webhooks/)[^\s\'"]+',
        r'(api\.telegram\.org/bot)[^/\s\'"]+',
        r'(\b\w*(?:token|password|passwd|secret|mfa_code|verifier)[\'"]?\s*[=:]\s*[\'"]?)[^\s\'",&}]+',
    )
)


def hide_secrets(text):
    """`text` with credentials, tokens, notification addresses and account numbers replaced by ***."""
    values = {os.environ.get(name, '') for name in SECRET_VARIABLES}
    for value in sorted(values, key=len, reverse=True):
        if len(value) >= MIN_SECRET_LENGTH:
            text = text.replace(value, HIDDEN)
    for pattern in SECRET_PATTERNS:
        text = pattern.sub(rf'\g<1>{HIDDEN}', text)
    return text


class LineFormatter(logging.Formatter):
    """`2026-12-28 09:30:05 ET INFO    bot: message`, in Eastern time wherever the server is."""

    def __init__(self):
        super().__init__('%(asctime)s %(levelname)-7s %(source)s: %(message)s')

    def formatTime(self, record, datefmt=None):
        return dt.datetime.fromtimestamp(record.created, ET).strftime('%Y-%m-%d %H:%M:%S ET')

    def format(self, record):
        record.source = record.name.removeprefix('tradingbot.')
        return hide_secrets(super().format(record))  # the whole text: a traceback quotes values too


class LogFile(RotatingFileHandler):
    """bot.log, readable only by its owner; at MAX_FILE_BYTES it becomes bot.log.1 and a new one starts."""

    def __init__(self, path):
        super().__init__(path, maxBytes=MAX_FILE_BYTES, backupCount=OLD_FILES, encoding='utf-8')

    def _open(self):
        return open(
            self.baseFilename,
            self.mode,
            encoding=self.encoding,
            errors='replace',
            opener=lambda path, flags: os.open(path, flags, 0o600),
        )

    def doRollover(self):
        """
        Move the old files up by one. Windows refuses while another program has bot.log open: then
        nothing moves and writing goes on. The standard version would throw the old files away.
        """
        if self.stream:
            self.stream.close()
            self.stream = None
        try:
            os.replace(self.baseFilename, f'{self.baseFilename}.0')
            for number in range(self.backupCount - 1, -1, -1):
                if os.path.exists(f'{self.baseFilename}.{number}'):
                    os.replace(f'{self.baseFilename}.{number}', f'{self.baseFilename}.{number + 1}')
        except OSError:
            pass
        self.stream = self._open()

    def handleError(self, record):
        """A full disk: the console still has the message."""


def log_to_console(stream=None):
    """Send the log to the console, a line at a time, and unexpected errors in threads to the log."""
    stream = stream or sys.stdout
    root = logging.getLogger()
    root.setLevel(logging.WARNING)  # other libraries
    logging.getLogger('tradingbot').setLevel(logging.DEBUG)
    logging.raiseExceptions = False  # a closed console must not fill stderr with the unhidden message
    if stream is not None:  # None when started without a console on Windows
        # A host's log is a pipe, which Python fills in large blocks: write each line as it happens.
        # Older Windows consoles can't show every character.
        stream.reconfigure(line_buffering=True, errors='replace')
        handler = logging.StreamHandler(stream)
        handler.setFormatter(LineFormatter())
        root.addHandler(handler)
    threading.excepthook = _log_thread_error


def _log_thread_error(args):
    if args.exc_type is SystemExit:
        return
    logging.getLogger('tradingbot').error(
        'A background task stopped because of an error', exc_info=(args.exc_type, args.exc_value, args.exc_traceback)
    )


def log_to_file(path):
    """
    Also keep the log in a file, without the lines of every price check. Call it only once this is
    known to be the only copy running: two programs can't share the file.
    """
    try:
        handler = LogFile(path)
    except OSError as e:
        logging.getLogger(__name__).warning(f'The log is not kept in a file: {e}')
        return
    handler.setLevel(logging.INFO)
    handler.setFormatter(LineFormatter())
    logging.getLogger().addHandler(handler)


class _Printed:
    """Looks like a file; every line printed to it becomes a log message."""

    def __init__(self, log):
        self.log = log

    def write(self, text):
        if text.strip():
            self.log.info(text.strip())
        return len(text)

    def flush(self):
        """Nothing is held back."""


def log_robin_stocks(helper, authentication):
    """robin_stocks prints its errors, account number included. Send them through the log instead."""
    printed = _Printed(logging.getLogger('tradingbot.robin_stocks'))
    helper.set_output(printed)
    # Its login code ignores set_output(), so give that module its own print()
    authentication.print = lambda *values, **_: printed.write(' '.join(map(str, values)))
