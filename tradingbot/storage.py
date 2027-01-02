"""
SQLite storage for everything that should survive a restart:

- trades:  every bot decision that became an order (paper or live), with the reason
- equity:  portfolio value over time (for the performance page)
- prices:  recent prices per symbol (so the SMA warms up instantly after a restart)
- events:  settings changes, what the bot was told to do and the orders it sent (the audit trail)
- backtest_runs: every automatic strategy test, newest KEEP_BACKTESTS kept
- paper_days: what each daily paper decision was based on, to replay it later (paper_check.py)
- comparisons: strategies followed side by side on pretend money (comparison.py)
- kv:      small JSON blobs, e.g. the paper portfolio

One file, no server. Safe to share between the bot thread and web requests.
"""

import datetime as dt
import json
import os
import sqlite3
import threading
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        TEXT NOT NULL,          -- ISO timestamp with timezone
    symbol    TEXT NOT NULL,
    side      TEXT NOT NULL,          -- BUY / SELL
    shares    REAL NOT NULL,
    price     REAL NOT NULL,
    reason    TEXT,
    mode      TEXT NOT NULL,          -- PAPER / LIVE
    pnl       REAL,                   -- realized P/L for sells
    avg_cost  REAL                    -- average cost of the shares sold
);
CREATE INDEX IF NOT EXISTS trades_ts ON trades (ts);
CREATE INDEX IF NOT EXISTS trades_symbol ON trades (symbol, ts);

CREATE TABLE IF NOT EXISTS equity (
    ts      TEXT PRIMARY KEY,
    equity  REAL NOT NULL,
    cash    REAL NOT NULL,
    mode    TEXT NOT NULL
);

-- Apart from `equity`, whose key is the time alone: a real-account row would replace a paper one
CREATE TABLE IF NOT EXISTS equity_live (
    ts      TEXT PRIMARY KEY,
    equity  REAL NOT NULL,
    cash    REAL NOT NULL,
    mode    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL,
    kind    TEXT NOT NULL,          -- see KINDS in tradingbot/activity.py
    detail  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prices (
    ts      TEXT NOT NULL,
    symbol  TEXT NOT NULL,
    price   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS prices_symbol ON prices (symbol, ts);

CREATE TABLE IF NOT EXISTS backtest_runs (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       TEXT NOT NULL,
    payload  TEXT NOT NULL           -- JSON from tradingbot/autotest.py
);

CREATE TABLE IF NOT EXISTS paper_days (
    day      TEXT PRIMARY KEY,       -- Eastern date
    payload  TEXT NOT NULL           -- JSON from tradingbot/paper_check.py
);

CREATE TABLE IF NOT EXISTS comparisons (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL,
    setup   TEXT NOT NULL,          -- JSON fixed at the start, never changed
    result  TEXT                    -- JSON from tradingbot/comparison.py, calculated again every day
);

CREATE TABLE IF NOT EXISTS kv (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);
"""


KEEP_BACKTESTS = 250  # about a year of trading days
PAPER_DAY_KEY = 'day:PAPER'


def _equity_table(mode):
    return 'equity_live' if mode == 'LIVE' else 'equity'


def _iso(moment):
    if moment.tzinfo is None:
        raise ValueError('Storage needs timezone-aware datetimes')
    return moment.isoformat(timespec='seconds')


class Store:
    def __init__(self, path):
        self.path = path
        folder = os.path.dirname(os.path.abspath(path))
        os.makedirs(folder, exist_ok=True)
        self._lock = threading.RLock()  # re-entrant, so writes can join an open transaction
        self._depth = 0  # how many transaction() blocks are open
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute('PRAGMA journal_mode=WAL')
            self._db.executescript(SCHEMA)
            self._db.commit()
        self._last_equity_ts = {}  # mode -> time of its last snapshot

    @classmethod
    def next_to(cls, settings_file):
        folder = os.path.dirname(os.path.abspath(settings_file))
        return cls(os.getenv('DB_FILE', os.path.join(folder, 'bot_data.sqlite3')))

    @contextmanager
    def transaction(self):
        """
        Save every write made inside the block together, or none of them if it raises or the
        program dies. Blocks may be nested: only the outermost one saves. Other threads wait for
        it to end, so never make a network call or wait for another lock inside.
        """
        with self._lock:
            self._depth += 1
            try:
                yield
                if self._depth == 1:
                    self._db.commit()
            except BaseException:
                if self._depth == 1:
                    self._db.rollback()
                raise
            finally:
                self._depth -= 1

    def _write(self, sql, params=()):
        with self.transaction():
            return self._db.execute(sql, params).lastrowid

    def _read(self, sql, params=()):
        with self._lock:
            return [dict(row) for row in self._db.execute(sql, params).fetchall()]

    # ---------------- trades ----------------
    def record_trade(self, moment, symbol, side, shares, price, reason='', mode='PAPER', pnl=None, avg_cost=None):
        return self._write(
            'INSERT INTO trades (ts, symbol, side, shares, price, reason, mode, pnl, avg_cost) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (_iso(moment), symbol, side, float(shares), float(price), reason, mode, pnl, avg_cost),
        )

    def trades(self, limit=500, symbol=None, side=None, mode=None, since=None):
        """Newest first."""
        sql, params = 'SELECT * FROM trades WHERE 1=1', []
        if symbol:
            sql += ' AND symbol = ?'
            params.append(symbol.upper())
        if side:
            sql += ' AND side = ?'
            params.append(side.upper())
        if mode:
            sql += ' AND mode = ?'
            params.append(mode.upper())
        if since:
            sql += ' AND ts >= ?'
            params.append(_iso(since))
        sql += ' ORDER BY ts DESC, id DESC LIMIT ?'
        params.append(int(limit))
        return self._read(sql, params)

    # ---------------- equity ----------------
    def record_equity(self, moment, equity, cash, mode='PAPER', min_interval_seconds=60):
        """Store a snapshot, at most one per `min_interval_seconds`."""
        last = self._last_equity_ts.get(mode)
        if last and (moment - last).total_seconds() < min_interval_seconds:
            return False
        self._write(
            f'INSERT OR REPLACE INTO {_equity_table(mode)} (ts, equity, cash, mode) VALUES (?, ?, ?, ?)',
            (_iso(moment), float(equity), float(cash), mode),
        )
        self._last_equity_ts[mode] = moment
        return True

    def equity_curve(self, mode='PAPER', since=None):
        """Oldest first."""
        sql, params = f'SELECT ts, equity, cash FROM {_equity_table(mode)} WHERE mode = ?', [mode]
        if since:
            sql += ' AND ts >= ?'
            params.append(_iso(since))
        return self._read(sql + ' ORDER BY ts', params)

    # ---------------- events ----------------
    def record_event(self, moment, kind, detail=''):
        self._write('INSERT INTO events (ts, kind, detail) VALUES (?, ?, ?)', (_iso(moment), kind, detail))

    def events(self, limit=100, kinds=None, before_id=None):
        """Newest first. kinds: only these; before_id: only events older than that one."""
        sql, params = 'SELECT id, ts, kind, detail FROM events WHERE 1=1', []
        if kinds is not None:
            sql += f' AND kind IN ({", ".join("?" * len(kinds))})'
            params += kinds
        if before_id is not None:
            sql += ' AND id < ?'
            params.append(int(before_id))
        return self._read(sql + ' ORDER BY id DESC LIMIT ?', [*params, int(limit)])

    # ---------------- prices ----------------
    def record_price(self, moment, symbol, price):
        self._write('INSERT INTO prices (ts, symbol, price) VALUES (?, ?, ?)', (_iso(moment), symbol, float(price)))

    def recent_prices(self, symbol, count, max_age_minutes, now):
        """
        Up to `count` most recent prices (oldest first), but only if the newest one is
        less than `max_age_minutes` old. Stale history would mix in old sessions.
        """
        rows = self._read(
            'SELECT ts, price FROM prices WHERE symbol = ? ORDER BY ts DESC LIMIT ?', (symbol, int(count))
        )
        if not rows:
            return []
        newest = dt.datetime.fromisoformat(rows[0]['ts'])
        if (now - newest).total_seconds() > max_age_minutes * 60:
            return []
        return [r['price'] for r in reversed(rows)]

    def last_prices(self, symbols):
        """{symbol: most recent saved price} for the given symbols (missing ones left out)."""
        out = {}
        for symbol in symbols:
            rows = self._read('SELECT price FROM prices WHERE symbol = ? ORDER BY ts DESC LIMIT 1', (symbol,))
            if rows:
                out[symbol] = rows[0]['price']
        return out

    def newest_price(self, symbol):
        """{ts, price} the bot saw last, or None."""
        rows = self._read('SELECT ts, price FROM prices WHERE symbol = ? ORDER BY ts DESC LIMIT 1', (symbol,))
        return dict(rows[0]) if rows else None

    def prune_prices(self, older_than):
        self._write('DELETE FROM prices WHERE ts < ?', (_iso(older_than),))

    # ---------------- backtests ----------------
    def record_backtest(self, moment, run):
        """Save one strategy test (a JSON-ready dict) and drop the oldest ones. Returns its id."""
        run_id = self._write('INSERT INTO backtest_runs (ts, payload) VALUES (?, ?)', (_iso(moment), json.dumps(run)))
        self._write('DELETE FROM backtest_runs WHERE id <= ?', (run_id - KEEP_BACKTESTS,))
        return run_id

    def mark_backtest_applied(self, run_id, moment, automatic):
        """Note on a saved run that its recommendation went into the settings, when, and who did it."""
        run = self.backtest(run_id)
        run['applied'] = {'at': _iso(moment), 'automatic': automatic}
        self._write('UPDATE backtest_runs SET payload = ? WHERE id = ?', (json.dumps(run), int(run_id)))

    def _backtests(self, where, params):
        rows = self._read(f'SELECT id, ts, payload FROM backtest_runs {where}', params)
        return [{**json.loads(row['payload']), 'id': row['id'], 'ts': row['ts']} for row in rows]

    def latest_backtest(self):
        """The newest strategy test, or None."""
        runs = self._backtests('ORDER BY id DESC LIMIT 1', ())
        return runs[0] if runs else None

    def backtest(self, run_id):
        runs = self._backtests('WHERE id = ?', (int(run_id),))
        return runs[0] if runs else None

    def backtest_history(self, limit=30):
        """Newest first, without the per-day details."""
        out = []
        for run in self._backtests('ORDER BY id DESC LIMIT ?', (int(limit),)):
            tested = (run.get('tested') or {}).get('stats') or {}
            out.append(
                {
                    'id': run['id'],
                    'ts': run['ts'],
                    'tested_through': run.get('tested_through'),
                    'verdict': run['verdict'],
                    'summary': run['summary'],
                    'annual_return': tested.get('annual_return'),
                    'max_drawdown': tested.get('max_drawdown'),
                    'applied': run.get('applied'),
                }
            )
        return out

    # ---------------- days of the paper run ----------------
    def record_paper_day(self, day, record):
        """Save what the paper decision of `day` (a date) was based on. The first record of a day stays."""
        self._write(
            'INSERT OR IGNORE INTO paper_days (day, payload) VALUES (?, ?)', (day.isoformat(), json.dumps(record))
        )

    def paper_days(self):
        """[(date, record)], oldest first."""
        rows = self._read('SELECT day, payload FROM paper_days ORDER BY day')
        return [(dt.date.fromisoformat(row['day']), json.loads(row['payload'])) for row in rows]

    # ---------------- strategies side by side ----------------
    def record_comparison(self, moment, setup):
        """Save a new comparison (comparison.freeze())."""
        self._write('INSERT INTO comparisons (ts, setup) VALUES (?, ?)', (_iso(moment), json.dumps(setup)))

    def save_comparison_result(self, comparison_id, result):
        self._write('UPDATE comparisons SET result = ? WHERE id = ?', (json.dumps(result), comparison_id))

    def comparisons(self, limit=20):
        """[{'id', 'ts', 'setup', 'result'}], newest first. `result` is None before the first day."""
        rows = self._read('SELECT * FROM comparisons ORDER BY id DESC LIMIT ?', (limit,))
        return [
            {**dict(row), 'setup': json.loads(row['setup']), 'result': json.loads(row['result'] or 'null')}
            for row in rows
        ]

    # ---------------- key/value ----------------
    def get_json(self, key, default=None):
        rows = self._read('SELECT value FROM kv WHERE key = ?', (key,))
        return json.loads(rows[0]['value']) if rows else default

    def set_json(self, key, value):
        self._write('INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)', (key, json.dumps(value)))

    def reset_paper_history(self):
        """Wipe paper trades and paper equity (used when the paper portfolio is reset)."""
        with self.transaction():
            self._db.execute("DELETE FROM trades WHERE mode = 'PAPER'")
            self._db.execute("DELETE FROM equity WHERE mode = 'PAPER'")
            self._db.execute('DELETE FROM paper_days')
            self._db.execute('DELETE FROM kv WHERE key = ?', (PAPER_DAY_KEY,))  # its loss limit baseline
        self._last_equity_ts.pop('PAPER', None)

    def close(self):
        with self._lock:
            self._db.close()
