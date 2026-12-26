"""
End-to-end checks of the Flask app's security and safety behavior.

Each test loads a fresh copy of Trading_Bot_Dashboard.py with its own
temporary settings folder, so cloud/local mode and passwords don't leak
between tests.
"""

import importlib.util
import json
import os

import pytest

APP_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'Trading_Bot_Dashboard.py')
_counter = 0


@pytest.fixture
def load_app(tmp_path, monkeypatch):
    def _load(cloud=False, password=None, settings=None):
        global _counter
        _counter += 1
        for var in (
            'PORT',
            'DASHBOARD_PASSWORD',
            'FLASK_SECRET_KEY',
            'ROBINHOOD_TOKEN',
            'ROBINHOOD_USERNAME',
            'ROBINHOOD_PASSWORD',
            'SECRETS_FILE',
        ):
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv('HOME', str(tmp_path))
        monkeypatch.setenv('USERPROFILE', str(tmp_path))  # what Windows uses instead of HOME
        monkeypatch.chdir(tmp_path)  # no stray .env is picked up
        settings_file = tmp_path / 'data' / 'bot_settings.json'
        settings_file.parent.mkdir(exist_ok=True)
        if settings is not None:
            settings_file.write_text(json.dumps(settings))
        monkeypatch.setenv('SETTINGS_FILE', str(settings_file))
        if cloud:
            monkeypatch.setenv('PORT', '10000')
        if password:
            monkeypatch.setenv('DASHBOARD_PASSWORD', password)
        # Don't read the developer's real .env: only explicit-path loads (the test's own file) run
        import dotenv

        real_load = dotenv.load_dotenv
        monkeypatch.setattr(dotenv, 'load_dotenv', lambda path=None, **kw: real_load(path, **kw) if path else False)
        spec = importlib.util.spec_from_file_location(f'dashboard_{_counter}', APP_PATH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.app.config['TESTING'] = True
        monkeypatch.setattr(module.BROKER, 'symbol_problem', lambda symbol: None)  # asks Robinhood
        module.SERVICES.env_file_path = str(tmp_path / '.env')
        return module, module.app.test_client(), settings_file

    return _load


def login(client, password):
    return client.post('/api/login', json={'password': password})


def test_local_without_password_is_open_and_reports_market(load_app):
    m, c, _ = load_app()
    r = c.get('/api/status')
    assert r.status_code == 200
    data = r.get_json()
    assert data['mode'] == 'PAPER'
    assert 'open' in data['market'] and 'reason' in data['market']


def test_cloud_without_password_is_locked(load_app):
    m, c, _ = load_app(cloud=True)
    assert c.get('/api/status').status_code == 503
    assert c.get('/').status_code == 503
    assert c.get('/setup').status_code == 503
    assert c.post('/api/setup/credentials', json={'username': 'a', 'password': 'b'}).status_code == 503
    assert c.get('/setup-password').status_code == 503
    assert c.post('/api/setup-password', json={'password': 'attacker1'}).status_code == 503
    assert c.post('/api/skip-password').status_code == 403
    assert c.get('/healthz').status_code == 200


def test_cloud_with_password_requires_login(load_app):
    m, c, _ = load_app(cloud=True, password='correct-horse')
    assert c.get('/api/status').status_code == 401
    assert login(c, 'correct-horse').get_json()['success']
    assert c.get('/api/status').status_code == 200


def test_login_rate_limited_after_five_failures(load_app):
    m, c, _ = load_app(cloud=True, password='correct-horse')
    for _ in range(5):
        assert login(c, 'wrong').status_code == 200
    r = login(c, 'correct-horse')
    assert r.status_code == 429


def test_cross_site_post_blocked(load_app):
    m, c, _ = load_app(password='correct-horse')
    r = c.post('/api/login', json={'password': 'correct-horse'}, headers={'Origin': 'https://evil.example'})
    assert r.status_code == 403
    r = c.post('/api/login', json={'password': 'correct-horse'}, headers={'Origin': 'http://localhost'})
    assert r.status_code == 200


def test_shutdown_requires_login_and_is_disabled_in_cloud(load_app):
    m, c, _ = load_app(password='correct-horse')
    assert c.post('/api/shutdown').status_code == 401
    m, c, _ = load_app(cloud=True, password='correct-horse')
    login(c, 'correct-horse')
    assert c.post('/api/shutdown').status_code == 403


def test_secrets_migrated_out_of_settings_and_never_sent(load_app):
    m, c, settings_file = load_app(
        settings={'stocks': ['QQQ'], 'rh_token': 'dG9rZW4=', 'dashboard_password_hash': 'x' * 64}
    )
    on_disk = json.loads(settings_file.read_text())
    assert 'rh_token' not in on_disk and 'dashboard_password_hash' not in on_disk
    assert m.SECRETS.get('rh_token') == 'dG9rZW4='
    # Legacy hash is unusable, so set a fresh password via the secret store and log in
    m.set_dashboard_password('newpass1')
    login(c, 'newpass1')
    data = c.get('/api/settings').get_json()
    assert 'rh_token' not in data and 'dashboard_password_hash' not in data
    assert data['stocks'] == ['QQQ']


def test_settings_post_merges_and_rejects_secrets(load_app):
    m, c, settings_file = load_app(settings={'stocks': ['QQQ'], 'strategy_source': 'saved'})
    r = c.post(
        '/api/settings', json={'stocks': ['SPY'], 'rh_token': 'evil', 'trading_halted': None, 'stop_loss_pct': 0.07}
    )
    assert r.get_json()['success']
    saved = json.loads(settings_file.read_text())
    assert saved['stocks'] == ['SPY']
    assert saved['strategy_source'] == 'saved'  # untouched keys survive a save
    assert saved['stop_loss_pct'] == 0.07
    assert 'rh_token' not in saved
    assert m.SECRETS.get('rh_token') is None


def test_settings_validation(load_app):
    m, c, _ = load_app()
    r = c.post('/api/settings', json={'stop_loss_pct': 3})
    assert r.status_code == 400 and 'stop_loss_pct' in r.get_json()['message']
    r = c.post('/api/settings', json={'max_cash_per_stock': 'lots'})
    assert r.status_code == 400


def test_kill_switch_blocks_start_until_resumed(load_app):
    m, c, settings_file = load_app()
    assert c.post('/api/bot/halt').get_json()['success']
    status = c.get('/api/status').get_json()
    assert status['halted']['reason'].startswith('Kill switch')
    r = c.post('/api/bot/start').get_json()
    assert not r['success'] and 'halted' in r['message']
    assert c.post('/api/bot/resume').get_json()['success']
    assert c.get('/api/status').get_json()['halted'] is None


def test_secret_key_is_stable_across_restarts(load_app, tmp_path):
    m1, _, _ = load_app()
    m2, _, _ = load_app()
    assert m1.app.secret_key == m2.app.secret_key


def test_credentials_first_run_allowed_then_requires_login(load_app, tmp_path):
    m, c, _ = load_app(password='correct-horse')
    r = c.post('/api/setup/credentials', json={'username': 'me@example.com', 'password': "p'a$s${HOME}"})
    assert r.get_json()['success']
    env_file = tmp_path / '.env'
    if os.name != 'nt':  # Windows has no owner-only permission bits
        assert oct(os.stat(env_file).st_mode & 0o777) == '0o600'
    from dotenv import dotenv_values

    assert dotenv_values(env_file, interpolate=False)['ROBINHOOD_PASSWORD'] == "p'a$s${HOME}"
    # Now that credentials exist, a stranger can't overwrite them
    other = m.app.test_client()
    assert other.post('/api/setup/credentials', json={'username': 'x', 'password': 'y'}).status_code == 401


def test_credentials_reject_newline_injection(load_app):
    m, c, _ = load_app()
    r = c.post('/api/setup/credentials', json={'username': 'me', 'password': 'pw\nDASHBOARD_PASSWORD=attacker'})
    assert r.status_code == 400


def test_cloud_credentials_come_from_env(load_app, monkeypatch):
    monkeypatch.setenv('ROBINHOOD_USERNAME', 'me')
    monkeypatch.setenv('ROBINHOOD_PASSWORD', 'pw')
    m, c, _ = load_app(cloud=True, password='correct-horse')
    # load_app clears these, so set them again for the running app
    monkeypatch.setenv('ROBINHOOD_USERNAME', 'me')
    monkeypatch.setenv('ROBINHOOD_PASSWORD', 'pw')
    assert m.check_credentials_exist()
    login(c, 'correct-horse')
    r = c.get('/')
    assert r.status_code == 200 and b'id="killBtn"' in r.data  # Home, not /setup
    assert c.post('/api/setup/credentials', json={'username': 'x', 'password': 'y'}).status_code == 403
