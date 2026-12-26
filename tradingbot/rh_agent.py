"""
Real orders through Robinhood Agentic Trading.

Robinhood offers this connection as an MCP server: JSON messages posted to one address.
RobinhoodAgent speaks just enough of that protocol to be the bot's OrderConnection
(tradingbot/execution.py). It trades only the separate account Robinhood opened for it.

Reads may be repeated. An order is sent once: unless Robinhood clearly refused it, the outcome
is OrderUnknown and the bot looks the order up instead.
"""

import datetime as dt
import json
import logging
import re
import time
from decimal import Decimal, InvalidOperation

import requests

from .broker import OrderRejected, OrderUnknown
from .rh_agent_login import MCP_URL, TIMEOUT, LoginUnavailable, NotConnected

log = logging.getLogger(__name__)

PROTOCOL_VERSION = '2025-06-18'
CLIENT_INFO = {'name': 'trading-bot', 'version': '1.0'}
ANSWER_SECONDS = 30  # for a whole answer, however slowly it arrives
MAX_PAGES = 50  # of orders, in one lookup
LOOKUP_MARGIN = dt.timedelta(minutes=5)  # this computer's clock may be ahead of Robinhood's

# Robinhood said yes in writing to a rule-based program for personal use (2026-12-24). Only the owner
# changes this, once the five conditions in docs/architecture/automated-trading.md are met.
ROBINHOOD_ALLOWS_THIS_PROGRAM = False
NOT_PERMITTED = (
    'Trading your real account is not available yet: it stays switched off until the safety checks agreed '
    'for real orders are done.'
)

# How Robinhood words its errors: "API error 400: insufficient buying power"
API_ERROR = re.compile(r'\s*API error (\d{3})\b')
REFUSED_CODES = ('400', '404', '422')  # certain refusals; any other error may come after the order was taken

OPEN_STATES = (
    'queued',
    'new',
    'unconfirmed',
    'confirmed',
    'pending',
    'partially_filled',
    'pending_cancelled',
    'pending_canceled',
)
FINAL_STATES = {
    'filled': 'filled',
    'cancelled': 'cancelled',
    'canceled': 'cancelled',
    'expired': 'cancelled',
    'terminal_partial': 'cancelled',
    'partially_filled_rest_cancelled': 'cancelled',
    'partially_filled_rest_canceled': 'cancelled',
    'rejected': 'rejected',
    'failed': 'failed',
    'voided': 'voided',
}

# What can become of an order that waits for the owner's approval; anything else counts as still waiting
APPROVAL_REFUSED = ('declined', 'expired')
APPROVAL_GIVEN = ('approved', 'auto_approved')

APPROVALS_ON = (
    'Robinhood asks you to approve every order from the bot. '
    "Turn trade approvals off for the bot's account in the Robinhood app."
)


class AgentError(RuntimeError):
    """A call that brought no usable answer. The message holds no account number or token."""


class ToolRefused(AgentError):
    """Robinhood answered the call with an error."""


class NoAccount(AgentError):
    """Robinhood lists no account the bot may trade."""


class SessionForgotten(AgentError):
    """Robinhood no longer knows the session, so the call was not carried out."""


class TokenRefused(AgentError):
    """Robinhood turned the access token down."""


class RobinhoodAgent:
    """
    Args:
        login: tradingbot.rh_agent_login.AgentLogin
        order_details: key -> the bot's own record of that order ({'side', 'symbol', 'shares',
            'limit', 'placed_at'}) or None
        permitted: False refuses every call, whoever is signed in
        post: requests.post or a stand-in
    """

    def __init__(
        self,
        login,
        order_details,
        permitted=ROBINHOOD_ALLOWS_THIS_PROGRAM,
        post=requests.post,
        clock=time.monotonic,
    ):
        self.login = login
        self.permitted = permitted
        self.order_details = order_details
        self.post = post
        self.clock = clock
        self.session = None  # (connection_id, session id or None)
        self.account = None  # (connection_id, account number)
        self.awaiting = {}  # key -> approval id of an order that may still be approved
        self.known_ids = set()  # orders already matched to a key, so none is matched twice

    # ---------------- OrderConnection ----------------
    def problem(self):
        """Why no order can be sent, or None. Doesn't contact Robinhood."""
        return self.login.problem() if self.permitted else NOT_PERMITTED

    def balances(self):
        """
        {'cash', 'equity'} of the bot's account. Cash never includes money Robinhood would lend, and
        is lower while Robinhood holds some of it back.
        """
        data = self._read('get_portfolio', {'account_number': self._find_account()})
        power = data.get('buying_power')
        power = power.get('buying_power') if isinstance(power, dict) else power
        cash = min(_number(data.get('cash')), _number(power))
        return {'cash': float(cash), 'equity': float(_number(data.get('total_value')))}

    def positions(self):
        """See OrderConnection. Symbols Robinhood lists without shares are left out."""
        held = {}
        for data in self._pages('get_equity_positions', {'account_number': self._account_number()}):
            for row in _rows(data, 'positions'):
                symbol, shares = row.get('symbol'), _number(row.get('quantity'))
                if not isinstance(symbol, str) or not symbol or symbol in held or shares < 0:
                    raise AgentError('Robinhood gave a list of holdings this bot cannot read')
                held[symbol] = float(shares)
        return {symbol: shares for symbol, shares in held.items() if shares}

    def traded(self, symbol):
        """See OrderConnection. An order that can't be read raises: skipping it would hide a trade."""
        found = {}
        for row in self._orders_for(symbol):
            filled = _number(row.get('cumulative_quantity'))
            if filled == 0:
                continue
            side, number, created = str(row.get('side')).upper(), row.get('id'), row.get('created_at')
            price = _number(row.get('average_price'))
            readable = isinstance(number, str) and number and isinstance(created, str)
            if not readable or side not in ('BUY', 'SELL') or filled < 0 or price <= 0:
                raise AgentError('Robinhood gave an order this bot cannot read')
            found[number] = {
                'id': number,
                'side': side,
                'filled': float(filled),
                'average_price': float(price),
                'created_at': _time(created),
            }
        return list(found.values())

    def needs_approval(self):
        """True when Robinhood holds the bot's orders until the owner approves them."""
        data = self._read('get_trade_approval_setting', {'account_number': self._account_number()})
        setting = data.get('setting')
        answer = setting.get('human_must_approve_trades') if isinstance(setting, dict) else None
        if not isinstance(answer, bool):
            raise AgentError('Robinhood did not say whether orders need your approval')
        return answer

    def overview(self):
        """What the Settings page shows about the account: last digits, cash, value, approvals."""
        balances = self.balances()
        return {'account': self._account_number()[-4:], 'needs_approval': self.needs_approval(), **balances}

    def place(self, key, side, symbol, shares, limit):
        """See OrderConnection. Everything that can be read is read first, so only the order itself is uncertain."""
        try:
            account = self._account_number()
            if self.needs_approval():
                raise OrderRejected(APPROVALS_ON)
            arguments = {
                'account_number': account,
                'symbol': symbol,
                'side': side.lower(),
                'type': 'limit',
                'quantity': _text(shares),
                'limit_price': _price(limit),
                'time_in_force': 'gfd',
                'market_hours': 'regular_hours',
                'ref_id': key,
            }
        except (AgentError, NotConnected, LoginUnavailable) as e:
            raise OrderRejected(f'Not sent, because Robinhood could not be checked first: {e}') from None
        try:
            data = self._call('place_equity_order', arguments)
        except ToolRefused as e:
            code = API_ERROR.match(str(e))
            if code and code.group(1) in REFUSED_CODES:
                raise OrderRejected(str(e)) from None
            raise OrderUnknown(f'No clear answer to the order for {symbol}: {e}') from None
        except Exception as e:
            raise OrderUnknown(f'No clear answer to the order for {symbol}: {_plain(e)}') from None
        if data.get('approval_id'):
            self._withdraw(account, data['approval_id'], symbol, key)
        order = data.get('order')
        order_id = order.get('id') if isinstance(order, dict) else None
        if not isinstance(order_id, str) or not order_id:
            raise OrderUnknown(f'Robinhood gave no order number for {symbol}')
        self.known_ids.add(order_id)
        return order_id

    def _withdraw(self, account, approval_id, symbol, key):
        """
        Robinhood wants the owner to approve this order. By then its price would be old, so take it
        back. Always raises: OrderRejected once Robinhood confirms it can't go through, else OrderUnknown.
        """
        log.warning(f'Robinhood wants you to approve the {symbol} order; withdrawing it')
        try:
            self._call('decline_trade_approval', {'account_number': account, 'approval_id': approval_id})
        except Exception as e:  # the check below decides
            log.warning(f'Could not withdraw the {symbol} order: {_plain(e)}')
        try:
            states = [state for number, state in self._approvals(account) if number == approval_id]
        except Exception:
            states = []
        if len(states) == 1 and states[0] in APPROVAL_REFUSED:
            raise OrderRejected('Robinhood wanted your approval for this order, so the bot withdrew it')
        self.awaiting[key] = approval_id
        raise OrderUnknown(f'Robinhood wants your approval for the {symbol} order. Decline it in the Robinhood app')

    def _approvals(self, account):
        """[(approval id, state)] of the orders Robinhood asked the owner about."""
        found = []
        for data in self._pages('get_trade_approvals', {'account_number': account}):
            rows = _rows(data, 'trade_approvals' if 'trade_approvals' in data else 'approvals')
            for row in rows:
                state = str(row.get('state') or row.get('status')).lower()
                found.append((row.get('approval_id'), state.rsplit('state_', 1)[-1]))
        return found

    def status(self, order_id):
        """See OrderConnection."""
        data = self._read('get_equity_orders', {'account_number': self._account_number(), 'order_id': order_id})
        row = next((o for o in _rows(data, 'orders') if o.get('id') == order_id), None)
        if row is None:
            return None
        state = str(row.get('state')).lower()
        if state not in OPEN_STATES and state not in FINAL_STATES:
            log.warning(f'Robinhood reports an order state this bot does not know: {state[:40]}')
            return None
        filled = _number(row.get('cumulative_quantity'))
        average = row.get('average_price')
        self.known_ids.add(order_id)
        return {
            'state': FINAL_STATES.get(state, state),
            'filled': float(filled),
            'average_price': None if average is None else float(_number(average)),
        }

    def find(self, key):
        """
        See OrderConnection. Robinhood lists orders under a number of its own instead of the key it
        was sent, so the order is recognized by what was asked for and when. While one still waits for
        the owner's approval it could be this order, so that raises too.
        """
        wanted = self.order_details(key)
        if wanted is None:
            raise AgentError('The bot has no record of the order it is looking for')
        # Before the orders: one approved in between then shows up there
        approvals = self._approvals(self._account_number())
        waiting = any(state not in APPROVAL_REFUSED + APPROVAL_GIVEN for _, state in approvals)
        if key in self.awaiting:
            waiting = not any(a == self.awaiting[key] and state in APPROVAL_REFUSED for a, state in approvals)
        earliest = dt.datetime.fromisoformat(wanted['placed_at']) - LOOKUP_MARGIN
        matches = [
            row['id']
            for row in self._orders_for(wanted['symbol'])
            if row.get('id') not in self.known_ids and _same_order(row, wanted, earliest)
        ]
        if len(matches) > 1:
            raise AgentError(f'Several orders for {wanted["symbol"]} look like the one that got no answer')
        if not matches and waiting:
            raise AgentError('An order waits for your approval. Decline it in the Robinhood app')
        self.known_ids.update(matches)
        return matches[0] if matches else None

    def cancel(self, order_id):
        """See OrderConnection. A failed request is logged: the bot looks at the order again and repeats it."""
        try:
            self._read('cancel_equity_order', {'account_number': self._account_number(), 'order_id': order_id})
        except (AgentError, NotConnected, LoginUnavailable) as e:
            log.warning(f'Could not cancel an order, trying again soon: {e}')

    # ---------------- the account ----------------
    def _account_number(self):
        """The bot's account, looked up once per sign-in."""
        account = self.account  # the web page may replace it meanwhile
        if account and account[0] == self.login.connection_id:
            return account[1]
        return self._find_account()

    def _find_account(self):
        connection_id = self.login.connection_id
        accounts = _rows(self._read('get_accounts', {}), 'accounts')
        numbers = [a.get('account_number') for a in accounts if a.get('agentic_allowed') is True]
        if len(numbers) != 1 or not isinstance(numbers[0], str) or not numbers[0]:
            self.account = None
            if not numbers:
                raise NoAccount('Robinhood has not opened a separate account for the bot yet')
            raise AgentError('Robinhood lists more than one account the bot could trade, so it uses none')
        self.account = (connection_id, numbers[0])
        return numbers[0]

    def _orders_for(self, symbol):
        """Every order for `symbol`."""
        for data in self._pages('get_equity_orders', {'account_number': self._account_number(), 'symbol': symbol}):
            yield from _rows(data, 'orders')

    def _pages(self, tool, arguments):
        """Every page of a list. Raises rather than stop early."""
        for _ in range(MAX_PAGES):
            data = self._read(tool, arguments)
            yield data
            cursor = data.get('next')
            if not cursor:
                return
            arguments = {**arguments, 'cursor': cursor}
        raise AgentError('Robinhood lists more than the bot can look through')

    # ---------------- the protocol ----------------
    def _read(self, tool, arguments):
        """Call a tool that is safe to repeat: once more after renewing a token or a session."""
        try:
            return self._call(tool, arguments)
        except (TokenRefused, SessionForgotten):
            return self._call(tool, arguments)

    def _call(self, tool, arguments):
        """The tool's data. Sends the call at most once."""
        if not self.permitted:
            raise AgentError(NOT_PERMITTED)
        token = self.login.access_token()
        session_id = self._session_id(token)
        result = self._rpc(token, session_id, 'tools/call', {'name': tool, 'arguments': arguments})
        text = _content_text(result)
        if result.get('isError'):
            raise ToolRefused(self._without_account(text) or f'{tool} failed')
        structured = result.get('structuredContent')
        if not isinstance(structured, dict):
            try:
                structured = json.loads(text)
            except ValueError:
                structured = None
        data = structured.get('data') if isinstance(structured, dict) else None
        if not isinstance(data, dict):
            raise AgentError(f'Robinhood gave no usable answer to {tool}')
        return data

    def _session_id(self, token):
        connection_id, session = self.login.connection_id, self.session
        if session is None or session[0] != connection_id:
            headers = {}
            hello = {'protocolVersion': PROTOCOL_VERSION, 'capabilities': {}, 'clientInfo': CLIENT_INFO}
            self._rpc(token, None, 'initialize', hello, headers)
            session_id = headers.get('Mcp-Session-Id')
            self._rpc(token, session_id, 'notifications/initialized')
            session = self.session = (connection_id, session_id)
        return session[1]

    def _rpc(self, token, session_id, method, params=None, answer_headers=None):
        """Post one message and return its result. A notification (no params) has none."""
        message = {'jsonrpc': '2.0', 'method': method}
        if params is not None:
            message.update(id=1, params=params)
        headers = {
            'Authorization': f'Bearer {token}',
            'Accept': 'application/json, text/event-stream',
            'MCP-Protocol-Version': PROTOCOL_VERSION,
        }
        if session_id:
            headers['Mcp-Session-Id'] = session_id
        deadline = self.clock() + ANSWER_SECONDS
        try:
            # Following a redirect could send an order twice, or the token to another address
            response = self.post(
                MCP_URL, json=message, headers=headers, timeout=TIMEOUT, allow_redirects=False, stream=True
            )
            with response:
                self._check_http(response.status_code, token)
                if answer_headers is not None:
                    answer_headers.update({'Mcp-Session-Id': response.headers.get('Mcp-Session-Id')})
                if params is None:
                    return {}
                answer = self._read_answer(response, deadline)
        except requests.RequestException as e:
            raise AgentError(f'Robinhood could not be reached ({type(e).__name__})') from None
        if 'error' in answer:
            raise AgentError('Robinhood could not process the request')
        result = answer.get('result')
        if not isinstance(result, dict):
            raise AgentError('Robinhood gave an answer this bot cannot read')
        return result

    def _check_http(self, status, token):
        if 200 <= status < 300:
            return
        if status == 401:
            self.login.access_token(refused=token)  # so the next call has a working one
            raise TokenRefused('Robinhood turned the login down')
        if status in (400, 404):
            self.session = None
            raise SessionForgotten(f'Robinhood answered with error {status}')
        raise AgentError(f'Robinhood answered with error {status}')

    def _read_answer(self, response, deadline):
        """The JSON-RPC answer, sent either as plain JSON or as an event stream."""
        body, event = b'', []
        stream = 'text/event-stream' in response.headers.get('Content-Type', '')
        for line in _lines(response, lambda: self.clock() > deadline):
            if not stream:
                body += line + b'\n'
            elif line.startswith(b'data:'):
                event.append(line[5:].strip())
            elif not line and event:
                answer = _answer_in(b'\n'.join(event))
                if answer:
                    return answer
                event = []
        answer = _answer_in(b'\n'.join(event) if stream else body)
        if not answer:
            raise AgentError('Robinhood gave an answer this bot cannot read')
        return answer

    def _without_account(self, text):
        text = ' '.join(text.split())
        account = self.account
        if account:
            text = text.replace(account[1], '…' + account[1][-4:])
        return text[:200]


# ---------------- reading answers ----------------
def _lines(response, late):
    """The answer's lines as they arrive. Raises AgentError once late() is true."""
    rest = b''
    for chunk in response.iter_content(chunk_size=None):
        if late():
            raise AgentError('Robinhood took too long to answer')
        *lines, rest = (rest + chunk).split(b'\n')
        for line in lines:
            yield line.rstrip(b'\r')
    if rest:
        yield rest


def _answer_in(data):
    try:
        message = json.loads(data)
    except ValueError:
        return None
    if isinstance(message, dict) and message.get('id') == 1 and ('result' in message or 'error' in message):
        return message
    return None


def _content_text(result):
    content = result.get('content')
    first = content[0] if isinstance(content, list) and content else None
    text = first.get('text') if isinstance(first, dict) else None
    return text if isinstance(text, str) else ''


def _rows(data, name):
    rows = data.get(name)
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise AgentError(f'Robinhood gave no usable list of {name}')
    return rows


def _number(value):
    """Decimal of a number Robinhood sent. Raises AgentError when it isn't one."""
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        number = None
    if number is None or not number.is_finite():
        raise AgentError('Robinhood left out an amount the bot needs')
    return number


def _text(shares):
    return format(Decimal(str(shares)).normalize(), 'f')


def _price(limit):
    """Dollars and cents; four decimals are allowed only below $1."""
    return f'{limit:.2f}' if limit >= 1 else f'{limit:.4f}'


def _same_order(row, wanted, earliest):
    """
    Whether a listed order is the one the bot asked for, sent no earlier than `earliest`. A row that
    can't be judged raises AgentError: taking it for another order would lose track of a real one.
    """
    if not all(isinstance(row.get(field), str) for field in ('id', 'symbol', 'side', 'type', 'created_at')):
        raise AgentError('Robinhood left out part of an order')
    if _time(row['created_at']) < earliest:
        return False
    if (row['symbol'], row['side'].upper(), row['type']) != (wanted['symbol'], wanted['side'], 'limit'):
        return False
    asked = (Decimal(_text(wanted['shares'])), Decimal(_price(wanted['limit'])))
    return (_number(row.get('quantity')), _number(row.get('price'))) == asked


def _time(text):
    try:
        # Python 3.10 can't read every length of second fractions, and they don't matter here
        return dt.datetime.fromisoformat(re.sub(r'\.\d+', '', text).replace('Z', '+00:00'))
    except ValueError:
        raise AgentError('Robinhood gave a time this bot cannot read') from None


def _plain(error):
    """The message of our own errors; only the type of any other, which could quote the request."""
    known = (AgentError, NotConnected, LoginUnavailable)
    return str(error) if isinstance(error, known) else type(error).__name__
