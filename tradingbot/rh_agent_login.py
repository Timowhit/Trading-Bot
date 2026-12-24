"""
Signing in to Robinhood Agentic Trading, the only way this bot may place real orders.

The owner signs in once in a browser. Robinhood then gives the bot an access token, valid for
some days, and a refresh token that works once: each refresh answers with the next one. Both
live in the secret store and are never logged or sent to the browser.

    begin(redirect_uri) -> address the owner opens at Robinhood
    finish(address)     -> the address Robinhood sent the browser back to
    access_token()      -> a token for the next call, refreshed when needed
"""

import base64
import hashlib
import hmac
import secrets as random_secrets
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit

import requests

MCP_URL = 'https://agent.robinhood.com/mcp/trading'
ISSUER = MCP_URL
REGISTER_URL = 'https://agent.robinhood.com/oauth/trading/register'
AUTHORIZE_URL = 'https://robinhood.com/oauth'
TOKEN_URL = 'https://api.robinhood.com/oauth2/token/'
SCOPE = 'internal'  # the only scope Robinhood offers
CLIENT_NAME = 'Trading bot'  # shown on Robinhood's sign-in page; nothing that identifies the owner

SECRET_KEY = 'rh_agent'
TIMEOUT = (5, 20)  # seconds to connect, seconds without any data
SIGN_IN_SECONDS = 15 * 60  # how long the owner has to finish at Robinhood
REFRESH_EARLY_SECONDS = 60 * 60
FALLBACK_LIFETIME_SECONDS = 24 * 60 * 60  # when Robinhood doesn't say how long a token lasts

SIGN_IN_AGAIN = 'Robinhood ended the connection for real orders. Connect it again in Settings.'
NOT_CONNECTED = 'Robinhood is not connected for real orders. Connect it in Settings first.'


class NotConnected(RuntimeError):
    """The owner has to sign in (again). The message is fit to show."""


class LoginUnavailable(RuntimeError):
    """Robinhood couldn't be reached or gave no usable answer; trying later may work."""


class SignInFailed(RuntimeError):
    """This sign-in can't be completed. The message is fit to show."""


class AgentLogin:
    """
    Args:
        secrets: tradingbot.secret_store.SecretStore
        post: requests.post or a stand-in
        now: returns the time in epoch seconds
    """

    def __init__(self, secrets, post=requests.post, now=time.time, log=print):
        self.secrets = secrets
        self.post = post
        self.now = now
        self.log = log
        self.lock = threading.Lock()  # guards the fields below
        # Refresh tokens work once, so two refreshes at the same time would end the login. This lock is
        # held during that one request and is used for nothing else.
        self.refresh_lock = threading.Lock()
        self.pending = None
        self.tokens = secrets.get(SECRET_KEY)
        self.unsaved = False

    # ---------------- state ----------------
    @property
    def connected(self):
        with self.lock:
            return bool(self.tokens and self.tokens.get('refresh_token'))

    @property
    def connection_id(self):
        """Changes with every sign-in, so nothing learned about one login is used for the next."""
        with self.lock:
            return (self.tokens or {}).get('client_id')

    def problem(self):
        """Why no call can be made, or None. Doesn't contact Robinhood."""
        with self.lock:
            if self.tokens and self.tokens.get('refresh_token'):
                return None
            return SIGN_IN_AGAIN if self.tokens else NOT_CONNECTED

    def disconnect(self):
        with self.refresh_lock, self.lock:
            self.pending = self.tokens = None
            self.unsaved = False
            self.secrets.delete(SECRET_KEY)

    # ---------------- signing in ----------------
    def begin(self, redirect_uri):
        """
        Register with Robinhood and return the address where the owner signs in.
        Raises SignInFailed or LoginUnavailable.
        """
        status, answer = self._post(
            REGISTER_URL,
            json={
                'client_name': CLIENT_NAME,
                'redirect_uris': [redirect_uri],
                'grant_types': ['authorization_code', 'refresh_token'],
                'response_types': ['code'],
                'token_endpoint_auth_method': 'none',
                'application_type': 'native',
                'scope': SCOPE,
            },
        )
        client_id = answer.get('client_id')
        if status not in (200, 201) or not isinstance(client_id, str) or not client_id:
            raise SignInFailed('Robinhood did not accept the connection request. Try again later.')
        verifier = random_secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        state = random_secrets.token_urlsafe(32)
        with self.lock:
            self.pending = {
                'client_id': client_id,
                'redirect_uri': redirect_uri,
                'verifier': verifier,
                'state': state,
                'expires_at': self.now() + SIGN_IN_SECONDS,
            }
        query = {
            'response_type': 'code',
            'client_id': client_id,
            'redirect_uri': redirect_uri,
            'scope': SCOPE,
            'state': state,
            'code_challenge': challenge,
            'code_challenge_method': 'S256',
            'resource': MCP_URL,
        }
        return f'{AUTHORIZE_URL}?{urlencode(query)}'

    def finish(self, address):
        """
        Complete the sign-in with the address Robinhood sent the browser to.
        Raises SignInFailed or LoginUnavailable; an existing connection is kept in that case.
        """
        try:
            query = parse_qs(urlsplit(address).query)
        except ValueError:
            query = {}
        given = {key: values[0] for key, values in query.items()}
        with self.lock:
            pending = self.pending
            if not pending or self.now() > pending['expires_at']:
                raise SignInFailed('This sign-in has expired. Start it again.')
            if not hmac.compare_digest(given.get('state', '').encode(), pending['state'].encode()):
                raise SignInFailed(
                    'That address does not belong to this sign-in. Copy the whole address and try again.'
                )
            self.pending = None  # the code works once
        if given.get('iss', ISSUER) != ISSUER:
            raise SignInFailed('The answer did not come from Robinhood. Start again.')
        if given.get('error') or not given.get('code'):
            raise SignInFailed('Robinhood did not approve the connection.')
        status, answer = self._post(
            TOKEN_URL,
            data={
                'grant_type': 'authorization_code',
                'code': given['code'],
                'redirect_uri': pending['redirect_uri'],
                'client_id': pending['client_id'],
                'code_verifier': pending['verifier'],
                'resource': MCP_URL,
            },
        )
        tokens = self._tokens_from(status, answer, pending['client_id'])
        if tokens is None:
            raise SignInFailed('Robinhood did not complete the connection. Start again.')
        with self.refresh_lock, self.lock:
            self._keep(tokens)

    # ---------------- tokens ----------------
    def access_token(self, refused=None):
        """
        A token to call Robinhood with. `refused` is a token Robinhood just turned down, which is
        replaced however long it had left. Raises NotConnected or LoginUnavailable.
        """
        with self.refresh_lock:
            with self.lock:
                tokens = self.tokens
                if self.unsaved:
                    self._keep(tokens)
            problem = self.problem()
            if problem:
                raise NotConnected(problem)
            fresh = tokens['expires_at'] - self.now() > REFRESH_EARLY_SECONDS
            if fresh and tokens['access_token'] != refused:
                return tokens['access_token']
            return self._refresh(tokens, refused)

    def _refresh(self, tokens, refused):
        try:
            status, answer = self._post(
                TOKEN_URL,
                data={
                    'grant_type': 'refresh_token',
                    'refresh_token': tokens['refresh_token'],
                    'client_id': tokens['client_id'],
                    'resource': MCP_URL,
                },
            )
            renewed = self._tokens_from(status, answer, tokens['client_id'], tokens['refresh_token'])
            if renewed is None and status not in (400, 401):
                raise LoginUnavailable('Robinhood did not renew the connection')
        except LoginUnavailable:
            if tokens['expires_at'] > self.now() and tokens['access_token'] != refused:
                return tokens['access_token']  # still good; renew at the next call
            raise
        with self.lock:
            if renewed is None:
                self._keep({'client_id': tokens['client_id']})  # remembered as ended, not as never connected
            else:
                self._keep(renewed)
        if renewed is None:
            raise NotConnected(SIGN_IN_AGAIN)
        return renewed['access_token']

    def _tokens_from(self, status, answer, client_id, refresh_token=None):
        access = answer.get('access_token')
        refresh = answer.get('refresh_token') or refresh_token
        if status != 200 or not isinstance(access, str) or not access or not isinstance(refresh, str):
            return None
        try:
            lifetime = float(answer.get('expires_in'))
        except (TypeError, ValueError):
            lifetime = 0
        if not 0 < lifetime < float('inf'):
            lifetime = FALLBACK_LIFETIME_SECONDS
        return {
            'client_id': client_id,
            'access_token': access,
            'refresh_token': refresh,
            'expires_at': self.now() + lifetime,
        }

    def _keep(self, tokens):
        """Use these tokens from now on (self.lock held). A failed save is repeated at the next call."""
        self.tokens = tokens
        try:
            self.secrets.set(SECRET_KEY, tokens)
            self.unsaved = False
        except OSError as e:
            self.unsaved = True
            self.log(f'⚠️ Could not save the Robinhood connection, trying again soon: {type(e).__name__}')

    def _post(self, url, **body):
        """(status, answer as a dict). Error texts leave out details, which could hold a token."""
        try:
            # Following a redirect would hand the token to another address
            response = self.post(url, timeout=TIMEOUT, allow_redirects=False, **body)
        except requests.RequestException as e:
            raise LoginUnavailable(f'Robinhood could not be reached ({type(e).__name__})') from None
        try:
            answer = response.json()
        except ValueError:
            answer = {}
        return response.status_code, answer if isinstance(answer, dict) else {}
