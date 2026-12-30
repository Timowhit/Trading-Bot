import datetime as dt
import json
import math
import random

import pytest
from test_swing import make_runner

from tradingbot import backtest
from tradingbot.backtest import DEFAULTS, format_report, load_csv, run_backtest
from tradingbot.market_clock import ET, MarketClock
from tradingbot.settings import default_settings


def wave_bars(symbol='TEST', n=400, base=100.0, amp=3.0):
    start = dt.datetime(2026, 11, 30, 9, 30, tzinfo=ET)
    return [(start + dt.timedelta(minutes=i), symbol, base + amp * math.sin(i / 6)) for i in range(n)]


def test_backtest_trades_a_mean_reverting_series():
    result = run_backtest(wave_bars(), {'trading_buffer': 0.01, 'sma_window': 12})
    assert result['round_trips'] > 0
    assert result['trades'] >= result['round_trips']
    assert 0 <= result['max_drawdown'] < 1
    assert result['final_equity'] > 0
    assert 'Strategy return' in format_report(result)


def test_backtest_flat_series_makes_no_trades():
    start = dt.datetime(2026, 11, 30, 9, 30, tzinfo=ET)
    bars = [(start + dt.timedelta(minutes=i), 'FLAT', 50.0) for i in range(100)]
    result = run_backtest(bars)
    assert result['trades'] == 0
    assert result['final_equity'] == 10_000


def test_stop_loss_limits_damage_on_a_crash():
    start = dt.datetime(2026, 11, 30, 9, 30, tzinfo=ET)
    prices = [100.0] * 12 + [97.0] + [97.0 - i for i in range(1, 40)]
    bars = [(start + dt.timedelta(minutes=i), 'CRASH', p) for i, p in enumerate(prices)]
    no_stop = run_backtest(bars, {'trading_buffer': 0.02, 'stop_loss_pct': 0, 'max_daily_loss_pct': 0})
    with_stop = run_backtest(bars, {'trading_buffer': 0.02, 'stop_loss_pct': 0.05, 'max_daily_loss_pct': 0})
    assert with_stop['final_equity'] > no_stop['final_equity']


def test_load_csv(tmp_path):
    path = tmp_path / 'p.csv'
    path.write_text('timestamp,symbol,close\n2026-11-30T09:30:00-05:00,qqq,500\n')
    assert load_csv(path) == [
        (dt.datetime(2026, 11, 30, 9, 30, tzinfo=dt.timezone(dt.timedelta(hours=-5))), 'QQQ', 500.0)
    ]


# ---------------- the bot's own rules (CLD-005, QA-008) ----------------

MONDAY = dt.datetime(2026, 11, 30, 10, 0, tzinfo=ET)
# Sizes and windows small enough to work the numbers out by hand; every guard off unless a test turns it on
PLAIN = {
    'sma_window': 3,
    'trading_buffer': 0.01,
    'max_cash_per_stock': 0.5,
    'stop_loss_pct': 0,
    'max_daily_loss_pct': 0,
    'pdt_guard': False,
    'max_invested_pct': 1,
    'max_similar_pct': 1,
    'spread_pct': 0,
}
ROUND_TRIP = [100, 100, 100, 95, 105]  # fills the window, dips (buy), recovers (sell)
COOL_DOWN = [105, 104, 103, 102, 101]  # back to 100 too gently to signal anything


def minutes(prices, start=MONDAY, symbol='X'):
    return [(start + dt.timedelta(minutes=i), symbol, p) for i, p in enumerate(prices)]


def sides(result):
    return [(t['side'], t['time'][:10]) for t in result['trade_list']]


def test_starts_from_the_same_limits_as_the_bot():
    bot = default_settings()
    assert {k: v for k, v in DEFAULTS.items() if k != 'spread_pct'} == {k: bot[k] for k in DEFAULTS if k in bot}
    assert DEFAULTS['stop_loss_pct'] == DEFAULTS['max_daily_loss_pct'] == 0.05
    assert DEFAULTS['pdt_guard'] is True


def test_daily_loss_limit_halts_for_good_not_just_for_the_day():
    tuesday = MONDAY + dt.timedelta(days=1)
    bars = minutes([100, 100, 100, 95, 80, 79]) + minutes([80, 80, 80, 70, 90], tuesday)
    result = run_backtest(bars, {**PLAIN, 'max_daily_loss_pct': 0.05})
    assert sides(result) == [('BUY', '2026-11-30')]  # nothing sold in the halt, nothing traded on Tuesday
    assert result['halted']['at'] == (MONDAY + dt.timedelta(minutes=4)).isoformat()
    assert 'Daily loss limit' in result['halted']['reason']
    # The bot stops but still owns the shares, so the result keeps following their price
    held = result['open_positions']['X']
    cash = 10_000 - held * result['trade_list'][0]['price']
    assert result['final_equity'] == pytest.approx(cash + held * 90)
    assert 'Halted' in format_report(result) and '2026-11-30' in format_report(result)

    assert len(run_backtest(bars, PLAIN)['trade_list']) > 1  # the limit is what stopped it
    assert run_backtest(bars, PLAIN)['halted'] is None


def test_loss_limit_sees_every_price_of_a_check_at_once():
    """One symbol falls as another rises by as much: the account never lost anything."""
    a = minutes([100, 100, 100, 95, 95, 75], symbol='A')
    b = minutes([100, 100, 100, 95, 95, 135], symbol='B')
    result = run_backtest(a + b, {**PLAIN, 'max_daily_loss_pct': 0.05})
    assert result['halted'] is None


def test_day_trade_guard_holds_the_fourth_sale_until_the_next_day():
    tuesday = MONDAY + dt.timedelta(days=1)
    bars = [
        bar for i in range(4) for bar in minutes(ROUND_TRIP + COOL_DOWN, MONDAY + dt.timedelta(minutes=10 * i))
    ] + minutes([100, 100, 100, 105], tuesday)
    on = run_backtest(bars, {**PLAIN, 'pdt_guard': True})
    assert sides(on) == [('BUY', '2026-11-30'), ('SELL', '2026-11-30')] * 3 + [
        ('BUY', '2026-11-30'),
        ('SELL', '2026-12-01'),
    ]
    assert on['day_trades_blocked'] == 1
    assert 'Day trades blocked' in format_report(on)

    off = run_backtest(bars, PLAIN)
    assert sides(off) == [('BUY', '2026-11-30'), ('SELL', '2026-11-30')] * 4
    # The rule only covers accounts under $25,000
    assert sides(run_backtest(bars, {**PLAIN, 'pdt_guard': True}, starting_cash=50_000)) == sides(off)


def test_day_trade_guard_blocks_a_stop_loss_too():
    """As in the bot: the loss runs until the next day, and the result has to show it."""
    trips = [bar for i in range(3) for bar in minutes(ROUND_TRIP + COOL_DOWN, MONDAY + dt.timedelta(minutes=10 * i))]
    crash = minutes([100, 100, 100, 95, 80], MONDAY + dt.timedelta(minutes=30))
    settings = {**PLAIN, 'pdt_guard': True, 'stop_loss_pct': 0.05}
    result = run_backtest(trips + crash, settings)
    assert result['open_positions'] and result['day_trades_blocked'] == 1


def test_spread_is_paid_on_both_sides():
    free = run_backtest(minutes(ROUND_TRIP), PLAIN)
    paid = run_backtest(minutes(ROUND_TRIP), {**PLAIN, 'spread_pct': 0.01})
    buy, sell = paid['trade_list']
    assert (buy['price'], sell['price']) == (pytest.approx(95.09 * 1.005), pytest.approx(104.89 * 0.995))
    assert paid['final_equity'] == pytest.approx(10_000 + buy['shares'] * (sell['price'] - buy['price']), abs=0.01)
    assert paid['final_equity'] < free['final_equity']
    assert sell['pnl'] == pytest.approx(paid['final_equity'] - 10_000, abs=0.01)
    assert DEFAULTS['spread_pct'] > 0


@pytest.mark.parametrize('spread', [-0.01, 1, float('nan')])
def test_impossible_spread_is_refused(spread):
    with pytest.raises(ValueError, match='spread_pct'):
        run_backtest(minutes(ROUND_TRIP), {'spread_pct': spread})


def test_spread_never_spends_cash_the_account_does_not_have():
    result = run_backtest(minutes([100, 100, 100, 95]), {**PLAIN, 'max_cash_per_stock': 1, 'spread_pct': 0.02}, 95.09)
    assert result['trades'] == 0 and result['final_equity'] == 95.09


@pytest.mark.parametrize('bad', [0, -5, float('nan'), float('inf')])
def test_bad_prices_are_ignored(bad):
    """The bot skips a missing quote; it must not move an average, trip a halt or be traded on."""
    clean = minutes(ROUND_TRIP)
    dirty = clean + [(MONDAY + dt.timedelta(minutes=m, seconds=30), 'X', bad) for m in (-1, 2, 3)]
    settings = {**PLAIN, 'max_daily_loss_pct': 0.05, 'stop_loss_pct': 0.05}
    expected, result = run_backtest(clean, settings), run_backtest(dirty, settings)
    assert result.pop('skipped_prices') == 3 and expected.pop('skipped_prices') == 0
    assert result == expected
    with pytest.raises(ValueError, match='No price data'):
        run_backtest(minutes([bad] * 5), settings)


def test_later_prices_never_change_earlier_trades():
    bars = wave_bars()
    whole, part = run_backtest(bars)['trade_list'], run_backtest(bars[:250])['trade_list']
    assert part and whole[: len(part)] == part


def rough_prices(seed, symbols=('A', 'B', 'C'), days=8, checks=60):
    """Random intraday checks across several trading days: every symbol priced at each check."""
    rng = random.Random(seed)
    price = dict.fromkeys(symbols, 100.0)
    steps = []
    for day in MarketClock().trading_days_back(dt.date(2026, 12, 11), days)[::-1]:
        for i in range(checks):
            for s in symbols:
                price[s] = round(price[s] * (1 + rng.gauss(-0.0005, 0.008)), 2)
            steps.append((dt.datetime.combine(day, dt.time(10, 0), ET) + dt.timedelta(minutes=5 * i), dict(price)))
    return steps


def play_bot(tmp_path, monkeypatch, steps, settings, cash, daily=False, waits=False):
    """
    Run the real bot loop over `steps` on a fake broker. Returns (journal, settings afterwards).
    daily: there is one step a day, and the broker offers the earlier ones as daily closes.
    waits: a step lasts until the bot waits, however long it does (it decides once a day by itself).
    """
    position = {'step': 0}

    class ReplayClock(MarketClock):
        def status(self, moment=None):
            return super().status(steps[position['step']][0])

    class Broker:
        def account(self):
            return {'cash': cash, 'equity': runner.paper.equity(steps[position['step']][1]) if started() else cash}

        def latest_prices(self, symbols):
            return dict(steps[position['step']][1])

        def holdings(self, symbols):
            return dict.fromkeys(symbols, 0)

        def daily_bars(self, symbol, days):
            if not daily:
                raise ConnectionError('no history')
            return [(ts.date(), prices[symbol]) for ts, prices in steps[: position['step'] + 1]]

    def started():
        return runner.paper.initialized

    def next_step(seconds):
        position['step'] += 1
        if position['step'] >= len(steps) - 1:
            runner.stop_event.set()

    saved = {**settings, 'stocks': list(steps[0][1]), 'check_interval': 1, 'paper_starting_cash': cash}
    runner = make_runner(tmp_path, Broker(), saved)
    runner.sleep = next_step
    if waits:
        runner._wait = lambda seconds, step=1: next_step(seconds)
    runner.clock_factory = lambda settings: ReplayClock()
    monkeypatch.setattr(MarketClock, 'now', staticmethod(lambda: steps[position['step']][0]))
    runner.set(running=True)
    runner.run()
    return runner.store.trades(limit=10_000), runner.settings.load()


def test_backtest_makes_exactly_the_trades_the_bot_makes(tmp_path, monkeypatch):
    """The real loop and the backtest, over the same prices, until every rule has had its say."""
    settings = {'trading_buffer': 0.01, 'max_cash_per_stock': 0.5, 'max_daily_loss_pct': 0.04}
    seen = {'halted': 0, 'blocked': 0, 'stop_loss': 0, 'finished': 0}
    for seed in range(6):
        steps = rough_prices(seed)
        folder = tmp_path / str(seed)
        folder.mkdir()
        journal, after = play_bot(folder, monkeypatch, steps, settings, 10_000.0)
        bars = [(ts, s, p) for ts, prices in steps[:-1] for s, p in prices.items()]
        # The paper portfolio fills at the limit price; the spread is the backtest's own extra cost
        result = run_backtest(bars, {**settings, 'spread_pct': 0}, 10_000.0)

        def key(trade, time):
            return dt.datetime.fromisoformat(trade[time]), *(trade[k] for k in ('symbol', 'side', 'shares', 'price'))

        live = sorted(key(t, 'ts') for t in journal)
        assert live == sorted(key(t, 'time') for t in result['trade_list']), seed
        assert bool(after.get('trading_halted')) == bool(result['halted']), seed
        seen['halted'] += bool(result['halted'])
        seen['finished'] += not result['halted']
        seen['blocked'] += result['day_trades_blocked']
        seen['stop_loss'] += sum(t['reason'].startswith('Stop-loss') for t in result['trade_list'])
    assert all(seen.values()), seen  # each rule was really exercised


def related_prices(seed, days=260):
    """One check a day: A and B follow the same market closely, C goes its own way."""
    rng = random.Random(seed)
    price = dict.fromkeys('ABC', 100.0)
    steps = []
    for day in MarketClock().trading_days_back(dt.date(2026, 12, 11), days)[::-1]:
        market = rng.gauss(0, 0.015)
        moves = {'A': market, 'B': market + rng.gauss(0, 0.004), 'C': rng.gauss(0, 0.015)}
        price = {s: round(p * (1 + moves[s]), 2) for s, p in price.items()}
        steps.append((dt.datetime.combine(day, dt.time(12, 0), ET), price))  # open on half days too
    return steps


def test_backtest_and_bot_apply_the_investment_limits_alike(tmp_path, monkeypatch):
    """Same trades day by day, with a limit on each buy so large that only the new limits hold it back."""
    settings = {'sma_window': 5, 'trading_buffer': 0.01, 'max_cash_per_stock': 0.45, 'max_daily_loss_pct': 0}
    smaller = 0
    for seed in range(4):
        steps = related_prices(seed)
        folder = tmp_path / str(seed)
        folder.mkdir()
        # These prices fall over 20%, where only the bot pauses new buys (docs/architecture/trading-engine.md)
        saved = {**settings, 'preferences': {'max_drawdown_pct': 0.9}}
        journal, _ = play_bot(folder, monkeypatch, steps, saved, 10_000.0, daily=True)
        bars = [(ts, s, p) for ts, prices in steps[:-1] for s, p in prices.items()]
        limited = run_backtest(bars, {**settings, 'spread_pct': 0}, 10_000.0)['trade_list']
        free = run_backtest(bars, {**settings, 'spread_pct': 0, 'max_invested_pct': 1, 'max_similar_pct': 1}, 10_000.0)
        columns = ('symbol', 'side', 'shares', 'price')
        assert [tuple(t[k] for k in columns) for t in reversed(journal)] == [
            tuple(t[k] for k in columns) for t in limited
        ], seed
        smaller += limited != free['trade_list']
    assert smaller == 4  # the limits were really exercised


@pytest.mark.parametrize('strategy', ['mid_term', 'long_term', 'buy_hold'])
def test_backtest_and_bot_trade_the_long_styles_alike(tmp_path, monkeypatch, strategy):
    """The real loop and the backtest over the same daily prices, with a stop-loss that sells too."""
    settings = {'strategy': strategy, 'mid_term_days': 40, 'long_term_days': 190, 'stop_loss_pct': 0.1}
    settings = {**settings, 'max_daily_loss_pct': 0}
    clock, before_close = MarketClock(), dt.timedelta(minutes=10)  # inside the 15 minutes the bot decides in
    steps = [(clock.session(ts.date())[1] - before_close, prices) for ts, prices in related_prices(3, days=420)]
    saved = {**settings, 'timeframe': 'swing'}
    journal, _ = play_bot(tmp_path, monkeypatch, steps, saved, 10_000.0, daily=True, waits=True)
    bars = [(ts, s, p) for ts, prices in steps[:-1] for s, p in prices.items()]
    replayed = run_backtest(bars, {**settings, 'spread_pct': 0}, 10_000.0)['trade_list']
    columns = ('symbol', 'side', 'shares', 'price')
    assert [tuple(t[k] for k in columns) for t in reversed(journal)] == [tuple(t[k] for k in columns) for t in replayed]
    assert {t['side'] for t in replayed} == {'BUY', 'SELL'}


def test_backtest_and_bot_keep_the_same_core(tmp_path, monkeypatch):
    """Partial sales, buying back, and a stop-loss that sells the core too, day by day."""
    settings = {
        'strategy': 'core_trend',
        'core_pct': 0.5,
        'trend_slow': 30,
        'trend_buffer': 0.02,
        'trend_rebound': 0.05,
    }
    settings = {**settings, 'stop_loss_pct': 0.12, 'max_daily_loss_pct': 0}
    clock, before_close = MarketClock(), dt.timedelta(minutes=10)
    kept = bought_back = stopped = 0
    for seed in range(3):
        steps = [(clock.session(ts.date())[1] - before_close, prices) for ts, prices in related_prices(seed, days=300)]
        folder = tmp_path / str(seed)
        folder.mkdir()
        saved = {**settings, 'timeframe': 'swing', 'preferences': {'max_drawdown_pct': 0.9}}
        journal, _ = play_bot(folder, monkeypatch, steps, saved, 10_000.0, daily=True, waits=True)
        bars = [(ts, s, p) for ts, prices in steps[:-1] for s, p in prices.items()]
        replayed = run_backtest(bars, {**settings, 'spread_pct': 0}, 10_000.0)['trade_list']
        columns = ('symbol', 'side', 'shares', 'price')
        assert [tuple(t[k] for k in columns) for t in reversed(journal)] == [
            tuple(t[k] for k in columns) for t in replayed
        ], seed
        held = dict.fromkeys('ABC', 0)
        for trade in replayed:
            bought_back += trade['side'] == 'BUY' and held[trade['symbol']] > 0
            held[trade['symbol']] += trade['shares'] * (1 if trade['side'] == 'BUY' else -1)
            kept += trade['side'] == 'SELL' and held[trade['symbol']] > 0
            if trade['reason'].startswith('Stop-loss'):
                stopped += 1
                assert held[trade['symbol']] == 0
    assert kept and bought_back and stopped  # each was really exercised


def test_cli_reads_the_owners_limits_and_switches(tmp_path, capsys):
    csv = tmp_path / 'p.csv'
    csv.write_text(
        'timestamp,symbol,price\n' + ''.join(f'{t.isoformat()},{s},{p}\n' for t, s, p in minutes(ROUND_TRIP))
    )
    saved = tmp_path / 'bot_settings.json'
    saved.write_text(json.dumps({'pdt_guard': False, 'stop_loss_pct': 0.07, 'stocks': ['X']}))
    base = ['--csv', str(csv), '--json']

    def used(*extra):
        backtest.main([*base, *extra])
        return json.loads(capsys.readouterr().out)['settings']

    assert used()['stop_loss_pct'] == 0.05 and used()['pdt_guard'] is True
    assert used('--settings', str(saved))['stop_loss_pct'] == 0.07
    assert used('--settings', str(saved))['pdt_guard'] is False
    assert used('--set', 'pdt_guard=false')['pdt_guard'] is False
    assert used('--set', 'rsi_buy_below=25.5')['rsi_buy_below'] == 25.5
    for bad in ('pdt_guard=maybe', 'stop_loss_pct=lots'):
        with pytest.raises(SystemExit):
            backtest.main([*base, '--set', bad])
