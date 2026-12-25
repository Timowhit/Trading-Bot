"""
Production web server (waitress): one process, several threads, on Windows and Linux.

It must stay one process. The trading loop runs in a thread next to the web pages, so a server
that starts several worker processes would run several bots on the same account.
"""

import socket

from waitress import create_server

# Pages that call Robinhood can take seconds; the others (kill switch included) must still answer
SERVER_THREADS = 8

# Settings and login forms are a few KB. waitress stores a request before any login check runs.
MAX_REQUEST_BYTES = 1024 * 1024


def open_server(app, host, port, is_cloud):
    """
    Open the port and return the server; call run() on it to answer requests.

    Raises OSError when the port can't be opened, for example because a copy is already running.
    Start the bot only after this returns, so a second copy exits before it can trade.
    """
    return create_server(
        app,
        sockets=[_bind(host, port)],
        threads=SERVER_THREADS,
        max_request_body_size=MAX_REQUEST_BYTES,
        # In the cloud, create_app() reads the visitor's address from the proxy's headers (ProxyFix).
        # waitress drops those headers by default, and then all visitors share one login limit.
        clear_untrusted_proxy_headers=not is_cloud,
    )


def _bind(host, port):
    """A socket bound to host:port that no other process can share."""
    sock = socket.socket(socket.AF_INET6 if ':' in host else socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            # Windows: SO_REUSEADDR (waitress's own choice) would let a second copy open the same port
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            # Linux: allows a restart right after a stop, but never two running copies
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
    except OSError:
        sock.close()
        raise
    return sock
