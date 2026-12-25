"""
A simulated Robinhood Agentic Trading: sign-in, tokens and the MCP tools the bot uses, on a local port.
Its answers follow what public clients recorded; the real service has never been called from here.
"""

import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import requests

ACCOUNT = '900000001234'


class FakeAgentServer:
    """
    `next_place` changes how the next order is answered: 'accept', 'refuse', 'lost' (placed, then the
    connection drops), 'dropped' (never placed, connection drops), 'busy' (placed, but an error comes
    back), 'approval' (waits for the owner), or an int, an HTTP status that places nothing.
    """

    def __init__(self):
        self.accounts = [
            {'account_number': '555500009999', 'agentic_allowed': False, 'type': 'margin'},
            {'account_number': ACCOUNT, 'agentic_allowed': True, 'type': 'cash'},
        ]
        self.portfolio = {'cash': '1000.00', 'total_value': '1500.00', 'buying_power': {'buying_power': '1000.0000'}}
        self.positions = []
        self.approvals_on = False
        self.approvals = []
        self.decline_works = True
        self.orders = []
        self.page_size = 100
        self.next_place = 'accept'
        self.tokens = {}  # access token -> still good
        self.refresh_token = None
        self.sessions = set()
        self.plain_json = False
        self.fail_tools = {}  # tool -> error text, or an int HTTP status
        self.register_status = 201
        self.token_status = 200
        self.expires_in = 500_000
        self.calls = []  # (tool, arguments)
        self.token_requests = []
        self.registrations = []
        self.now = None  # created_at of new orders
        self.lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
                with outer.lock:
                    outer._answer(self, urlsplit(self.path).path, body)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def post(self, url, **kwargs):
        """requests.post, sent to this server instead of Robinhood."""
        assert urlsplit(url).scheme == 'https' and urlsplit(url).hostname.endswith('.robinhood.com')
        return requests.post(f'http://127.0.0.1:{self.server.server_port}{urlsplit(url).path}', **kwargs)

    def grant(self):
        """A new pair of tokens; the old refresh token stops working."""
        access = f'access-{uuid.uuid4()}'
        self.tokens[access] = True
        self.refresh_token = f'refresh-{uuid.uuid4()}'
        return {'access_token': access, 'refresh_token': self.refresh_token, 'expires_in': self.expires_in}

    # ---------------- answering ----------------
    def _answer(self, handler, path, body):
        if path == '/oauth/trading/register':
            self.registrations.append(json.loads(body))
            if self.register_status != 201:
                return self._send(handler, self.register_status, {'error': 'invalid_redirect_uri'})
            return self._send(handler, 201, {'client_id': f'client-{len(self.registrations)}'})
        if path == '/oauth2/token/':
            form = {key: values[0] for key, values in parse_qs(body.decode()).items()}
            self.token_requests.append(form)
            if self.token_status != 200:
                return self._send(handler, self.token_status, {'error': 'x'})
            good = form.get('code') == 'good-code' or form.get('refresh_token') == self.refresh_token
            return self._send(handler, 200, self.grant()) if good else self._send(handler, 401, {'error': 'x'})
        return self._mcp(handler, json.loads(body))

    def _mcp(self, handler, message):
        if not self.tokens.get(handler.headers.get('Authorization', '').removeprefix('Bearer ')):
            return self._send(handler, 401, {})
        if message['method'] == 'initialize':
            session = str(uuid.uuid4())
            self.sessions.add(session)
            return self._result(handler, message, {'protocolVersion': '2025-06-18'}, {'Mcp-Session-Id': session})
        if handler.headers.get('Mcp-Session-Id') not in self.sessions:
            return self._send(handler, 404, {})
        if message['method'] == 'notifications/initialized':
            return self._send(handler, 202, None)
        tool, arguments = message['params']['name'], message['params']['arguments']
        self.calls.append((tool, arguments))
        failure = self.fail_tools.get(tool)
        if isinstance(failure, int):
            return self._send(handler, failure, {})
        if failure:
            return self._tool_error(handler, message, failure)
        if tool not in ('get_accounts',) and arguments.get('account_number') != ACCOUNT:
            return self._tool_error(handler, message, 'API error 404: no such account')
        return getattr(self, tool)(handler, message, arguments)

    def _send(self, handler, status, answer, headers=None, kind='application/json'):
        data = b'' if answer is None else answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        handler.send_response(status)
        handler.send_header('Content-Type', kind)
        handler.send_header('Content-Length', str(len(data)))
        for name, value in (headers or {}).items():
            handler.send_header(name, value)
        handler.end_headers()
        handler.wfile.write(data)

    def _result(self, handler, message, result, headers=None):
        answer = {'jsonrpc': '2.0', 'id': message['id'], 'result': result}
        if self.plain_json:
            return self._send(handler, 200, answer, headers)
        event = f': ping\n\nevent: message\ndata: {json.dumps(answer)}\n\n'.encode()
        return self._send(handler, 200, event, headers, 'text/event-stream')

    def _data(self, handler, message, data):
        self._result(handler, message, {'structuredContent': {'data': data}, 'isError': False})

    def _tool_error(self, handler, message, text):
        self._result(handler, message, {'isError': True, 'content': [{'type': 'text', 'text': text}]})

    def _drop(self, handler):
        handler.close_connection = True
        handler.connection.shutdown(2)

    # ---------------- tools ----------------
    def get_accounts(self, handler, message, arguments):
        self._data(handler, message, {'accounts': self.accounts})

    def get_portfolio(self, handler, message, arguments):
        self._data(handler, message, self.portfolio)

    def get_equity_positions(self, handler, message, arguments):
        self._data(handler, message, {'positions': self.positions, 'next': None})

    def get_trade_approval_setting(self, handler, message, arguments):
        self._data(handler, message, {'setting': {'human_must_approve_trades': self.approvals_on}})

    def get_trade_approvals(self, handler, message, arguments):
        self._data(handler, message, {'approvals': self.approvals})

    def decline_trade_approval(self, handler, message, arguments):
        if not self.decline_works:
            return self._tool_error(handler, message, 'API error 500: busy')
        for approval in self.approvals:
            if approval['approval_id'] == arguments['approval_id']:
                approval['state'] = 'declined'
        self._data(handler, message, {})

    def add_order(self, arguments, **changes):
        order = {
            'id': str(uuid.uuid4()),
            'ref_id': str(uuid.uuid4()),  # Robinhood's own, not the key it was sent
            'symbol': arguments['symbol'],
            'side': arguments['side'],
            'type': arguments['type'],
            'quantity': f'{float(arguments["quantity"]):.8f}',
            'price': f'{float(arguments["limit_price"]):.8f}',
            'state': 'confirmed',
            'cumulative_quantity': '0.00000000',
            'average_price': None,
            'created_at': self.now().astimezone().isoformat(),
            **changes,
        }
        self.orders.insert(0, order)
        return order

    def place_equity_order(self, handler, message, arguments):
        answer, self.next_place = self.next_place, 'accept'
        if isinstance(answer, int):
            return self._send(handler, answer, {})
        if answer == 'refuse':
            return self._tool_error(handler, message, f'API error 400: insufficient buying power in {ACCOUNT}')
        if answer == 'dropped':
            return self._drop(handler)
        if answer == 'approval':
            approval = {'approval_id': str(uuid.uuid4()), 'state': 'pending'}
            self.approvals.append(approval)
            return self._data(handler, message, dict(approval))
        order = self.add_order(arguments)
        if answer == 'lost':
            return self._drop(handler)
        if answer == 'busy':
            return self._tool_error(handler, message, 'API error 502: bad gateway')
        return self._data(handler, message, {'order': {'id': order['id'], 'state': 'queued'}})

    def get_equity_orders(self, handler, message, arguments):
        rows = [
            order
            for order in self.orders
            if arguments.get('order_id') in (None, order['id']) and arguments.get('symbol') in (None, order['symbol'])
        ]
        start = int(arguments.get('cursor', 0))
        end = start + self.page_size
        self._data(handler, message, {'orders': rows[start:end], 'next': str(end) if end < len(rows) else None})

    def cancel_equity_order(self, handler, message, arguments):
        for order in self.orders:
            if order['id'] == arguments['order_id'] and order['state'] == 'confirmed':
                order['state'] = 'cancelled'
        self._data(handler, message, {'accepted': True})

    def fill(self, order, shares, price, state='filled'):
        change = shares - float(order['cumulative_quantity'])
        self.move(order['symbol'], change if order['side'] == 'buy' else -change)
        order.update(cumulative_quantity=f'{shares:.8f}', average_price=f'{price:.8f}', state=state)

    def move(self, symbol, shares):
        """Change what the account holds. A position that is sold stays listed with no shares."""
        row = next((p for p in self.positions if p['symbol'] == symbol), None)
        if row is None:
            row = {'symbol': symbol, 'quantity': '0'}
            self.positions.append(row)
        row['quantity'] = f'{float(row["quantity"]) + shares:.8f}'
