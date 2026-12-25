"""Market presets, regime classification and applying a preset through the API."""

import datetime as dt
import os
import re

from test_app_security import load_app  # noqa: F401  (fixture)

from tradingbot.presets import MARKET_PRESETS, MarketRegimeDetector, classify, preset_changes, vix_from_vixy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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
        return {
            'SPY': {'last_trade_price': '103', 'previous_close': '102'},
            'VIXY': {'last_trade_price': '10', 'previous_close': '10'},
        }[symbol]

    def daily_closes(self, symbol, span):
        return [100.0, 101, 101, 102, 102]


def test_detector_classifies_and_caches():
    broker = FakeBroker()
    d = MarketRegimeDetector(broker, lambda: None, log=lambda *a: None)
    r = d.detect()
    assert r['condition'] == 'bullish' and r['weekly_change'] == 3.0 and r['spy_price'] == 103
    calls = broker.calls
    assert d.detect() is r and broker.calls == calls  # cached
    d.detect(use_cache=False)
    assert broker.calls > calls


def test_detector_reports_login_problem():
    d = MarketRegimeDetector(
        FakeBroker(), lambda: 'Not authenticated - go to /auth-robinhood to connect', log=lambda *a: None
    )
    r = d.detect()
    assert r['condition'] == 'stagnant' and r['needs_auth'] is True and 'error' in r


def test_detector_hides_exception_text():
    class Broken(FakeBroker):
        def quote(self, symbol):
            raise RuntimeError('secret internals')

    r = MarketRegimeDetector(Broken(), lambda: None, log=lambda *a: None).detect()
    assert 'secret internals' not in r['error']


def test_applying_preset_keeps_risk_settings_and_halt(load_app):
    m, c, _ = load_app(
        settings={'stop_loss_pct': 0.1, 'paper_starting_cash': 5000, 'trading_halted': {'at': 'x', 'reason': 'test'}}
    )
    r = c.post('/api/apply-strategy', json={'strategy': 'bearish'})
    assert r.get_json()['success']
    s = m.load_settings()
    assert s['stocks'] == MARKET_PRESETS['bearish']['stocks']
    assert s['stop_loss_pct'] == 0.1 and s['paper_starting_cash'] == 5000
    assert s['trading_halted']['reason'] == 'test'
    assert c.post('/api/bot/start').get_json()['success'] is False  # still halted


def preview(c, **body):
    return c.post('/api/settings/preview', json=body)


def test_preview_lists_what_a_preset_changes_and_saves_nothing(load_app):
    m, c, _ = load_app(settings={'stocks': ['QQQ', 'HOOD'], 'max_cash_per_stock': 0.25, 'stop_loss_pct': 0.1})
    before = m.load_settings()
    r = preview(c, preset='correction').get_json()
    assert r['changes'] == [
        'Stocks: added VOO, VTI, SCHG, VUG and removed HOOD',
        'Trading buffer: 2% to 1.8%',
        'SMA window: 12 to 10',
        'Maximum cash per stock: 25% to 20%',
        'Check interval: 30 seconds to 25 seconds',
    ]
    assert r['notes'] == [] and m.load_settings() == before

    c.post('/api/apply-strategy', json={'strategy': 'correction'})
    assert preview(c, preset='correction').get_json()['changes'] == []


def test_preview_of_a_form_ignores_protected_settings_and_refuses_bad_values(load_app):
    m, c, _ = load_app()
    form = {'stop_loss_pct': 0.1, 'trading_mode': 'live', 'trading_halted': None}
    assert preview(c, settings=form).get_json()['changes'] == ['Stop-loss: 5% to 10%']
    assert preview(c, settings={'stop_loss_pct': 9}).status_code == 400
    for body in ({}, {'preset': 'nonsense'}, {'preset': ['x']}, {'settings': [1]}):
        assert preview(c, **body).status_code == 400
    assert c.post('/api/settings/preview', json=[1]).status_code == 400


def test_preview_says_what_happens_to_held_stocks_and_unused_settings(load_app):
    m, c, _ = load_app(settings={'stocks': ['QQQ', 'HOOD'], 'timeframe': 'swing'})
    with m.paper_lock:
        m.PAPER.start(10_000)
        for symbol in ('QQQ', 'HOOD'):
            m.PAPER.buy(symbol, 1, 100)
    notes = preview(c, preset='bullish').get_json()['notes']
    assert len(notes) == 2 and 'still holds HOOD.' in notes[0] and 'only by the SMA strategy' in notes[1]


def test_strategy_page_never_applies_a_preset_by_itself(load_app):
    """QA-019: 30 idle seconds used to replace the owner's stocks with the suggested preset."""
    with open(os.path.join(ROOT, 'static', 'js', 'select_strategy.js')) as f:
        source = f.read()
    calls = re.findall(r'(?<!function )\bapplySelectedStrategy\(', source)
    assert len(calls) == 1  # from useSavedStrategy, which changes nothing
    assert 'openDashboard();' in source.split('function startCountdown')[1].split('function ')[0]
