import datetime as dt

import pytest

from tradingbot.market_clock import ET
from tradingbot.paper import InsufficientFunds, PaperPortfolio
from tradingbot.performance import daily_pnl, max_drawdown, summarize
from tradingbot.storage import Store


@pytest.fixture
def store(tmp_path):
    s = Store(str(tmp_path / 'bot.sqlite3'))
    yield s
    s.close()


def t(h, m=0, day=30):
    return dt.datetime(2026, 11, day, h, m, tzinfo=ET)


def test_trades_roundtrip_and_filters(store):
    store.record_trade(t(10), 'QQQ', 'BUY', 10, 500.5, 'Price below SMA band')
    store.record_trade(t(11), 'QQQ', 'SELL', 10, 505.0, 'Price above SMA band', pnl=45.0, avg_cost=500.5)
    store.record_trade(t(12), 'SPY', 'BUY', 5, 600.0)
    rows = store.trades()
    assert [r['symbol'] for r in rows] == ['SPY', 'QQQ', 'QQQ']   # newest first
    assert len(store.trades(symbol='qqq')) == 2
    assert store.trades(side='SELL')[0]['pnl'] == 45.0


def test_equity_snapshots_are_throttled(store):
    assert store.record_equity(t(10), 10_000, 10_000)
    assert not store.record_equity(t(10, 0) + dt.timedelta(seconds=30), 10_010, 10_000)
    assert store.record_equity(t(10, 1), 10_020, 10_000)
    assert [r['equity'] for r in store.equity_curve()] == [10_000, 10_020]


def test_recent_prices_ignore_stale_history(store):
    for i in range(30):
        store.record_price(t(10) + dt.timedelta(seconds=30 * i), 'QQQ', 500 + i)
    now = t(10, 20)
    assert store.recent_prices('QQQ', 5, 20, now) == [525, 526, 527, 528, 529]
    assert store.recent_prices('QQQ', 5, 20, t(15)) == []   # newest price too old
    store.prune_prices(t(10, 10))
    assert len(store.recent_prices('QQQ', 100, 20, now)) == 10


def test_paper_portfolio_buy_sell_and_persistence(store):
    p = PaperPortfolio(store)
    assert not p.initialized
    p.start(10_100)
    p.buy('QQQ', 10, 500)
    p.buy('QQQ', 10, 510)
    assert p.shares('QQQ') == 20 and p.avg_cost('QQQ') == 505
    assert p.cash == 0
    with pytest.raises(InsufficientFunds):
        p.buy('SPY', 1, 600)
    pnl, avg = p.sell('QQQ', 20, 515)
    assert pnl == 200 and avg == 505
    assert 'QQQ' not in p.positions
    # Survives a restart
    again = PaperPortfolio(store)
    assert again.cash == 10_300 and again.starting_cash == 10_100


def test_paper_summary_and_reset(store):
    p = PaperPortfolio(store)
    p.start(1_000)
    p.buy('ABC', 10, 50)
    s = p.summary({'ABC': 60})
    assert s['equity'] == 1_100 and s['pnl'] == 100 and abs(s['return_pct'] - 0.1) < 1e-9
    store.record_trade(t(10), 'ABC', 'BUY', 10, 50)
    p.reset(2_000)
    assert p.cash == 2_000 and not p.positions
    assert store.trades() == []


def test_performance_summary():
    trades = [
        {'symbol': 'QQQ', 'side': 'BUY', 'pnl': None},
        {'symbol': 'QQQ', 'side': 'SELL', 'pnl': 50.0},
        {'symbol': 'SPY', 'side': 'BUY', 'pnl': None},
        {'symbol': 'SPY', 'side': 'SELL', 'pnl': -20.0},
    ]
    equity = [
        {'ts': t(10).isoformat(), 'equity': 10_000},
        {'ts': t(15).isoformat(), 'equity': 10_050},
        {'ts': dt.datetime(2026, 12, 1, 10, tzinfo=ET).isoformat(), 'equity': 9_900},
        {'ts': dt.datetime(2026, 12, 1, 15, tzinfo=ET).isoformat(), 'equity': 10_030},
    ]
    s = summarize(trades, equity, starting_cash=10_000)
    assert s['realized_pnl'] == 30.0
    assert s['round_trips'] == 2 and s['win_rate'] == 0.5
    assert abs(s['total_return'] - 0.003) < 1e-9
    assert abs(s['max_drawdown'] - (1 - 9_900 / 10_050)) < 1e-9
    assert s['daily_pnl'] == {'2026-11-30': 50.0, '2026-12-01': -20.0}
    assert s['by_symbol']['SPY']['realized_pnl'] == -20.0


def test_max_drawdown_and_daily_pnl_edge_cases():
    assert max_drawdown([]) == 0
    assert max_drawdown([100, 120, 90, 130]) == pytest.approx(0.25)
    assert daily_pnl([]) == {}


def test_last_prices(store):
    store.record_price(t(10), 'QQQ', 500)
    store.record_price(t(11), 'QQQ', 505)
    assert store.last_prices(['QQQ', 'SPY']) == {'QQQ': 505}
