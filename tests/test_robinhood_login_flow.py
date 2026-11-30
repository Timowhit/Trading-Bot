"""
Runs the REAL robin_stocks 3.4 login code with Robinhood's network responses faked,
to check the verification workflow (the one that crashed 3.0.6 with KeyError 'detail')
works with codes entered on the Connect page.
"""
import time

import pytest

from test_app_security import load_app  # noqa: F401  (fixture)
from test_rh_auth import wait_for

auth = pytest.importorskip('robin_stocks.robinhood.authentication')


class FakeRobinhood:
    """Mimics the device-verification flow: login → workflow → SMS challenge → approved → token."""

    def __init__(self, challenge_type='sms'):
        self.challenge_type = challenge_type
        self.login_calls = 0
        self.code_received = None

    def post(self, url, payload=None, *args, **kwargs):
        if 'oauth2/token' in url:
            self.login_calls += 1
            if self.login_calls == 1:
                return {'verification_workflow': {'id': 'wf-1', 'workflow_status': 'workflow_status_internal_pending'}}
            return {'access_token': 'tok', 'token_type': 'Bearer', 'refresh_token': 'ref', 'expires_in': 86400}
        if 'user_machine' in url:
            return {'id': 'machine-1'}
        if '/challenge/' in url:
            self.code_received = payload['response']
            return {'status': 'validated'}
        if 'user_view' in url:
            return {'type_context': {'result': 'workflow_status_approved'}}
        raise AssertionError(url)

    def get(self, url, *args, **kwargs):
        if 'user_view' in url:
            return {'context': {'sheriff_challenge': {'type': self.challenge_type, 'status': 'issued', 'id': 'ch-1'}}}
        if 'get_prompts_status' in url:
            return {'challenge_status': 'validated'}
        raise AssertionError(url)


@pytest.fixture
def fake_robinhood(monkeypatch):
    def install(challenge_type='sms'):
        fake = FakeRobinhood(challenge_type)
        monkeypatch.setattr(auth, 'request_post', fake.post)
        monkeypatch.setattr(auth, 'request_get', fake.get)
        monkeypatch.setattr(auth.time, 'sleep', lambda s: None)
        return fake
    return install


def test_sms_code_entered_on_page_completes_real_login(load_app, fake_robinhood, monkeypatch):
    fake = fake_robinhood('sms')
    m, c, _ = load_app()
    monkeypatch.setenv('ROBINHOOD_USERNAME', 'me@example.com')
    monkeypatch.setenv('ROBINHOOD_PASSWORD', 'pw')
    monkeypatch.setattr(m.RH_SESSION, 'is_logged_in', lambda: m.RH_SESSION.logged_in)
    monkeypatch.setattr(m.RH_SESSION, 'sleep', lambda s: None)
    m.RH_SESSION.logged_in = False

    r = c.post('/api/auth-robinhood').get_json()
    assert r['pending']
    assert wait_for(lambda: c.get('/api/auth-status').get_json()['login']['status'] == 'needs_code')
    assert c.get('/api/auth-status').get_json()['login']['code_channel'] == 'sms'

    assert c.post('/api/auth-robinhood-sms-verify', json={'code': '12x'}).status_code == 400
    assert c.post('/api/auth-robinhood-sms-verify', json={'code': '654321'}).get_json()['success']
    assert wait_for(lambda: c.get('/api/auth-status').get_json()['logged_in'])
    assert fake.code_received == '654321'
    assert c.get('/api/auth-status').get_json()['login']['status'] == 'success'


def test_phone_prompt_approval_completes_real_login(load_app, fake_robinhood, monkeypatch):
    fake_robinhood('prompt')
    m, c, _ = load_app()
    monkeypatch.setenv('ROBINHOOD_USERNAME', 'me@example.com')
    monkeypatch.setenv('ROBINHOOD_PASSWORD', 'pw')
    monkeypatch.setattr(m.RH_SESSION, 'is_logged_in', lambda: m.RH_SESSION.logged_in)
    monkeypatch.setattr(m.RH_SESSION, 'sleep', lambda s: None)
    m.RH_SESSION.logged_in = False

    c.post('/api/auth-robinhood')
    assert wait_for(lambda: c.get('/api/auth-status').get_json()['logged_in'])


def test_code_submitted_when_none_expected(load_app):
    m, c, _ = load_app()
    r = c.post('/api/auth-robinhood-sms-verify', json={'code': '123456'})
    assert r.status_code == 409
