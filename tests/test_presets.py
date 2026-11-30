"""Market presets, regime classification and applying a preset through the API."""
import datetime as dt

from test_app_security import load_app  # noqa: F401  (fixture)
from tradingbot.presets import (MARKET_PRESETS, MarketRegimeDetector, classify, preset_changes,
                                vix_from_vixy)


def test_classify_rules():
    assert classify(3.0, 0, 20)[0] == 'volatile'
    assert classify(0.1, 0, 30)[0] == 'volatile'
    assert classify(0.5, 3, 20) == ('bullish', 80)
    assert classify(-0.5, -3, 20) == ('bearish', 80)
    assert classify(0.2, -4, 20) == ('correction', 65)
    assert classify(0.8, 1, 20) == ('recovery', 60)
    assert classify(0.1, 0.5, 20) == ('stagnant', 70)
    assert classify(-0.8, 1.5, 20) == ('stagnant', 50)


def test_vix_from_vixy():
    assert [vix_from_vixy(x) for x in (12, 7, -7, 0)] == [35, 28, 15, 20]


def test_preset_changes_only_touch_preset_keys():
    changes = preset_changes('bullish', now=dt.datetime(2026, 1, 2, 3, 4, 5))
    assert changes['stocks'] == MARKET_PRESETS['bullish']['stocks']
    assert changes['stocks'] is not MARKET_PRESETS['bullish']['stocks']
    assert changes['preset_applied_at'] == '2026-01-02 03:04:05'
    assert 'stop_loss_pct' not in changes
    assert preset_changes('nonsense')['preset_applied'] == 'stagnant'


class FakeBroker:
    def __init__(self):
        self.calls = 0

    def quote(self, symbol):
        self.calls += 1
        return {'SPY': {'last_trade_price': '103', 'previous_close': '102'},
                'VIXY': {'last_trade_price': '10', 'previous_close': '10'}}[symbol]

    def daily_closes(self, symbol, span):
        return [100.0, 101, 101, 102, 102]


def test_detector_classifies_and_caches():
    broker = FakeBroker()
    d = MarketRegimeDetector(broker, lambda: None, log=lambda *a: None)
    r = d.detect()
    assert r['condition'] == 'bullish' and r['weekly_change'] == 3.0 and r['spy_price'] == 103
    calls = broker.calls
    assert d.detect() is r and broker.calls == calls       # cached
    d.detect(use_cache=False)
    assert broker.calls > calls


def test_detector_reports_login_problem():
    d = MarketRegimeDetector(FakeBroker(), lambda: 'Not authenticated - go to /auth-robinhood to connect',
                             log=lambda *a: None)
    r = d.detect()
    assert r['condition'] == 'stagnant' and r['needs_auth'] is True and 'error' in r


def test_detector_hides_exception_text():
    class Broken(FakeBroker):
        def quote(self, symbol):
            raise RuntimeError('secret internals')
    r = MarketRegimeDetector(Broken(), lambda: None, log=lambda *a: None).detect()
    assert 'secret internals' not in r['error']


def test_applying_preset_keeps_risk_settings_and_halt(load_app):
    m, c, _ = load_app(settings={'stop_loss_pct': 0.1, 'paper_starting_cash': 5000,
                                 'trading_halted': {'at': 'x', 'reason': 'test'}})
    r = c.post('/api/apply-strategy', json={'strategy': 'bearish'})
    assert r.get_json()['success']
    s = m.load_settings()
    assert s['stocks'] == MARKET_PRESETS['bearish']['stocks']
    assert s['stop_loss_pct'] == 0.1 and s['paper_starting_cash'] == 5000
    assert s['trading_halted']['reason'] == 'test'
    assert c.post('/api/bot/start').get_json()['success'] is False   # still halted
