"""RobinhoodLogin: background login with phone approval and on-page SMS/email codes."""
import threading
import time
import types

from tradingbot.rh_auth import RobinhoodLogin


def wait_for(predicate, timeout=3):
    end = time.time() + timeout
    while time.time() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def make(login_fn, **kw):
    module = types.SimpleNamespace()
    saved = []
    rl = RobinhoodLogin(login_fn, module, on_success=lambda: saved.append(True), **kw)
    return rl, module, saved


def test_phone_approval_success():
    approved = threading.Event()

    def login(username, password, **kw):
        assert kw['store_session'] and kw['mfa_code'] is None
        approved.wait(2)            # robin_stocks polls while the user taps "Yes"
        return {'access_token': 'abc', 'token_type': 'Bearer'}

    rl, _, saved = make(login)
    assert rl.start('me@example.com', 'pw')
    assert rl.status()['status'] == 'pending'
    assert not rl.start('me@example.com', 'pw'), 'no second login while one is pending'
    approved.set()
    assert wait_for(lambda: rl.status()['status'] == 'success')
    assert saved == [True]


def test_sms_code_flows_through_the_page():
    seen = {}

    def login(username, password, **kw):
        seen['code'] = module.input("Enter the sms verification code sent to your device: ")
        return {'access_token': 'abc'}

    rl, module, saved = make(login)
    rl.start('me', 'pw')
    assert wait_for(lambda: rl.status()['status'] == 'needs_code')
    st = rl.status()
    assert st['code_channel'] == 'sms' and 'text message' in st['message']
    assert rl.submit_code(' 123456 ')
    assert wait_for(lambda: rl.status()['status'] == 'success')
    assert seen['code'] == '123456' and saved == [True]


def test_failed_login_reports_a_clear_message():
    rl, _, saved = make(lambda u, p, **kw: None)
    rl.start('me', 'pw')
    assert wait_for(lambda: rl.status()['status'] == 'failed')
    assert 'email and password' in rl.status()['message'] and saved == []


def test_exception_inside_library_is_contained():
    def login(u, p, **kw):
        raise KeyError('detail')     # what robin_stocks 3.0.6 did on the new verification flow
    rl, _, _ = make(login)
    rl.start('me', 'pw')
    assert wait_for(lambda: rl.status()['status'] == 'failed')


def test_code_timeout_fails_and_allows_retry():
    def login(u, p, **kw):
        try:
            module.input("Enter the email verification code: ")
        except TimeoutError:
            return None
        return {'access_token': 'x'}

    rl, module, _ = make(login, code_timeout_seconds=0.1)
    rl.start('me', 'pw')
    assert wait_for(lambda: rl.status()['status'] == 'failed')
    assert 'No code was entered' in rl.status()['message']
    assert rl.start('me', 'pw'), 'can retry after a failure'


def test_overall_timeout_unblocks_a_stuck_attempt():
    now = [0.0]
    stuck = threading.Event()
    rl, _, _ = make(lambda u, p, **kw: stuck.wait(5), timeout_seconds=180, clock=lambda: now[0])
    rl.start('me', 'pw')
    now[0] = 200
    st = rl.status()
    assert st['status'] == 'failed' and 'Timed out' in st['message']
    assert rl.start('me', 'pw')
    stuck.set()


def test_submit_code_when_none_expected():
    rl, _, _ = make(lambda u, p, **kw: None)
    assert not rl.submit_code('123456')


def test_input_outside_a_login_is_refused():
    rl, module, _ = make(lambda u, p, **kw: None)
    try:
        module.input('Robinhood username: ')
    except RuntimeError:
        pass
    else:
        raise AssertionError('expected RuntimeError')
