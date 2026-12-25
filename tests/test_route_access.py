"""Every route needs a login unless it is on the reviewed public list below."""

import os

import pytest
from test_app_security import load_app  # noqa: F401  (fixture)

# Reachable without a login. Add a route only when it shows no account data and changes nothing.
PUBLIC = {
    '/static/<path:filename>',
    '/login',
    '/api/login',
    '/api/logout',  # only clears the caller's own session
    '/healthz',
    '/manifest.json',
    '/sw.js',
    '/icon-192.png',
    '/icon-512.png',
    '/api/presets',  # built-in presets, the same for everyone
    '/api/check-credentials',  # yes/no only; the first-run page needs it before a login exists
}
# Guarded by their own first-run and cloud rules; tests/test_app_security.py covers those
FIRST_RUN = {'/setup', '/api/setup/credentials', '/setup-password', '/api/setup-password', '/api/skip-password'}
CHANGES_STATE = {'POST', 'PUT', 'PATCH', 'DELETE'}


@pytest.fixture
def signed_out(load_app, monkeypatch):
    monkeypatch.setattr(os, '_exit', lambda code: pytest.fail('an unauthenticated request shut the server down'))
    m, client, _ = load_app(cloud=True, password='correct-horse')
    # load_app clears these; without them pages redirect to first-run setup instead of the login
    monkeypatch.setenv('ROBINHOOD_USERNAME', 'me')
    monkeypatch.setenv('ROBINHOOD_PASSWORD', 'pw')
    return m, client


def rules(m):
    return [(r.rule, method) for r in m.app.url_map.iter_rules() for method in sorted(r.methods - {'HEAD', 'OPTIONS'})]


def test_signed_out_visitors_are_refused_everywhere_else(signed_out):
    m, client = signed_out
    checked = 0
    for rule, method in rules(m):
        if rule in PUBLIC:
            continue
        r = client.open(rule, method=method, json={} if method in CHANGES_STATE else None)
        to_login = r.status_code == 302 and r.headers['Location'].endswith('/login')
        assert to_login or r.status_code in (401, 403), (method, rule, r.status_code)
        checked += 1
    assert checked > 20


def test_the_lists_have_no_stale_entries(signed_out):
    m, _ = signed_out
    assert {rule for rule, _ in rules(m)} >= PUBLIC | FIRST_RUN


def test_bot_controls_cannot_be_triggered_by_a_link(signed_out):
    m, _ = signed_out
    for rule, method in rules(m):
        if rule.startswith(('/api/bot/', '/api/shutdown', '/api/paper/', '/api/apply-strategy')):
            assert method in CHANGES_STATE, rule
