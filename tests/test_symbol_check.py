"""New symbols are checked with Robinhood before the settings are saved."""

from types import SimpleNamespace

import pytest
from test_app_security import load_app  # noqa: F401  (pytest fixture)

from tradingbot.broker import RobinhoodBroker

LISTED = {
    'NVDA': {'symbol': 'NVDA', 'state': 'active', 'tradability': 'tradable', 'tradeable': True},
    'BRK.B': {'symbol': 'BRK.B', 'state': 'active', 'tradability': 'tradable', 'tradeable': True},
    'OLDCO': {'symbol': 'OLDCO', 'state': 'inactive', 'tradability': 'untradable', 'tradeable': False},
    'CLOSING': {'symbol': 'CLOSING', 'state': 'active', 'tradability': 'position_closing_only', 'tradeable': True},
}


class Directory:
    """robin_stocks' instrument lookup. `answer` replaces every reply when set; an exception is raised."""

    def __init__(self):
        self.asked, self.answer = [], 'listed'
        self.helper = SimpleNamespace(request_get=self._get)
        self.urls = SimpleNamespace(instruments_url=lambda: 'instruments')

    def _get(self, url, kind, params):
        self.asked.append(params['symbol'])
        if isinstance(self.answer, Exception):
            raise self.answer
        if self.answer != 'listed':
            return self.answer
        found = LISTED.get(params['symbol'])
        return {'results': [found] if found else []}


@pytest.fixture
def web(load_app):
    m, c, _ = load_app(settings={'stocks': ['QQQ', 'SPY']})
    directory = Directory()
    m.SERVICES.broker = RobinhoodBroker(directory)
    return m, c, directory


def stocks(m):
    return m.load_settings()['stocks']


def test_only_new_symbols_are_asked_about(web):
    m, c, directory = web
    r = c.post('/api/settings', json={'stocks': ['spy', 'NVDA', 'nvda', 'BRK.B']})
    assert r.get_json() == {'success': True, 'warning': None}
    assert directory.asked == ['NVDA', 'BRK.B'] and 'BRK.B' in stocks(m)
    directory.asked.clear()
    c.post('/api/settings', json={'stop_loss_pct': 0.04})
    assert directory.asked == []


@pytest.mark.parametrize('symbol,why', [('NVDAA', 'no stock'), ('OLDCO', "can't be bought"), ('CLOSING', "can't be")])
def test_a_symbol_that_cannot_be_traded_is_refused_and_nothing_is_saved(web, symbol, why):
    m, c, _ = web
    r = c.post('/api/settings', json={'stocks': ['QQQ', symbol, 'NVDA'], 'stop_loss_pct': 0.01})
    assert r.status_code == 400
    assert symbol in r.get_json()['message'] and why in r.get_json()['message']
    assert stocks(m) == ['QQQ', 'SPY'] and m.load_settings()['stop_loss_pct'] == 0.05


@pytest.mark.parametrize('answer', [None, [None], {}, {'detail': 'x'}, ConnectionError('secret url')])
def test_symbols_are_saved_with_a_warning_when_robinhood_cannot_be_asked(web, answer):
    m, c, directory = web
    directory.answer = answer
    r = c.post('/api/settings', json={'stocks': ['QQQ', 'NVDA', 'ZZZ']})
    data = r.get_json()
    assert data['success'] and 'NVDA, ZZZ' in data['warning'] and 'secret' not in data['warning']
    assert directory.asked == ['NVDA'], 'an outage must not be waited for once per symbol'
    assert stocks(m) == ['QQQ', 'NVDA', 'ZZZ']


def test_the_real_library_offers_the_lookup_the_broker_uses():
    import robin_stocks.robinhood as rh

    assert callable(rh.helper.request_get) and rh.urls.instruments_url().startswith('https://api.robinhood.com/')
