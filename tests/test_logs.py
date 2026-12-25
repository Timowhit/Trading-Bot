"""The log: what a line looks like, what never appears in it, and a file that stays small."""

import io
import logging
import os
import stat
import threading
from types import SimpleNamespace

import pytest

import tradingbot.logs as logs
from tradingbot.logs import HIDDEN, LineFormatter, LogFile, hide_secrets, log_robin_stocks, log_to_console, log_to_file

ACCOUNT = '5XX12345'
log = logging.getLogger('tradingbot.example')


@pytest.fixture(autouse=True)
def separate_logging(monkeypatch):
    """Give each test the root log to itself, and put everything back."""
    root, ours = logging.getLogger(), logging.getLogger('tradingbot')
    before, levels = list(root.handlers), (root.level, ours.level)
    monkeypatch.setattr(logging, 'raiseExceptions', logging.raiseExceptions)
    monkeypatch.setattr(threading, 'excepthook', threading.excepthook)
    yield
    for handler in [h for h in root.handlers if h not in before]:
        root.removeHandler(handler)
        handler.close()
    root.setLevel(levels[0])
    ours.setLevel(levels[1])


@pytest.fixture
def console():
    raw = io.BytesIO()
    log_to_console(io.TextIOWrapper(raw, encoding='ascii'))  # like an old Windows console
    return lambda: raw.getvalue().decode('ascii')


@pytest.fixture
def path(tmp_path, console):
    path = tmp_path / 'bot.log'
    log_to_file(str(path))
    return path


@pytest.fixture
def file_handler(path):
    return next(h for h in logging.getLogger().handlers if isinstance(h, LogFile))


def test_line_has_eastern_time_level_and_source():
    record = logging.LogRecord('tradingbot.bot', logging.WARNING, __file__, 1, 'Trading halted', None, None)
    record.created = 1798468205  # 2026-12-28 14:30:05 UTC
    assert LineFormatter().format(record) == '2026-12-28 09:30:05 ET WARNING bot: Trading halted'


@pytest.mark.parametrize(
    'text',
    [
        f'401 Client Error: Unauthorized for url: https://api.robinhood.com/accounts/{ACCOUNT}/positions/?nonzero=true',
        f'https://api.robinhood.com/positions/?account_number={ACCOUNT}&nonzero=true',
        f"{{'account_number': '{ACCOUNT}', 'buying_power': '1'}}",
        f'https://api.robinhood.com/portfolios/{ACCOUNT}/',
        f'Authorization: Bearer {ACCOUNT}',
        f"{{'access_token': '{ACCOUNT}', 'refresh_token': '{ACCOUNT}'}}",
        f'password={ACCOUNT}&grant_type=password',
        f'https://discord.com/api/webhooks/1/{ACCOUNT}',
        f'https://api.telegram.org/bot42:{ACCOUNT}/sendMessage',
    ],
)
def test_secrets_are_hidden(text):
    hidden = hide_secrets(text)
    assert ACCOUNT not in hidden and HIDDEN in hidden


def test_ordinary_messages_are_unchanged():
    text = 'PAPER BUY 5 QQQ @ $500.25 (Price below SMA band). Account cash: $1,234.56. No saved token found'
    assert hide_secrets(text) == text


@pytest.mark.parametrize('name', logs.SECRET_VARIABLES)
def test_values_of_secret_variables_are_hidden(monkeypatch, name):
    monkeypatch.setenv(name, 'Correct-Horse$1')
    assert hide_secrets('refused: Correct-Horse$1!') == f'refused: {HIDDEN}!'


def test_a_traceback_hides_secrets_too(path, console):
    try:
        raise RuntimeError(f'for url: https://api.robinhood.com/accounts/{ACCOUNT}/')
    except RuntimeError:
        log.exception('A price check failed')
    for text in (path.read_text(encoding='utf-8'), console()):
        assert 'Traceback' in text and ACCOUNT not in text


def test_price_check_details_stay_out_of_the_file(path, console):
    log.debug('QQQ: signal WAIT')
    log.info('Bot started')
    assert 'QQQ: signal WAIT' in console() and 'Bot started' in console()
    assert 'QQQ' not in path.read_text(encoding='utf-8') and 'Bot started' in path.read_text(encoding='utf-8')


def test_a_console_without_the_character_still_shows_the_line(path, console):
    log.info('Stop ≥ 5%')
    assert 'Stop ? 5%' in console()
    assert 'Stop ≥ 5%' in path.read_text(encoding='utf-8')


def test_file_does_not_grow_forever(monkeypatch, path, file_handler):
    monkeypatch.setattr(file_handler, 'maxBytes', 500)
    for number in range(200):
        log.info(f'Message {number:03}')
    files = sorted(p.name for p in path.parent.iterdir())
    assert files == ['bot.log', 'bot.log.1', 'bot.log.2', 'bot.log.3', 'bot.log.4']
    assert all((path.parent / name).stat().st_size <= 500 for name in files)
    newest_first = ''.join((path.parent / name).read_text(encoding='utf-8') for name in reversed(files))
    kept = [int(line.split()[-1]) for line in newest_first.splitlines()]
    assert kept == list(range(kept[0], 200))  # in order, up to the last one, none missing


def test_file_held_open_by_another_program_loses_nothing(monkeypatch, path, file_handler):
    """Windows refuses to rename it. Older files must stay, and new lines still be written."""
    (path.parent / 'bot.log.1').write_text('older')
    monkeypatch.setattr(file_handler, 'maxBytes', 100)

    def refuse(*_):
        raise PermissionError('in use')

    monkeypatch.setattr(os, 'replace', refuse)
    for number in range(20):
        log.info(f'Message {number}')
    assert len(path.read_text(encoding='utf-8').splitlines()) == 20
    assert (path.parent / 'bot.log.1').read_text() == 'older'


def test_a_full_disk_does_not_stop_the_caller(monkeypatch, file_handler, console, capsys):
    def full(*_):
        raise OSError(28, 'No space left on device')

    monkeypatch.setattr(file_handler, 'stream', SimpleNamespace(write=full, flush=lambda: None, close=lambda: None))
    log.info('Bot started')
    assert 'Bot started' in console() and capsys.readouterr().err == ''


def test_a_folder_that_cannot_be_written_only_warns(tmp_path, console):
    log_to_file(str(tmp_path / 'missing' / 'bot.log'))
    assert 'not kept in a file' in console()


@pytest.mark.skipif(os.name == 'nt', reason='Windows has no owner-only permission bits')
def test_only_the_owner_can_read_the_file(path):
    log.info('x')
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_robin_stocks_messages_go_through_the_log(path, capsys):
    """It prints the failed address, which holds the account number."""
    outputs = []
    helper, authentication = SimpleNamespace(set_output=outputs.append), SimpleNamespace()
    log_robin_stocks(helper, authentication)
    print(f'404 Client Error for url: https://api.robinhood.com/accounts/{ACCOUNT}/', file=outputs[0])
    authentication.print('Verification successful!')
    lines = path.read_text(encoding='utf-8').splitlines()
    assert len(lines) == 2 and 'robin_stocks: 404' in lines[0] and 'Verification successful!' in lines[1]
    assert ACCOUNT not in ''.join(lines) and capsys.readouterr().out == ''


def test_an_error_in_a_background_thread_is_logged(path):
    thread = threading.Thread(target=lambda: 1 / 0)
    thread.start()
    thread.join()
    assert 'ZeroDivisionError' in path.read_text(encoding='utf-8')
