"""
Journal/performance APIs and one end-to-end run of the bot loop against a
fake Robinhood, checking that paper trades update the paper portfolio,
the journal and the equity history.
"""

import csv
import io

from test_app_security import load_app  # noqa: F401  (fixture)

from tradingbot.broker import RobinhoodBroker


def test_journal_and_csv(load_app):
    m, c, _ = load_app()
    now = m.MarketClock.now()
    m.STORE.record_trade(now, 'QQQ', 'BUY', 10, 500.5, 'Price below SMA band')
    m.STORE.record_trade(now, 'QQQ', 'SELL', 10, 505.0, '=HYPERLINK("x")', pnl=45.0, avg_cost=500.5)
    data = c.get('/api/journal?symbol=qqq&side=sell').get_json()
    assert [t['side'] for t in data['trades']] == ['SELL']
    r = c.get('/api/journal.csv')
    assert r.mimetype == 'text/csv'
    rows = list(csv.reader(io.StringIO(r.get_data(as_text=True))))
    assert rows[0][:3] == ['ts', 'symbol', 'side']
    assert rows[2][7].startswith("'=")  # formula neutralized
    assert rows[2][5] == '45.0'


def test_pages_require_login_when_password_set(load_app):
    m, c, _ = load_app(password='correct-horse')
    assert c.get('/journal').status_code == 302
    assert c.get('/api/performance').status_code == 401
    c.post('/api/login', json={'password': 'correct-horse'})
    for page in ('/journal', '/performance'):
        r = c.get(page)
        assert r.status_code == 200 and b'PAPER' in r.data


def test_performance_and_paper_reset(load_app):
    m, c, _ = load_app()
    m.PAPER.start(1_000, m.MarketClock.now())
    m.PAPER.buy('ABC', 10, 50)
    m.STORE.record_equity(m.MarketClock.now(), 1_000, 500)
    perf = c.get('/api/performance').get_json()
    assert perf['paper']['positions']['ABC']['shares'] == 10
    assert perf['stats']['starting_value'] == 1_000
    r = c.post('/api/paper/reset', json={'starting_cash': 5})
    assert r.status_code == 400
    r = c.post('/api/paper/reset', json={'starting_cash': 2_500})
    assert r.get_json()['success']
    assert m.PAPER.cash == 2_500 and not m.PAPER.positions
    assert c.get('/api/performance').get_json()['equity_curve'] == []


def test_paper_reset_refused_while_running(load_app):
    m, c, _ = load_app()
    m.RUNNER.set(running=True)
    try:
        assert c.post('/api/paper/reset', json={}).status_code == 409
    finally:
        m.RUNNER.set(running=False)


class FakeClock:
    def status(self):
        return {'open': True, 'reason': 'Open', 'closes_at': None, 'next_open': None, 'early_close': False}

    def trading_days_back(self, day, count):
        import datetime as dt

        return [day - dt.timedelta(days=i) for i in range(count)]


def test_bot_loop_trades_paper_portfolio(load_app, monkeypatch):
    m, c, settings_file = load_app(
        settings={
            'stocks': ['TEST'],
            'sma_window': 3,
            'trading_buffer': 0.01,
            'check_interval': 1,
            'max_cash_per_stock': 0.5,
            'min_shares_to_buy': 1,
            'paper_starting_cash': 1_000,
            'stop_loss_pct': 0,
            'max_daily_loss_pct': 0,
            'pdt_guard': False,
        }
    )
    monkeypatch.setenv('ROBINHOOD_USERNAME', 'me')
    monkeypatch.setenv('ROBINHOOD_PASSWORD', 'pw')
    monkeypatch.setattr(m, 'ensure_logged_in', lambda: True)  # the real login check still runs
    runner = m.RUNNER
    runner.clock_factory = lambda settings: FakeClock()

    # 3 flat prices to fill the SMA window, a dip (BUY), then a jump (SELL)
    prices = iter([100, 100, 100, 95, 95, 110, 110])
    ticks = {'n': 0}

    class FakeRH:
        class account:
            build_user_profile = staticmethod(lambda: {'cash': '50000', 'equity': '50000'})
            build_holdings = staticmethod(lambda: {})

        class stocks:
            @staticmethod
            def get_latest_price(symbols):
                return [str(next(prices))]

    runner.broker = RobinhoodBroker(FakeRH)

    def fake_sleep(seconds):
        ticks['n'] += 1
        if ticks['n'] >= 6:
            runner.stop_event.set()

    runner.sleep = fake_sleep
    sent = []

    class Rec:
        name = 'rec'

        def send(self, title, message, priority='default'):
            sent.append(title)

    from tradingbot.notify import Notifier

    runner.notifier = Notifier([Rec()], background=False)

    runner.set(running=True)
    runner.stop_event.clear()
    runner.run()

    trades = list(reversed(m.STORE.trades()))
    assert [t['side'] for t in trades] == ['BUY', 'SELL']
    buy, sell = trades
    assert buy['shares'] == 5  # 50% of $1,000 paper cash at ~$95
    assert sell['pnl'] > 0 and sell['reason'] == 'SMA mean reversion: sell signal'
    assert m.PAPER.starting_cash == 1_000  # paper_starting_cash, not the real $50k
    assert m.PAPER.positions == {}
    assert m.PAPER.cash > 1_000
    assert m.STORE.equity_curve(), 'equity snapshots saved'
    assert m.STORE.recent_prices('TEST', 10, 60, m.MarketClock.now()), 'prices saved for warm-up'
    assert runner.running is False
    assert [t['action'] for t in runner.snapshot()['trade_log']] == ['SELL', 'BUY']
    assert sent == ['🟢 PAPER BUY TEST', '🔴 PAPER SELL TEST']
