"""
SQLite storage for everything that should survive a restart:

- trades:  every bot decision that became an order (paper or live), with the reason
- equity:  portfolio value over time (for the performance page)
- prices:  recent prices per symbol (so the SMA warms up instantly after a restart)
- kv:      small JSON blobs, e.g. the paper portfolio

One file, no server. Safe to share between the bot thread and web requests.
"""

import datetime as dt
import json
import os
import sqlite3
import threading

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

CREATE TABLE IF NOT EXISTS prices (
    ts      TEXT NOT NULL,
    symbol  TEXT NOT NULL,
    price   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS prices_symbol ON prices (symbol, ts);

CREATE TABLE IF NOT EXISTS kv (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);
"""


def _iso(moment):
    if moment.tzinfo is None:
        raise ValueError("Storage needs timezone-aware datetimes")
    return moment.isoformat(timespec='seconds')


class Store:
    def __init__(self, path):
        self.path = path
        folder = os.path.dirname(os.path.abspath(path))
        os.makedirs(folder, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(SCHEMA)
            self._db.commit()
        self._last_equity_ts = None

    @classmethod
    def next_to(cls, settings_file):
        folder = os.path.dirname(os.path.abspath(settings_file))
        return cls(os.getenv('DB_FILE', os.path.join(folder, 'bot_data.sqlite3')))

    def _write(self, sql, params=()):
        with self._lock:
            cur = self._db.execute(sql, params)
            self._db.commit()
            return cur.lastrowid

    def _read(self, sql, params=()):
        with self._lock:
            return [dict(row) for row in self._db.execute(sql, params).fetchall()]

    # ---------------- trades ----------------
    def record_trade(self, moment, symbol, side, shares, price, reason='', mode='PAPER',
                     pnl=None, avg_cost=None):
        return self._write(
            "INSERT INTO trades (ts, symbol, side, shares, price, reason, mode, pnl, avg_cost) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (_iso(moment), symbol, side, float(shares), float(price), reason, mode, pnl, avg_cost))

    def trades(self, limit=500, symbol=None, side=None, mode=None, since=None):
        """Newest first."""
        sql, params = "SELECT * FROM trades WHERE 1=1", []
        if symbol:
            sql += " AND symbol = ?"
            params.append(symbol.upper())
        if side:
            sql += " AND side = ?"
            params.append(side.upper())
        if mode:
            sql += " AND mode = ?"
            params.append(mode.upper())
        if since:
            sql += " AND ts >= ?"
            params.append(_iso(since))
        sql += " ORDER BY ts DESC, id DESC LIMIT ?"
        params.append(int(limit))
        return self._read(sql, params)

    # ---------------- equity ----------------
    def record_equity(self, moment, equity, cash, mode='PAPER', min_interval_seconds=60):
        """Store a snapshot, at most one per `min_interval_seconds`."""
        if self._last_equity_ts and (moment - self._last_equity_ts).total_seconds() < min_interval_seconds:
            return False
        self._write("INSERT OR REPLACE INTO equity (ts, equity, cash, mode) VALUES (?, ?, ?, ?)",
                    (_iso(moment), float(equity), float(cash), mode))
        self._last_equity_ts = moment
        return True

    def equity_curve(self, mode='PAPER', since=None):
        """Oldest first."""
        sql, params = "SELECT ts, equity, cash FROM equity WHERE mode = ?", [mode]
        if since:
            sql += " AND ts >= ?"
            params.append(_iso(since))
        return self._read(sql + " ORDER BY ts", params)

    # ---------------- prices ----------------
    def record_price(self, moment, symbol, price):
        self._write("INSERT INTO prices (ts, symbol, price) VALUES (?, ?, ?)",
                    (_iso(moment), symbol, float(price)))

    def recent_prices(self, symbol, count, max_age_minutes, now):
        """
        Up to `count` most recent prices (oldest first), but only if the newest one is
        less than `max_age_minutes` old. Stale history would mix in old sessions.
        """
        rows = self._read("SELECT ts, price FROM prices WHERE symbol = ? ORDER BY ts DESC LIMIT ?",
                          (symbol, int(count)))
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
            rows = self._read("SELECT price FROM prices WHERE symbol = ? ORDER BY ts DESC LIMIT 1", (symbol,))
            if rows:
                out[symbol] = rows[0]['price']
        return out

    def prune_prices(self, older_than):
        self._write("DELETE FROM prices WHERE ts < ?", (_iso(older_than),))

    # ---------------- key/value ----------------
    def get_json(self, key, default=None):
        rows = self._read("SELECT value FROM kv WHERE key = ?", (key,))
        return json.loads(rows[0]['value']) if rows else default

    def set_json(self, key, value):
        self._write("INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)", (key, json.dumps(value)))

    def reset_paper_history(self):
        """Wipe paper trades and paper equity (used when the paper portfolio is reset)."""
        with self._lock:
            self._db.execute("DELETE FROM trades WHERE mode = 'PAPER'")
            self._db.execute("DELETE FROM equity WHERE mode = 'PAPER'")
            self._db.commit()
        self._last_equity_ts = None

    def close(self):
        with self._lock:
            self._db.close()
