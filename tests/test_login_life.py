"""How long the Robinhood login lasts, the reminder before it ends, and renewing it while it still works."""

import base64
import datetime as dt
import json
import os
import pickle
import time

import pytest
import robin_stocks.robinhood.helper as rh_helper
from test_app_security import load_app  # noqa: F401  (fixture)
from test_notify import Recorder
from test_saved_session import fake_profile_api

from tradingbot.market_clock import ET
from tradingbot.notify import Notifier
from tradingbot.rh_session import LoginReminder, token_end

LOGIN = dt.datetime(2026, 12, 25, 12, 22, tzinfo=ET)


def jwt(**claims):
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip('=')
    return f'header.{payload}.signature'


def session_bytes(token):
    return pickle.dumps({'token_type': 'Bearer', 'access_token': token, 'refresh_token': 'r', 'device_token': 'd'})


def use_session(m, token, saved_at='2026-12-25T12:22:00-05:00'):
    """The login Connect Robinhood saved: the session file and its copy in the secret store."""
    content = session_bytes(token)
    os.makedirs(os.path.dirname(m.RH_TOKEN_PATH), exist_ok=True)
    with open(m.RH_TOKEN_PATH, 'wb') as f:
        f.write(content)
    m.SECRETS.set('rh_token', base64.b64encode(content).decode())
    m.SECRETS.set('rh_token_saved_at', saved_at)
    m.RH_SESSION.logged_in = True


def wait_for_status(m, wanted):
    deadline = time.monotonic() + 5
    while m.RH_LOGIN.status()['status'] != wanted:
        assert time.monotonic() < deadline, m.RH_LOGIN.status()
        time.sleep(0.01)


@pytest.mark.parametrize(
    'token', [None, 'opaque', 'a.b.c', 'a.!!!.c', jwt(), jwt(exp='soon'), jwt(exp=1e30), 'a.W10.c']
)
def test_a_token_that_does_not_say_when_it_ends(token):
    assert token_end(token) is None


def test_end_is_read_from_the_token(load_app):
    m, _, _ = load_app()
    use_session(m, jwt(exp=int((LOGIN + dt.timedelta(days=8)).timestamp())))
    life = m.RH_SESSION.login_life(now=LOGIN + dt.timedelta(hours=1))
    assert life == {'since': 'Fri Dec 25', 'ends': 'Sat Jan 2', 'exact': True, 'days_left': 7, 'ends_soon': False}


def test_end_is_estimated_when_the_token_does_not_say(load_app):
    m, _, _ = load_app()
    use_session(m, 'opaque')
    life = m.RH_SESSION.login_life(now=LOGIN)
    assert life['ends'] == 'Sun Jan 24' and not life['exact'] and life['days_left'] == 30


def test_a_date_saved_by_an_older_version_is_understood(load_app):
    m, _, _ = load_app()
    use_session(m, 'opaque', saved_at='2026-12-25T17:22:43.207872')
    assert m.RH_SESSION.login_life(now=LOGIN)['since'] == 'Fri Dec 25'


def test_age_is_unknown_for_a_token_pasted_on_the_host(load_app):
    """ROBINHOOD_TOKEN has no date, and the date of another login must not be shown for it."""
    m, _, _ = load_app()
    use_session(m, 'opaque')
    with open(m.RH_TOKEN_PATH, 'wb') as f:
        f.write(session_bytes('pasted'))
    assert m.RH_SESSION.login_life(now=LOGIN) is None


def test_no_session_file(load_app):
    m, _, _ = load_app()
    assert m.RH_SESSION.login_life() is None


@pytest.fixture
def reminder(load_app):
    m, _, _ = load_app()
    use_session(m, 'opaque')
    recorder, now = Recorder(), {'value': LOGIN}

    def restarted():
        notifier = Notifier([recorder], background=False)
        return LoginReminder(m.RH_SESSION, m.STORE, m.RUNNER.record_event, notifier, now=lambda: now['value'])

    def check_after(**passed):
        now['value'] = LOGIN + dt.timedelta(**passed)
        restarted().check()
        return len(recorder.sent)

    check_after.module, check_after.sent = m, recorder.sent
    return check_after


def test_reminder_once_a_day_in_the_last_days(reminder):
    assert reminder(days=26) == 0
    assert reminder(days=27, minutes=5) == 1
    assert reminder(days=27, minutes=10) == 1  # also after a restart
    assert reminder(days=28, minutes=5) == 2
    title, text, priority = reminder.sent[0]
    assert title == '⚠️ Robinhood login ends soon' and 'around Sun Jan 24' in text and priority == 'high'
    assert 'ends around Sun Jan 24' in reminder.module.STORE.events(limit=5)[0]['detail']


def test_no_reminder_without_a_login(reminder):
    reminder.module.RH_SESSION.logged_in = False
    assert reminder(days=29) == 0


def test_status_shows_the_end_but_never_the_token(load_app):
    m, c, _ = load_app()
    token = jwt(exp=int(time.time()) + 86400)
    use_session(m, token)
    answer = c.get('/api/status')
    assert answer.get_json()['robinhood_login']['ends_soon'] is True
    assert token not in answer.get_data(as_text=True)
    m.RH_SESSION.logged_in = False
    assert c.get('/api/status').get_json()['robinhood_login'] is None


@pytest.fixture
def renewing(load_app, monkeypatch):
    """A working login, and a fake of robin_stocks' login() that keeps a working session file as the real one does."""
    m, c, _ = load_app()
    monkeypatch.setenv('ROBINHOOD_USERNAME', 'me@example.com')
    monkeypatch.setenv('ROBINHOOD_PASSWORD', 'pw')
    monkeypatch.setattr(m.RH_SESSION, 'sleep', lambda s: None)
    use_session(m, 'old')
    rh_helper.set_login_state(True)
    rh_helper.update_session('Authorization', 'Bearer old')
    answer = {'approved': True}

    def login(username, password, **_):
        if os.path.exists(m.RH_TOKEN_PATH):
            return {'access_token': 'old'}
        assert rh_helper.SESSION.headers.get('Authorization') is None
        if not answer['approved']:
            return None
        with open(m.RH_TOKEN_PATH, 'wb') as f:
            f.write(session_bytes('new'))
        return {'access_token': 'new'}

    monkeypatch.setattr(m.RH_LOGIN, '_login_fn', login)
    return m, c, answer


def test_a_working_login_can_be_renewed(renewing):
    m, c, _ = renewing
    assert c.post('/api/auth-robinhood', json={'renew': True}).get_json()['pending']
    wait_for_status(m, 'success')
    assert base64.b64decode(m.SECRETS.get('rh_token')) == session_bytes('new')
    assert m.RH_SESSION.login_life()['days_left'] >= 29


def test_a_failed_renewal_goes_back_to_the_old_login(renewing, monkeypatch):
    m, c, answer = renewing
    answer['approved'] = False
    fake_profile_api(m, monkeypatch, valid_token='old')
    c.post('/api/auth-robinhood', json={'renew': True})
    wait_for_status(m, 'failed')
    assert m.RH_SESSION.logged_in and rh_helper.SESSION.headers['Authorization'] == 'Bearer old'
    with open(m.RH_TOKEN_PATH, 'rb') as f:
        assert f.read() == session_bytes('old')


@pytest.mark.parametrize('body', [{}, {'renew': 'yes'}, [], None])
def test_a_working_login_is_kept_unless_asked(renewing, body):
    m, c, _ = renewing
    assert c.post('/api/auth-robinhood', json=body).get_json() == {
        'success': True,
        'message': 'Already logged in to Robinhood',
    }
    assert os.path.exists(m.RH_TOKEN_PATH)
