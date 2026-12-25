"""Performance page: the comparison with SPY and how long trades were held."""

import datetime as dt

import pytest
from test_app_security import load_app  # noqa: F401  (fixture)

from tradingbot.market_clock import ET
from tradingbot.performance import compare_with_benchmark, round_trips
from tradingbot.price_history import HISTORY_DAYS, RETRY, PriceHistory
from tradingbot.storage import Store

MON, TUE, WED, THU = (dt.date(2026, 12, day) for day in (7, 8, 9, 10))
FRI_BEFORE = dt.date(2026, 12, 4)


def at(day, hour, minute=0):
    return dt.datetime.combine(day, dt.time(hour, minute), ET)


def snapshot(day, hour, equity):
    return {'ts': at(day, hour).isoformat(), 'equity': equity}


def trade(day, hour, side, symbol='QQQ', shares=5, pnl=None):
    return {'ts': at(day, hour).isoformat(), 'symbol': symbol, 'side': side, 'shares': shares, 'pnl': pnl}


# ---------------- against SPY ----------------
EQUITY = [snapshot(MON, 10, 1_000), snapshot(MON, 15, 1_010), snapshot(TUE, 15, 950), snapshot(WED, 11, 990)]
CLOSES = [(dt.date(2026, 12, 3), 480.0), (FRI_BEFORE, 500.0), (MON, 510.0), (TUE, 505.0)]


def test_comparison_starts_from_the_same_money_and_the_close_before():
    result = compare_with_benchmark(EQUITY, CLOSES, starting_value=1_000)
    assert [p['day'] for p in result['points']] == ['Start', '2026-12-07', '2026-12-08']  # Wednesday isn't finished
    assert [p['bot'] for p in result['points']] == pytest.approx([1, 1.01, 0.95])
    assert [p['benchmark'] for p in result['points']] == pytest.approx([1, 1.02, 1.01])
    assert result['bot_return'] == pytest.approx(-0.05) and result['benchmark_return'] == pytest.approx(0.01)
    assert result['bot_drawdown'] == pytest.approx(1 - 0.95 / 1.01)


def test_days_the_bot_was_off_are_left_out_but_spy_keeps_moving():
    rows = [snapshot(MON, 10, 1_000), snapshot(WED, 15, 1_000)]
    result = compare_with_benchmark(rows, [*CLOSES, (WED, 550.0)])
    assert [p['day'] for p in result['points']] == ['Start', '2026-12-07', '2026-12-09']
    assert result['benchmark_return'] == pytest.approx(0.10)


def test_a_shorter_period_starts_from_the_evening_before():
    result = compare_with_benchmark(EQUITY, CLOSES, starting_value=1_000, since=at(TUE, 12))
    assert [p['day'] for p in result['points']] == ['Start', '2026-12-08']
    assert result['bot_return'] == pytest.approx(950 / 1_010 - 1)
    assert result['benchmark_return'] == pytest.approx(505 / 510 - 1)
    assert compare_with_benchmark(EQUITY, CLOSES, since=at(THU, 9)) is None


@pytest.mark.parametrize(
    'rows,closes',
    [([], CLOSES), (EQUITY, []), (EQUITY, CLOSES[2:]), (EQUITY, CLOSES[:2]), ([snapshot(MON, 10, 0)], CLOSES)],
)
def test_nothing_is_made_up_when_it_cannot_be_compared(rows, closes):
    assert compare_with_benchmark(rows, closes) is None


# ---------------- time held ----------------
def test_time_held_runs_from_the_first_buy_to_the_last_sale():
    closed, still_open = round_trips(
        [
            trade(MON, 10, 'BUY', shares=3),
            trade(MON, 11, 'BUY', shares=2),  # one order, filled in two parts
            trade(MON, 11, 'BUY', 'SPY'),
            trade(TUE, 10, 'SELL', shares=4, pnl=8.0),
            trade(TUE, 12, 'SELL', shares=1, pnl=2.5),
            trade(WED, 10, 'BUY'),
        ]
    )
    assert closed == [
        {
            'symbol': 'QQQ',
            'opened': at(MON, 10).isoformat(),
            'closed': at(TUE, 12).isoformat(),
            'held_seconds': 26 * 3600,
            'shares': 5,
            'pnl': 10.5,
        }
    ]
    assert still_open == {'SPY': at(MON, 11).isoformat(), 'QQQ': at(WED, 10).isoformat()}


def test_a_clock_change_does_not_change_the_time_held():
    closed, _ = round_trips([trade(dt.date(2026, 10, 30), 12, 'BUY'), trade(dt.date(2026, 11, 2), 12, 'SELL')])
    assert closed[0]['held_seconds'] == 3 * 86400 + 3600  # the night the clocks went back is an hour longer


def test_a_sale_without_its_buy_is_listed_as_unknown():
    closed, still_open = round_trips([trade(MON, 10, 'SELL', pnl=1.0), trade(TUE, 10, 'BUY')])
    assert closed[0]['opened'] is None and closed[0]['held_seconds'] is None
    assert list(still_open) == ['QQQ']


# ---------------- where SPY prices come from ----------------
class Source:
    """A price history on a fake broker and clock."""

    def __init__(self, tmp_path):
        self.store = Store(str(tmp_path / 'bot.sqlite3'))
        self.bars, self.asked, self.problem, self.error = list(CLOSES), [], None, None
        self.time = at(WED, 12)
        self.history = PriceHistory(self, self.store, lambda: self.problem, now=lambda: self.time, log=lambda *a: None)

    def daily_bars(self, symbol, days):
        self.asked.append((symbol, days))
        if self.error:
            raise self.error
        return self.bars


def test_prices_are_fetched_once_a_day_and_survive_a_restart(tmp_path):
    s = Source(tmp_path)
    s.bars.append((WED, 999.0))  # today's unfinished bar
    assert s.history.closes('SPY') == CLOSES and s.history.closes('SPY') == CLOSES
    assert s.asked == [('SPY', HISTORY_DAYS)]
    s.history = PriceHistory(s, s.store, lambda: None, now=lambda: s.time)
    assert s.history.closes('SPY') == CLOSES and len(s.asked) == 1
    s.time = at(WED, 17)
    assert s.history.closes('SPY')[-1] == (WED, 999.0) and len(s.asked) == 2


def test_saved_prices_are_used_while_robinhood_is_unreachable(tmp_path):
    s = Source(tmp_path)
    s.history.closes('SPY')
    s.time, s.error = at(THU, 12), ConnectionError('down')
    assert s.history.closes('SPY') == CLOSES and s.history.closes('SPY') == CLOSES
    assert len(s.asked) == 2  # not again at every page view
    s.time, s.error, s.problem = s.time + RETRY, None, 'Not authenticated'
    assert s.history.closes('SPY') == CLOSES and len(s.asked) == 2
    s.time, s.problem = s.time + RETRY, None
    s.bars.append((WED, 507.0))
    assert s.history.closes('SPY')[-1] == (WED, 507.0)


# ---------------- the endpoints ----------------
def test_page_data(load_app, monkeypatch):
    m, c, _ = load_app()
    now = m.MarketClock.now()
    m.PAPER.start(1_000, now)
    for days, equity in ((5, 1_000), (4, 1_020)):
        m.STORE.record_equity(now - dt.timedelta(days=days), equity, equity)
    m.STORE.record_trade(now - dt.timedelta(days=20), 'QQQ', 'BUY', 5, 100)
    m.STORE.record_trade(now - dt.timedelta(days=2), 'QQQ', 'SELL', 5, 104, pnl=20.0)
    m.STORE.record_trade(now - dt.timedelta(days=1), 'SPY', 'BUY', 1, 500)

    data = c.get('/api/performance?days=7').get_json()
    assert data['closed_total'] == 1 and list(data['opened']) == ['SPY']
    assert data['closed_trades'][0]['held_seconds'] == 18 * 86400  # bought before the period shown

    unavailable = c.get('/api/performance/benchmark').get_json()
    assert unavailable['comparison'] is None and 'Robinhood' in unavailable['message']
    day = now.date()
    closes = [(day - dt.timedelta(days=i), 500.0 + (6 - i)) for i in (6, 5, 4)]
    monkeypatch.setattr(m.SERVICES.price_history, 'closes', lambda symbol, holidays: closes)
    comparison = c.get('/api/performance/benchmark').get_json()['comparison']
    assert comparison['bot_return'] == pytest.approx(0.02)
    assert comparison['benchmark_return'] == pytest.approx(2 / 500)
    assert c.get('/api/performance/benchmark?days=99999999999').status_code == 200
