"""The stock or fund suggested on Home: which one, when it looks, and that only the owner adds it."""

import datetime as dt
import json

import pytest
from test_app_security import load_app, login  # noqa: F401  (fixture)
from test_suggestions import DAYS, LONG, Prices, finder, market, search, walk

from tradingbot.market_clock import ET
from tradingbot.stock_ideas import IGNORED_DAYS, LOOK_AGAIN_DAYS, StockIdeas, describe_idea, pick_idea
from tradingbot.storage import Store
from tradingbot.suggestions import suggest

NOW = dt.datetime.combine(DAYS[-1], dt.time(18, 0), ET)
OWNED = {**LONG, 'stocks': ['OWN']}
TODAY = NOW.date()


@pytest.fixture(scope='module')
def result():
    return suggest(market(), OWNED, watched={'OWN': walk(99, 0.0005)})


def best(result):
    return result['picks'][0]['symbol']


def test_the_best_one_that_is_new_and_not_ignored(result):
    first, second = (pick['symbol'] for pick in result['picks'][:2])
    assert pick_idea(result, ['OWN'], {}, TODAY)['symbol'] == first
    assert pick_idea(result, [first], {}, TODAY)['symbol'] == second
    assert pick_idea(result, [], {first: TODAY.isoformat()}, TODAY)['symbol'] == second


def test_an_ignored_one_comes_back_after_90_days(result):
    ignored = {best(result): TODAY.isoformat()}
    just_before = TODAY + dt.timedelta(days=IGNORED_DAYS - 1)
    assert pick_idea(result, [], ignored, just_before)['symbol'] != best(result)
    assert pick_idea(result, [], ignored, just_before + dt.timedelta(days=1))['symbol'] == best(result)


def test_nothing_below_the_average_is_an_idea(result):
    average = result['average']['ranked']['ratio']
    good = [pick['symbol'] for pick in result['picks'] if pick['ranked']['ratio'] > average]
    assert 0 < len(good) < len(result['picks'])
    assert pick_idea(result, good, {}, TODAY) is None


def test_one_that_moves_with_a_stock_on_the_list_is_no_idea():
    history = market()
    top = best(suggest(history, OWNED))
    twin = suggest(history, OWNED, watched={'OWN': [(day, close * 2) for day, close in history[top]]})
    assert twin['picks'][0]['alike'] == {'symbol': 'OWN', 'correlation': pytest.approx(1)}
    assert pick_idea(twin, ['OWN'], {}, TODAY)['symbol'] != top


def test_the_card_gives_the_result_the_average_and_the_likeness(result):
    pick = result['picks'][0]
    reasons = ' '.join(describe_idea(pick, result)['reasons'])
    assert f'{pick["ranked"]["annual_return"]:.1%} a year' in reasons
    assert f'{result["average"]["ranked"]["annual_return"]:.1%} a year' in reasons
    assert f'average of {result["average"]["check"]["annual_return"]:.1%}' in reasons
    assert 'moves most like OWN' in reasons


def test_a_stock_without_prices_is_named_not_guessed():
    compared = suggest(market(), OWNED, watched={'OWN': []})
    assert compared['picks'][0]['alike'] is None
    assert 'could not be compared with OWN' in describe_idea(compared['picks'][0], compared)['reasons'][-1]


# ---------------- when it looks ----------------


class Clock:
    now = NOW

    def __call__(self):
        return self.now


@pytest.fixture
def ideas(tmp_path):
    clock = Clock()
    made = StockIdeas(
        Store(str(tmp_path / 'bot.sqlite3')), finder(Prices({**market(), 'OWN': walk(99, 0.0005)})), clock
    )
    made.clock = clock
    return made


def look(ideas, settings=OWNED):
    began = ideas.look(settings)
    if began:
        ideas.finder.thread.join(30)
    return began


def test_it_looks_once_a_week_and_when_the_setup_changes(ideas):
    assert ideas.current(OWNED) == {'idea': None, 'due': True}
    assert look(ideas)
    assert ideas.current(OWNED)['idea'] and not ideas.current(OWNED)['due']
    assert not look(ideas)

    ideas.clock.now = NOW + dt.timedelta(days=LOOK_AGAIN_DAYS)
    assert ideas.current(OWNED)['due'] and ideas.current(OWNED)['idea']  # the old one stays until then
    other = {**OWNED, 'strategy': 'mid_term'}
    assert ideas.current(other) == {'idea': None, 'due': True}  # an idea for another strategy is not shown


def test_ideas_survive_a_restart(ideas):
    look(ideas)
    ideas.ignore(ideas.current(OWNED)['idea']['symbol'])
    again = StockIdeas(ideas.store, ideas.finder, ideas.clock)
    assert again.current(OWNED) == ideas.current(OWNED)


def test_a_failure_is_not_repeated_for_an_hour(ideas):
    ideas.finder.login_check = lambda: 'Not authenticated'
    assert look(ideas)
    assert ideas.current(OWNED) == {'idea': None, 'due': False}
    ideas.clock.now = NOW + dt.timedelta(minutes=61)
    assert ideas.current(OWNED)['due']


def test_no_ideas_when_switched_off_or_intraday(ideas):
    for settings in ({**OWNED, 'suggest_stocks': False}, {**OWNED, 'strategy': 'sma', 'timeframe': 'intraday'}):
        assert ideas.current(settings) == {'idea': None, 'due': False}
        assert not look(ideas, settings)


def test_a_search_on_the_settings_page_is_not_shown_on_home(ideas):
    search(ideas.finder, OWNED)
    assert ideas.current(OWNED)['idea'] is None


# ---------------- the page ----------------


@pytest.fixture
def web(load_app, ideas):
    m, c, settings_file = load_app(settings=OWNED)
    ideas.store = m.STORE
    m.SERVICES.ideas = ideas
    m.SERVICES.broker.symbol_problem = lambda symbol: None
    return m, c, settings_file


def shown(m, c):
    assert c.get('/api/stock-idea').get_json()['due']
    assert c.post('/api/stock-idea/look').get_json()['started'] is True
    m.SERVICES.ideas.finder.thread.join(30)
    return c.get('/api/stock-idea').get_json()['idea']['symbol']


def answer(c, symbol, action):
    return c.post('/api/stock-idea', json={'symbol': symbol, 'action': action})


def test_looking_changes_no_setting_and_add_changes_only_the_list(web):
    m, c, _ = web
    before = m.load_settings()
    symbol = shown(m, c)
    assert m.load_settings() == before
    assert answer(c, symbol, 'add').status_code == 200
    assert m.load_settings() == {**before, 'stocks': ['OWN', symbol]}
    assert answer(c, symbol, 'add').status_code == 409  # a second press adds nothing


def test_ignore_hides_it_and_changes_no_setting(web):
    m, c, _ = web
    symbol, before = shown(m, c), m.load_settings()
    assert answer(c, symbol, 'ignore').status_code == 200
    assert m.load_settings() == before
    assert c.get('/api/stock-idea').get_json()['idea']['symbol'] != symbol


@pytest.mark.parametrize('answered', ['cannot be traded', ConnectionError('secret')])
def test_one_robinhood_does_not_confirm_is_not_added(web, answered):
    m, c, _ = web

    def problem(symbol):
        if isinstance(answered, Exception):
            raise answered
        return answered

    symbol, before = shown(m, c), m.load_settings()
    m.SERVICES.broker.symbol_problem = problem
    response = answer(c, symbol, 'add')
    assert response.status_code == 409 and 'secret' not in response.get_data(as_text=True)
    assert m.load_settings() == before


@pytest.mark.parametrize(
    'body, status',
    [
        (None, 400),
        ([], 400),
        ({'symbol': 'GLD'}, 400),
        ({'symbol': 7, 'action': 'add'}, 400),
        ({'symbol': 'EVIL', 'action': 'add'}, 409),
        ({'symbol': 'EVIL', 'action': 'ignore'}, 409),
    ],
)
def test_only_the_idea_on_the_card_can_be_answered(web, body, status):
    m, c, settings_file = web
    shown(m, c)
    before = json.loads(settings_file.read_text())
    assert c.post('/api/stock-idea', json=body).status_code == status
    assert json.loads(settings_file.read_text()) == before


def test_the_routes_need_a_login(load_app):
    _, c, _ = load_app(password='correct horse')
    assert c.get('/api/stock-idea').status_code in (302, 401)
    for path in ('/api/stock-idea', '/api/stock-idea/look'):
        assert c.post(path, json={'symbol': 'GLD', 'action': 'add'}).status_code in (302, 401)
