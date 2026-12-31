"""Real orders through a simulated Robinhood Agentic Trading. Nothing here reaches Robinhood."""

import base64
import datetime as dt
import hashlib
import json
import threading
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
import requests
from fake_agent_server import ACCOUNT, FakeAgentServer
from fake_rh import FakeRobinhood
from test_app_security import load_app, login  # noqa: F401  (fixture)

from tradingbot import rh_agent
from tradingbot.broker import OrderRejected, OrderUnknown, RobinhoodBroker
from tradingbot.execution import LIVE_BOOK_KEY, LiveExecutor, OrderNotPlaced
from tradingbot.market_clock import ET
from tradingbot.paper import PaperPortfolio
from tradingbot.rh_agent import AgentError, RobinhoodAgent
from tradingbot.rh_agent_login import (
    REFRESH_EARLY_SECONDS,
    SECRET_KEY,
    AgentLogin,
    LoginUnavailable,
    NotConnected,
    SignInFailed,
)
from tradingbot.secret_store import SecretStore
from tradingbot.storage import Store

CALLBACK = 'http://127.0.0.1:5000/robinhood-agent/callback'
KEY = '7b0c9a52-6f1e-4c0f-9d59-2f1f5a0c1111'


class Clock:
    def __init__(self):
        self.time = dt.datetime(2026, 12, 23, 11, 0, tzinfo=ET)

    def now(self):
        return self.time

    def epoch(self):
        return self.time.timestamp()

    def ahead(self, **amount):
        self.time += dt.timedelta(**amount)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def server(clock):
    server = FakeAgentServer()
    server.now = clock.now
    yield server
    server.close()


@pytest.fixture
def secrets(tmp_path):
    return SecretStore(str(tmp_path / '.bot_secrets.json'))


@pytest.fixture
def signin(server, secrets, clock):
    return AgentLogin(secrets, post=server.post, now=clock.epoch)


def returned(url, **changes):
    """The address Robinhood sends the browser back to after a sign-in at `url`."""
    asked = {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}
    answer = {'code': 'good-code', 'state': asked['state'], 'iss': 'https://agent.robinhood.com/mcp/trading', **changes}
    return f'{asked["redirect_uri"]}?{urlencode({k: v for k, v in answer.items() if v is not None})}'


def connect(signin):
    signin.finish(returned(signin.begin(CALLBACK)))


class Setup:
    """The connection behind the bot's real LiveExecutor."""

    def __init__(self, server, signin, clock, tmp_path):
        self.server, self.clock, self.problems = server, clock, []
        self.store = Store(str(tmp_path / 'bot.sqlite3'))
        self.quotes = FakeRobinhood(prices={'AAA': 100.0})
        self.signin = signin
        self.restart()
        self.book.start(1000, clock.now())

    def restart(self):
        self.book = PaperPortfolio(self.store, key=LIVE_BOOK_KEY)
        self.agent = RobinhoodAgent(self.signin, self.details, permitted=True, post=self.server.post)
        self.executor = LiveExecutor(
            RobinhoodBroker(self.quotes),
            self.agent,
            lambda: True,
            self.book,
            threading.Lock(),
            on_problem=self.problems.append,
        )
        self.executor._check_certain = self._check_certain(self.executor._check_certain)
        self.executor.begin(1000)

    def _check_certain(self, real):
        def check(symbol, now):
            self.quotes.quote_age_seconds = 0
            real(symbol, dt.datetime.now(ET))  # quotes are stamped with the real time

        return check

    def details(self, key):
        return next((order for order in self.book.orders if order['key'] == key), None)

    def buy(self, shares=2, limit=100.1):
        return self.executor.buy('AAA', shares, limit, 'test', self.clock.now())

    def settle(self, **later):
        self.clock.ahead(**later)
        return self.executor.settle(self.clock.now())

    def sent(self, tool='place_equity_order'):
        return [arguments for name, arguments in self.server.calls if name == tool]


@pytest.fixture
def bot(server, signin, clock, tmp_path):
    connect(signin)
    return Setup(server, signin, clock, tmp_path)


# ---------------- signing in ----------------
def test_sign_in_proves_who_asked_and_keeps_the_tokens(server, signin, secrets):
    url = signin.begin(CALLBACK)
    asked = {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}
    assert url.startswith('https://robinhood.com/oauth?')
    assert server.registrations[0]['redirect_uris'] == [CALLBACK]
    assert signin.problem() and not signin.connected
    signin.finish(returned(url))
    verifier = server.token_requests[0]['code_verifier']
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    assert (asked['code_challenge_method'], asked['code_challenge']) == ('S256', challenge)
    assert signin.connected and signin.problem() is None
    assert AgentLogin(secrets, post=server.post).connected  # after a restart


@pytest.mark.parametrize(
    'change', [{'state': 'other'}, {'state': None}, {'iss': 'https://evil.example'}, {'code': None}]
)
def test_a_wrong_answer_does_not_connect(signin, change):
    with pytest.raises(SignInFailed):
        signin.finish(returned(signin.begin(CALLBACK), **change))
    assert not signin.connected


@pytest.mark.parametrize('address', ['', 'nonsense', 'http://[', CALLBACK, 'http://x/?state=é&code=1'])
def test_a_pasted_address_that_makes_no_sense_is_refused(signin, address):
    signin.begin(CALLBACK)
    with pytest.raises(SignInFailed):
        signin.finish(address)


def test_an_answer_works_once_and_only_for_a_while(signin, clock):
    url = signin.begin(CALLBACK)
    clock.ahead(minutes=16)
    with pytest.raises(SignInFailed):
        signin.finish(returned(url))
    url = signin.begin(CALLBACK)
    signin.finish(returned(url))
    with pytest.raises(SignInFailed):
        signin.finish(returned(url))
    assert signin.connected


def test_a_failed_second_sign_in_keeps_the_connection(server, signin):
    connect(signin)
    with pytest.raises(SignInFailed):
        signin.finish(returned(signin.begin(CALLBACK), code='bad'))
    assert signin.access_token()


# ---------------- tokens ----------------
def test_the_token_is_renewed_early_and_the_new_one_is_saved(server, signin, secrets, clock):
    connect(signin)
    first = signin.access_token()
    assert signin.access_token() == first
    clock.ahead(seconds=server.expires_in - REFRESH_EARLY_SECONDS + 1)
    second = signin.access_token()
    assert second != first and secrets.get(SECRET_KEY)['refresh_token'] == server.refresh_token


def test_threads_renew_a_token_only_once(server, signin, clock):
    connect(signin)
    clock.ahead(days=30)
    seen = []
    threads = [threading.Thread(target=lambda: seen.append(signin.access_token())) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(seen) == 8 and len(set(seen)) == 1
    assert len([r for r in server.token_requests if r['grant_type'] == 'refresh_token']) == 1


def test_an_outage_while_renewing_keeps_the_connection(server, signin, clock):
    connect(signin)
    clock.ahead(seconds=server.expires_in - 60)
    server.token_status = 503
    assert signin.access_token()  # good for another minute
    clock.ahead(seconds=120)
    with pytest.raises(LoginUnavailable):
        signin.access_token()
    server.token_status = 200
    assert signin.access_token()


def test_a_refused_renewal_asks_the_owner_to_sign_in_again(server, signin, secrets, clock):
    connect(signin)
    clock.ahead(days=30)
    server.refresh_token = 'used elsewhere'
    with pytest.raises(NotConnected):
        signin.access_token()
    asked = len(server.token_requests)
    with pytest.raises(NotConnected):
        signin.access_token()
    assert len(server.token_requests) == asked  # a used token is not tried twice
    assert 'again' in AgentLogin(secrets, post=server.post).problem()


def test_a_token_that_could_not_be_saved_is_saved_later(server, signin, secrets, clock, monkeypatch):
    connect(signin)
    clock.ahead(days=30)
    with monkeypatch.context() as patch:
        patch.setattr(secrets, 'set', lambda *_: (_ for _ in ()).throw(OSError('disk full')))
        token = signin.access_token()
    assert signin.access_token() == token
    assert secrets.get(SECRET_KEY)['access_token'] == token


# ---------------- the account ----------------
@pytest.mark.parametrize('plain', [True, False])
def test_balances_come_from_the_separate_account(bot, server, plain):
    server.plain_json = plain
    assert bot.agent.balances() == {'cash': 1000.0, 'equity': 1500.0}
    assert bot.sent('get_portfolio') == [{'account_number': ACCOUNT}]


def test_borrowed_money_is_not_cash(bot, server):
    server.portfolio['buying_power'] = {'buying_power': '4000'}
    assert bot.agent.balances()['cash'] == 1000
    server.portfolio['buying_power'] = {'buying_power': '200'}
    assert bot.agent.balances()['cash'] == 200


@pytest.mark.parametrize('field, value', [('cash', None), ('cash', 'NaN'), ('total_value', ''), ('buying_power', {})])
def test_a_missing_amount_is_never_guessed(bot, server, field, value):
    server.portfolio[field] = value
    with pytest.raises(AgentError):
        bot.agent.balances()


@pytest.mark.parametrize('allowed', [0, 2])
def test_without_exactly_one_account_nothing_is_ordered(bot, server, allowed):
    for i, account in enumerate(server.accounts):
        account['agentic_allowed'] = i < allowed
    with pytest.raises(AgentError):
        bot.agent.balances()
    with pytest.raises(OrderNotPlaced):
        bot.buy()
    assert bot.sent() == []


# ---------------- orders ----------------
def test_an_order_is_sent_as_asked_and_followed_until_filled(bot, server):
    bot.buy()
    key = bot.book.orders[0]['key']
    assert bot.sent() == [
        {
            'account_number': ACCOUNT,
            'symbol': 'AAA',
            'side': 'buy',
            'type': 'limit',
            'quantity': '2',
            'limit_price': '100.10',
            'time_in_force': 'gfd',
            'market_hours': 'regular_hours',
            'ref_id': key,
        }
    ]
    assert bot.settle(seconds=5) == []
    server.fill(server.orders[0], 1, 100.0, state='partially_filled')
    assert [f.shares for f in bot.settle(seconds=5)] == [1]
    server.fill(server.orders[0], 2, 99.5)
    fills = bot.settle(seconds=5)
    assert [(f.shares, f.price) for f in fills] == [(1, 99.0)]
    assert bot.book.orders == [] and bot.book.shares('AAA') == 2 and bot.book.cash == 1000 - 199


def test_a_refused_order_is_reported_without_the_account_number(bot, caplog):
    bot.server.next_place = 'refuse'
    with pytest.raises(OrderNotPlaced) as error:
        bot.buy()
    assert 'insufficient buying power' in str(error.value)
    assert ACCOUNT not in str(error.value) + ''.join(bot.problems) + caplog.text
    assert bot.book.orders == []


@pytest.mark.parametrize('answer', ['lost', 'busy'])
def test_an_order_without_a_clear_answer_is_found_not_resent(bot, server, answer):
    server.next_place = answer
    bot.buy()
    assert bot.book.orders[0]['id'] is None
    with pytest.raises(OrderNotPlaced):
        bot.buy()  # nothing new until it is known
    bot.restart()
    server.fill(server.orders[0], 2, 100.0)
    assert [f.shares for f in bot.settle(seconds=5)] == [2]
    assert len(bot.sent()) == 1 and bot.book.shares('AAA') == 2


@pytest.mark.parametrize('answer', ['dropped', 403, 404, 429, 500, 302])
def test_an_order_that_never_arrived_is_forgotten_after_a_while(bot, server, answer):
    server.next_place = answer
    bot.buy()
    bot.settle(seconds=30)
    assert len(bot.book.orders) == 1
    bot.settle(seconds=180)
    assert bot.book.orders == [] and bot.book.cash == 1000 and len(bot.sent()) == 1


def test_a_login_that_ends_while_ordering_never_sends_twice(bot, server):
    server.next_place = 401
    bot.buy()
    assert len(bot.sent()) == 1 and bot.book.orders[0]['id'] is None


def test_a_dead_login_is_noticed_before_the_order(bot, server):
    bot.agent.balances()
    server.tokens.clear()
    server.refresh_token = 'ended'
    with pytest.raises(OrderNotPlaced):
        bot.buy()
    assert bot.sent() == [] and 'again' in bot.agent.problem()


def test_an_expired_token_or_session_is_replaced_for_reads(bot, server):
    bot.agent.balances()
    server.tokens.clear()
    assert bot.agent.balances()['cash'] == 1000
    server.sessions.clear()
    assert bot.agent.balances()['cash'] == 1000


@pytest.mark.parametrize(
    'change',
    [
        {'side': 'sell'},
        {'symbol': 'BBB'},
        {'quantity': '3'},
        {'price': '100.11'},
        {'type': 'market', 'price': None},
        {'created_at': '2026-12-23T15:00:00.12345Z'},
    ],
)
def test_someone_elses_order_is_not_taken_for_a_lost_one(bot, server, change):
    server.next_place = 'dropped'
    bot.buy()
    like = {'symbol': 'AAA', 'side': 'buy', 'type': 'limit', 'quantity': '2', 'limit_price': '100.1'}
    server.add_order(like, **change)
    assert bot.agent.find(bot.book.orders[0]['key']) is None


def test_two_orders_that_fit_stop_new_positions(bot, server):
    server.next_place = 'lost'
    bot.buy()
    server.add_order(bot.sent()[0])
    bot.settle(seconds=600)
    assert bot.book.orders[0]['id'] is None and bot.executor.unchecked == {'AAA'}


def test_an_earlier_order_of_the_bot_is_not_found_again(bot, server):
    bot.buy()
    server.fill(server.orders[0], 2, 100.0)
    bot.settle(seconds=1)
    server.next_place = 'dropped'
    bot.buy()
    bot.settle(seconds=200)
    assert bot.book.shares('AAA') == 2 and bot.book.orders == []


def test_a_lost_order_is_found_on_a_later_page_and_a_cut_list_is_an_error(bot, server, monkeypatch):
    server.next_place = 'lost'
    bot.buy()
    for _ in range(5):
        server.add_order(bot.sent()[0], side='sell')
    server.page_size = 2
    key = bot.book.orders[0]['key']
    monkeypatch.setattr(rh_agent, 'MAX_PAGES', 2)
    with pytest.raises(AgentError):
        bot.agent.find(key)
    monkeypatch.setattr(rh_agent, 'MAX_PAGES', 3)
    assert bot.agent.find(key) == server.orders[-1]['id']


@pytest.mark.parametrize('field', ['created_at', 'type', 'quantity', 'price'])
def test_an_unreadable_order_list_never_means_the_order_is_gone(bot, server, field):
    server.next_place = 'lost'
    bot.buy()
    server.orders[0][field] = None
    bot.settle(seconds=600)
    assert len(bot.book.orders) == 1


def test_an_unknown_order_state_keeps_the_order_and_stops_new_positions(bot, server):
    bot.buy()
    server.orders[0]['state'] = 'something_new'
    bot.settle(seconds=600)
    assert len(bot.book.orders) == 1 and bot.executor.unchecked == {'AAA'}


def test_an_unfilled_order_is_cancelled(bot, server):
    bot.buy()
    bot.settle(seconds=61)
    assert server.orders[0]['state'] == 'cancelled'
    bot.settle(seconds=1)
    assert bot.book.orders == []


def test_a_failed_cancellation_keeps_the_fill_and_is_repeated(bot, server):
    bot.buy()
    server.fill(server.orders[0], 1, 100.0, state='confirmed')
    server.fail_tools['cancel_equity_order'] = 500
    assert [f.shares for f in bot.settle(seconds=61)] == [1]
    server.fail_tools.clear()
    bot.settle(seconds=1)
    assert server.orders[0]['state'] == 'cancelled'


# ---------------- approvals ----------------
def test_with_approvals_on_no_order_is_sent(bot, server):
    server.approvals_on = True
    with pytest.raises(OrderNotPlaced) as error:
        bot.buy()
    assert 'approvals off' in str(error.value) and bot.sent() == []


@pytest.mark.parametrize('answer', [None, 'false'])
def test_an_unclear_approval_setting_sends_nothing(bot, server, answer):
    server.approvals_on = answer
    with pytest.raises(OrderNotPlaced):
        bot.buy()
    assert bot.sent() == []


def test_an_order_waiting_for_approval_is_withdrawn(bot, server):
    server.next_place = 'approval'
    with pytest.raises(OrderNotPlaced) as error:
        bot.buy()
    assert 'approval' in str(error.value)
    assert server.approvals[0]['state'] == 'declined' and bot.book.orders == []


def test_an_order_that_can_still_be_approved_is_not_forgotten(bot, server):
    server.next_place, server.decline_works = 'approval', False
    bot.buy()
    bot.settle(seconds=600)
    assert len(bot.book.orders) == 1 and bot.executor.unchecked == {'AAA'}
    bot.restart()
    bot.settle(seconds=600)
    assert len(bot.book.orders) == 1
    server.approvals[0]['state'] = 'approved'  # the owner approves it after all
    server.fill(server.add_order(bot.sent()[0]), 2, 100.0)
    assert [f.shares for f in bot.settle(seconds=1)] == [2]


def test_an_approval_robinhood_does_not_list_is_still_remembered(bot, server):
    server.next_place, server.decline_works = 'approval', False
    bot.buy()
    server.approvals.clear()
    bot.settle(seconds=600)
    assert len(bot.book.orders) == 1


def test_an_order_the_owner_declines_is_forgotten(bot, server):
    server.next_place, server.decline_works = 'approval', False
    bot.buy()
    server.approvals[0]['state'] = 'TRADE_APPROVAL_STATE_DECLINED'
    bot.settle(seconds=600)
    assert bot.book.orders == [] and bot.book.cash == 1000


# ---------------- holdings ----------------
def test_holdings_come_from_the_separate_account(bot, server):
    server.move('AAA', 2.5)
    server.move('BBB', 0)  # sold before; Robinhood still lists it
    assert bot.agent.positions() == {'AAA': 2.5}
    assert bot.sent('get_equity_positions') == [{'account_number': ACCOUNT}]


@pytest.mark.parametrize(
    'rows',
    [
        None,
        [{'symbol': 'AAA'}],
        [{'quantity': '1'}],
        [{'symbol': 'AAA', 'quantity': 'NaN'}],
        [{'symbol': 'AAA', 'quantity': '-1'}],
        [{'symbol': 'AAA', 'quantity': '1'}] * 2,
    ],
)
def test_no_buying_when_the_holdings_make_no_sense(bot, server, rows):
    server.positions = rows
    with pytest.raises(AgentError):
        bot.agent.positions()
    with pytest.raises(OrderNotPlaced):
        bot.buy()
    assert bot.sent() == []


def test_holdings_are_compared_after_a_restart(bot, server):
    bot.buy()
    server.fill(server.orders[0], 2, 100.0)
    bot.settle(seconds=1)
    server.move('AAA', -1)  # sold in the Robinhood app
    bot.restart()
    with pytest.raises(OrderNotPlaced, match='No new positions until they match'):
        bot.buy()
    assert len(bot.sent()) == 1


def sell_by_hand(server, shares, price, **changes):
    order = server.add_order({'symbol': 'AAA', 'side': 'sell', 'type': 'market', 'quantity': shares, 'limit_price': 0})
    server.fill(order, shares, price)
    order.update(changes)


def test_a_sale_in_the_robinhood_app_is_booked_from_its_order(bot, server):
    bot.buy()
    server.fill(server.orders[0], 2, 100.0)
    bot.settle(seconds=1)
    sell_by_hand(server, 1, 90.0)
    server.page_size = 1  # spread over pages
    bot.restart()
    [fill] = bot.executor.reconcile(bot.clock.now())
    assert (fill.shares, fill.price, bot.book.shares('AAA')) == (1, 90.0, 1)
    assert bot.executor.reconcile(bot.clock.now()) == [] and len(bot.sent()) == 1


@pytest.mark.parametrize(
    'change',
    [
        {'id': None},
        {'side': 'short'},
        {'cumulative_quantity': None},
        {'cumulative_quantity': '-1'},
        {'average_price': None},
        {'average_price': '0'},
        {'created_at': None},
        {'created_at': 'yesterday'},
    ],
)
def test_a_sale_that_cannot_be_read_is_not_booked(bot, server, change):
    bot.buy()
    server.fill(server.orders[0], 2, 100.0)
    bot.settle(seconds=1)
    sell_by_hand(server, 1, 90.0, **change)
    with pytest.raises(AgentError):
        bot.agent.traded('AAA')
    assert bot.executor.reconcile(bot.clock.now()) == [] and bot.book.shares('AAA') == 2


# ---------------- protocol ----------------
def test_an_answer_that_never_ends_is_given_up(bot, server, monkeypatch):
    times = iter([0, 0, 0, 0] + [1000] * 50)
    bot.agent.clock = lambda: next(times)
    with pytest.raises(AgentError):
        bot.agent.balances()


def test_no_connection_at_all(signin, bot):
    def fail(*_, **__):
        raise requests.ConnectionError('https://agent.robinhood.com Bearer abc')

    bot.agent.post = fail
    with pytest.raises(AgentError) as error:
        bot.agent.balances()
    assert 'Bearer' not in str(error.value)


# ---------------- permission ----------------
def test_without_robinhoods_permission_nothing_is_called(bot, server):
    agent = RobinhoodAgent(bot.signin, bot.details, permitted=False, post=server.post)
    before = len(server.calls)
    assert 'not available yet' in agent.problem()
    with pytest.raises(OrderRejected):
        agent.place(KEY, 'BUY', 'AAA', 1, 100.0)
    with pytest.raises(AgentError):
        agent.balances()
    assert len(server.calls) == before


# ---------------- web ----------------
@pytest.fixture
def web(load_app, server):
    m, c, settings_file = load_app(password='correct-horse')
    login(c, 'correct-horse')
    m.RH_AGENT.permitted = True
    m.RH_AGENT.post = m.RH_AGENT.login.post = server.post
    server.now = lambda: dt.datetime.now(ET)
    return m, c, settings_file


def test_nothing_connects_while_real_orders_are_switched_off(load_app):
    m, c, _ = load_app(password='correct-horse')
    login(c, 'correct-horse')
    m.RH_AGENT.permitted = False
    status = c.get('/api/robinhood-agent').get_json()
    assert status['connected'] is False and status['permitted'] is False and 'switched off' in status['message']
    for action in ('connect', 'finish'):
        r = c.post(f'/api/robinhood-agent/{action}', json={'address': 'http://x/?code=1'})
        assert not r.get_json()['success']
    assert c.get('/api/status').get_json()['live']['available'] is False


def test_connecting_on_this_computer(web, server):
    m, c, settings_file = web
    base = 'http://127.0.0.1:5000'
    login_there = c.post('/api/login', json={'password': 'correct-horse'}, base_url=base)
    assert login_there.status_code == 200
    r = c.post('/api/robinhood-agent/connect', json={}, base_url=base).get_json()
    assert r['paste'] is False
    back = returned(r['url'])
    assert back.startswith(CALLBACK)
    assert c.get(back[len(base) :], base_url=base).location == '/settings#realOrders'
    status = c.get('/api/robinhood-agent').get_json()
    assert status == {'connected': True, 'account': '1234', 'cash': 1000, 'equity': 1500, 'needs_approval': False}
    assert m.RUNNER.mode == 'PAPER'  # connecting changes nothing by itself
    assert c.get('/api/status').get_json()['live']['available'] is True


def test_connecting_a_hosted_dashboard(web, server):
    m, c, _ = web
    m.SERVICES.is_cloud = True
    r = c.post('/api/robinhood-agent/connect', json={}, base_url='http://bot.example.com')
    assert r.status_code == 401  # the login belongs to the address it was made at
    c.post('/api/login', json={'password': 'correct-horse'}, base_url='https://bot.example.com')
    r = c.post('/api/robinhood-agent/connect', json={}, base_url='https://bot.example.com').get_json()
    assert r['paste'] is False
    back = returned(r['url'])
    assert back.startswith('https://bot.example.com/robinhood-agent/callback?')
    assert server.registrations[-1]['redirect_uris'] == ['https://bot.example.com/robinhood-agent/callback']
    assert c.get(back, base_url='https://bot.example.com').location == '/settings#realOrders'
    assert c.get('/api/robinhood-agent', base_url='https://bot.example.com').get_json()['connected'] is True


def test_a_hosted_address_robinhood_does_not_allow_yet_is_named(web, server):
    m, c, _ = web
    m.SERVICES.is_cloud = True
    server.register_status = 400
    r = c.post('/api/robinhood-agent/connect', json={})
    assert r.status_code == 502
    assert 'allow this address: https://localhost/robinhood-agent/callback' in r.get_json()['message']


def test_connecting_over_the_home_network_by_pasting(web, server):
    m, c, settings_file = web
    r = c.post('/api/robinhood-agent/connect', json={}).get_json()
    assert r['paste'] is True
    assert c.post('/api/robinhood-agent/finish', json={'address': 'http://127.0.0.1/?code=x'}).status_code == 400
    assert c.post('/api/robinhood-agent/finish', json={'address': returned(r['url'])}).get_json()['success']
    assert c.post('/api/robinhood-agent/disconnect', json={}).get_json()['success']
    assert c.get('/api/robinhood-agent').get_json()['connected'] is False


def test_tokens_never_reach_the_browser_or_the_settings(web, server):
    m, c, settings_file = web
    r = c.post('/api/robinhood-agent/connect', json={}).get_json()
    c.post('/api/robinhood-agent/finish', json={'address': returned(r['url'])})
    token = m.RH_AGENT.login.access_token()
    c.post('/api/settings', json={'rh_agent': {'refresh_token': 'mine'}, 'stocks': ['SPY']})
    assert m.RH_AGENT.login.access_token() == token
    pages = [c.get(p).get_data(as_text=True) for p in ('/api/settings', '/api/status', '/api/robinhood-agent')]
    seen = ''.join(pages) + settings_file.read_text() + json.dumps(m.STORE.events())
    assert token not in seen and server.refresh_token not in seen and ACCOUNT not in seen


def test_not_disconnected_while_an_order_is_open(web):
    m, c, _ = web
    m.RUNNER.live.orders.append({'key': KEY, 'symbol': 'AAA'})
    assert c.post('/api/robinhood-agent/disconnect', json={}).status_code == 409


def test_problems_are_shown_in_plain_words(web, server):
    m, c, _ = web
    r = c.post('/api/robinhood-agent/connect', json={}).get_json()
    c.post('/api/robinhood-agent/finish', json={'address': returned(r['url'])})
    server.fail_tools['get_portfolio'] = 'API error 500: internal detail'
    message = c.get('/api/robinhood-agent').get_json()['message']
    assert 'could not be read' in message and 'internal detail' not in message
    server.accounts = []
    assert 'separate account' in c.get('/api/robinhood-agent').get_json()['message']
    server.tokens.clear()
    server.refresh_token = 'ended'
    status = c.get('/api/robinhood-agent').get_json()
    assert status['connected'] is False and 'Connect it again' in status['message']
    expired = c.post('/api/robinhood-agent/finish', json={'address': 'http://x/?code=1'})
    assert expired.status_code == 400 and 'expired' in expired.get_json()['message']


@pytest.mark.parametrize('body', [[], None, {}, {'address': 5}, {'address': 'x' * 9000}])
def test_malformed_finish_is_refused(web, body):
    assert web[1].post('/api/robinhood-agent/finish', json=body).status_code == 400


def test_every_route_needs_a_login(load_app):
    m, c, _ = load_app(password='correct-horse')
    assert c.get('/api/robinhood-agent').status_code == 401
    assert c.get('/robinhood-agent/callback?code=1').status_code in (302, 401)
    for action in ('connect', 'finish', 'disconnect'):
        assert c.post(f'/api/robinhood-agent/{action}', json={}).status_code == 401


def test_the_unknown_outcome_is_never_reported_as_refused(bot, server):
    server.next_place = 'busy'
    with pytest.raises(OrderUnknown):
        bot.agent.place(KEY, 'BUY', 'AAA', 1, 100.0)
