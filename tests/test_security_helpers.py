import json
import os
import stat

from tradingbot.secret_store import SecretStore
from tradingbot.web_security import LoginRateLimiter, same_origin


def test_rate_limiter_blocks_after_failures_and_expires():
    rl = LoginRateLimiter(max_failures=3, window_seconds=60)
    for t in range(3):
        assert rl.retry_after('ip', now=100 + t) == 0
        rl.record_failure('ip', now=100 + t)
    assert rl.retry_after('ip', now=103) > 0
    assert rl.retry_after('ip', now=200) == 0
    rl.record_failure('ip', now=201)
    rl.reset('ip')
    assert rl.retry_after('ip', now=202) == 0


def test_same_origin():
    assert same_origin('https://bot.onrender.com', None, 'bot.onrender.com')
    assert not same_origin('https://evil.example', None, 'bot.onrender.com')
    assert not same_origin(None, 'https://evil.example/page', 'bot.onrender.com')
    assert same_origin(None, None, 'bot.onrender.com')
    assert not same_origin('null', None, 'bot.onrender.com')


def test_secret_store_migrates_and_restricts_permissions(tmp_path):
    settings = tmp_path / 'bot_settings.json'
    settings.write_text(json.dumps({'stocks': ['QQQ'], 'rh_token': 'abc', 'dashboard_password_hash': 'h'}))
    store = SecretStore.next_to(str(settings))
    moved = store.migrate_from_settings(str(settings))
    assert set(moved) == {'rh_token', 'dashboard_password_hash'}
    assert json.loads(settings.read_text()) == {'stocks': ['QQQ']}
    assert store.get('rh_token') == 'abc'
    if os.name != 'nt':  # Windows has no owner-only permission bits
        assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o600
    store.delete('rh_token')
    assert store.get('rh_token') is None
