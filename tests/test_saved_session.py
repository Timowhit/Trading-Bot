"""A saved Robinhood session (file or ROBINHOOD_TOKEN) must actually log robin_stocks in."""

import base64
import ntpath
import os
import pickle
import posixpath

import pytest
import robin_stocks.robinhood.helper as rh_helper
from test_app_security import load_app  # noqa: F401  (fixture)


def write_session(path, token='good-token'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        pickle.dump({'token_type': 'Bearer', 'access_token': token, 'refresh_token': 'r', 'device_token': 'd'}, f)


def fake_profile_api(m, monkeypatch, valid_token='good-token'):
    """load_account_profile succeeds only when robin_stocks is logged in with the valid token."""

    def load_account_profile():
        if not rh_helper.LOGGED_IN:
            raise Exception('load_account_profile can only be called when logged in')
        auth = rh_helper.SESSION.headers.get('Authorization')
        return {'url': 'https://api.robinhood.com/accounts/1/'} if auth == f'Bearer {valid_token}' else None

    monkeypatch.setattr(m.rh.profiles, 'load_account_profile', load_account_profile)


def test_app_tests_never_use_the_owners_session_file(load_app, tmp_path):
    """QA-020: on Windows the home folder is USERPROFILE, so these tests wrote over the real Robinhood login."""
    load_app()
    assert ntpath.expanduser('~') == str(tmp_path)
    assert posixpath.expanduser('~') == str(tmp_path)


def test_existing_session_file_logs_in(load_app, monkeypatch):
    m, c, _ = load_app()
    fake_profile_api(m, monkeypatch)
    write_session(m.RH_TOKEN_PATH)
    m.RH_SESSION.logged_in = False
    assert m.RH_SESSION.try_restore()
    assert rh_helper.SESSION.headers['Authorization'] == 'Bearer good-token'


def test_token_from_env_logs_in_when_no_file(load_app, monkeypatch):
    m, c, _ = load_app()
    fake_profile_api(m, monkeypatch)
    tmp = m.RH_TOKEN_PATH + '.src'
    write_session(tmp)
    with open(tmp, 'rb') as f:
        monkeypatch.setenv('ROBINHOOD_TOKEN', base64.b64encode(f.read()).decode())
    m.RH_SESSION.logged_in = False
    assert not os.path.exists(m.RH_TOKEN_PATH)
    assert m.RH_SESSION.try_restore()


def test_expired_session_is_rejected_and_state_cleared(load_app, monkeypatch):
    m, c, _ = load_app()
    fake_profile_api(m, monkeypatch, valid_token='something-else')
    write_session(m.RH_TOKEN_PATH, token='expired')
    m.RH_SESSION.logged_in = False
    assert not m.RH_SESSION.try_restore()
    assert rh_helper.SESSION.headers.get('Authorization') is None


def test_newer_session_file_not_overwritten_by_env_token(load_app, monkeypatch):
    m, c, _ = load_app()
    fake_profile_api(m, monkeypatch, valid_token='new-token')
    write_session(m.RH_TOKEN_PATH, token='new-token')  # e.g. from Connect Robinhood
    old = m.RH_TOKEN_PATH + '.old'
    write_session(old, token='old-token')
    with open(old, 'rb') as f:
        monkeypatch.setenv('ROBINHOOD_TOKEN', base64.b64encode(f.read()).decode())
    m.RH_SESSION.logged_in = False
    assert m.RH_SESSION.try_restore()
    with open(m.RH_TOKEN_PATH, 'rb') as f:
        assert pickle.load(f)['access_token'] == 'new-token'


def test_real_login_guard_passes_after_restore(load_app, monkeypatch):
    """The real load_account_profile (with its @login_required guard) works after restoring."""
    import robin_stocks.robinhood.profiles as profiles

    m, c, _ = load_app()
    seen = {}

    def fake_request_get(url, dataType='regular', payload=None, jsonify_data=True):
        seen['auth'] = rh_helper.SESSION.headers.get('Authorization')
        return {'url': 'https://api.robinhood.com/accounts/1/'}

    monkeypatch.setattr(profiles, 'request_get', fake_request_get)
    write_session(m.RH_TOKEN_PATH)
    rh_helper.set_login_state(False)
    m.RH_SESSION.logged_in = False
    assert m.RH_SESSION.try_restore()
    assert seen['auth'] == 'Bearer good-token'


@pytest.mark.skipif(os.name == 'nt', reason='Windows has no owner-only permission bits')
def test_restored_session_file_is_owner_only(load_app, monkeypatch):
    m, c, _ = load_app()
    tmp = m.RH_TOKEN_PATH + '.src'
    write_session(tmp)
    with open(tmp, 'rb') as f:
        monkeypatch.setenv('ROBINHOOD_TOKEN', base64.b64encode(f.read()).decode())
    write_session(m.RH_TOKEN_PATH, token='stale')
    os.chmod(m.RH_TOKEN_PATH, 0o644)
    assert m.RH_SESSION.restore_token()
    assert os.stat(m.RH_TOKEN_PATH).st_mode & 0o777 == 0o600


def encoded_session(m, token):
    path = m.RH_TOKEN_PATH + '.src'
    write_session(path, token=token)
    with open(path, 'rb') as f:
        return base64.b64encode(f.read()).decode()


@pytest.mark.parametrize('saved, env', [('good-token', 'expired'), ('expired', 'good-token')])
def test_redeploy_tries_every_saved_session(load_app, monkeypatch, saved, env):
    """QA-016: an expired ROBINHOOD_TOKEN must not hide the session saved by Connect Robinhood, or the reverse."""
    m, c, _ = load_app()
    fake_profile_api(m, monkeypatch)
    m.SECRETS.set('rh_token', encoded_session(m, saved))
    monkeypatch.setenv('ROBINHOOD_TOKEN', encoded_session(m, env))
    assert not os.path.exists(m.RH_TOKEN_PATH)  # a redeploy starts with an empty home folder
    m.RH_SESSION.restore_token()  # what the app does as it starts
    m.RH_SESSION.logged_in = False
    assert m.RH_SESSION.try_restore()
    assert rh_helper.SESSION.headers['Authorization'] == 'Bearer good-token'
