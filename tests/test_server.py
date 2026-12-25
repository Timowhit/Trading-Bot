"""The production web server: one process, one copy of the bot, and the right client addresses."""

import http.client
import os
import site
import socket
import subprocess
import sys
import threading
import time

import pytest
from flask import Flask, jsonify, request
from werkzeug.middleware.proxy_fix import ProxyFix

from tradingbot.logs import LOG_FILE_NAME
from tradingbot.web.server import MAX_REQUEST_BYTES, open_server

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
START_TIMEOUT_SECONDS = 30
# The owner's settings, and PYTHONUNBUFFERED, which Render does not set and which would hide QA-017
HIDDEN_VARIABLES = ('ROBINHOOD_', 'NOTIFY_', 'DB_', 'SECRETS_', 'LOG_', 'PYTHONUNBUFFERED')


def make_app(is_cloud):
    app = Flask(__name__)
    if is_cloud:  # what create_app() does
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

    @app.route('/who', methods=['GET', 'POST'])
    def who():
        return jsonify(client=request.remote_addr, scheme=request.scheme)

    return app


@pytest.fixture
def serve():
    servers = []

    def _serve(app, is_cloud=False):
        server = open_server(app, '127.0.0.1', 0, is_cloud=is_cloud)
        servers.append(server)
        threading.Thread(target=server.run, daemon=True).start()
        return server.socket.getsockname()[1]

    yield _serve
    for server in servers:
        server.close()


def fetch(port, path='/who', method='GET', headers=None):
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        conn.request(method, path, headers=headers or {})
        response = conn.getresponse()
        return response, response.read()
    finally:
        conn.close()


FORWARDED = {'X-Forwarded-For': '203.0.113.9', 'X-Forwarded-Proto': 'https'}


def test_cloud_sees_the_visitor_not_the_proxy(serve):
    """Otherwise every visitor shares one address, and a stranger's bad passwords lock the owner out."""
    port = serve(make_app(is_cloud=True), is_cloud=True)
    _, body = fetch(port, headers=FORWARDED)
    assert b'203.0.113.9' in body
    assert b'https' in body


def test_local_ignores_forwarded_headers(serve):
    port = serve(make_app(is_cloud=False))
    _, body = fetch(port, headers=FORWARDED)
    assert b'127.0.0.1' in body
    assert b'https' not in body


def test_oversized_request_is_refused(serve):
    port = serve(make_app(is_cloud=False))
    response, _ = fetch(port, method='POST', headers={'Content-Length': str(MAX_REQUEST_BYTES + 1)})
    assert response.status == 413


def test_slow_request_does_not_block_others(serve):
    """The kill switch must answer while another page waits for Robinhood."""
    app = make_app(is_cloud=False)
    release = threading.Event()
    entered = threading.Event()

    @app.route('/slow')
    def slow():
        entered.set()
        release.wait(10)
        return 'done'

    port = serve(app)
    waiting = threading.Thread(target=fetch, args=(port, '/slow'), daemon=True)
    waiting.start()
    try:
        assert entered.wait(5)
        response, _ = fetch(port)
        assert response.status == 200
        assert waiting.is_alive()
    finally:
        release.set()
        waiting.join(5)


def test_second_server_on_the_same_port_fails(serve):
    port = serve(make_app(is_cloud=False))
    with pytest.raises(OSError):
        open_server(make_app(is_cloud=False), '127.0.0.1', port, is_cloud=False)


# The real program, started the way Render and run_dashboard.bat start it


def start_program(tmp_path, port):
    env = {k: v for k, v in os.environ.items() if not k.startswith(HIDDEN_VARIABLES)}
    env.update(
        PORT=str(port),
        HOST='127.0.0.1',
        HOME=str(tmp_path),
        USERPROFILE=str(tmp_path),
        PYTHONUSERBASE=site.getuserbase(),  # keep per-user packages importable with the new HOME
        SETTINGS_FILE=str(tmp_path / 'bot_settings.json'),
        ROBINHOOD_USERNAME='',  # empty wins over a developer's .env, so the bot can never log in here
        ROBINHOOD_PASSWORD='',
        ROBINHOOD_TOKEN='',
        AUTO_START_BOT='true',
        PYTHONIOENCODING='utf-8',
    )
    return subprocess.Popen(
        [sys.executable, os.path.join(ROOT, 'Trading_Bot_Dashboard.py')],
        cwd=tmp_path,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )


def test_program_serves_with_the_production_server(tmp_path):
    with socket.create_server(('127.0.0.1', 0)) as probe:
        port = probe.getsockname()[1]
    process = start_program(tmp_path, port)
    try:
        deadline = time.monotonic() + START_TIMEOUT_SECONDS
        while True:
            try:
                response, _ = fetch(port, '/healthz')
                break
            except OSError:
                assert process.poll() is None, process.stdout.read().decode('utf-8')
                assert time.monotonic() < deadline, 'server did not start'
                time.sleep(0.1)
        assert response.status == 200
        assert response.getheader('Server') == 'waitress'
    finally:
        process.kill()
        output = process.communicate()[0].decode('utf-8')
    # Killed, so only what was written as it happened is here: a hosted bot's log must not wait in a buffer (QA-017)
    assert 'Automatic start:' in output
    assert 'Automatic start:' in (tmp_path / LOG_FILE_NAME).read_text(encoding='utf-8')


def test_second_copy_exits_before_its_bot_starts(tmp_path):
    """Two copies would trade the same account twice."""
    with socket.create_server(('127.0.0.1', 0)) as taken:
        process = start_program(tmp_path, taken.getsockname()[1])
        try:
            output = process.communicate(timeout=START_TIMEOUT_SECONDS)[0].decode('utf-8')
        finally:
            process.kill()
    assert process.returncode == 1
    assert 'Automatic start:' not in output
    assert 'already in use' in output
    assert 'Traceback' not in output
    assert not (tmp_path / LOG_FILE_NAME).exists()  # it belongs to the copy that is running
