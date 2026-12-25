import os
import socket
import sys

import pytest

# Make the repo root importable (tradingbot/ and Trading_Bot_Dashboard.py)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

LOCAL_HOSTS = ('127.0.0.1', '::1', 'localhost')
LISTEN_ANY = '0.0.0.0'  # the web server looks this up when it starts; it is an address on this machine


class OutsideNetworkBlocked(AssertionError):
    """A test tried to reach a real service. Use a fake instead."""


@pytest.fixture(autouse=True)
def no_outside_effects(monkeypatch):
    """No test may reach Robinhood, a notification service or any other host, or use real channels."""
    real_connect = socket.socket.connect

    def connect(sock, address):
        if isinstance(address, tuple) and address[0] not in LOCAL_HOSTS:
            raise OutsideNetworkBlocked(f'Test tried to connect to {address[0]}')
        return real_connect(sock, address)

    def getaddrinfo(host, *args, **kwargs):
        if host not in (*LOCAL_HOSTS, LISTEN_ANY):
            raise OutsideNetworkBlocked(f'Test tried to look up {host}')
        return real_getaddrinfo(host, *args, **kwargs)

    real_getaddrinfo = socket.getaddrinfo
    monkeypatch.setattr(socket.socket, 'connect', connect)
    monkeypatch.setattr(socket, 'getaddrinfo', getaddrinfo)
    # A proxy on this machine would pass the check above and still reach the outside
    for name in [n for n in os.environ if n.startswith('NOTIFY_') or n.lower() in ('http_proxy', 'https_proxy')]:
        monkeypatch.delenv(name)
