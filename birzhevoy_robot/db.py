"""SQLite-хранилище приложения.

Содержит схему и безопасные хелперы для:
- журнала событий / работы (events);
- назначений стратегий и истории назначений;
- исполнений (fills), заявок (orders), позиций (positions);
- исторических свечей, загруженных пользователем (market_candles);
- обязательного торгового аудита (audit, нельзя отключить при live);
- аудита обновлений (update_audit).

В alpha исполнения/заявки не поступают от БКС, поэтому таблицы пусты,
а отчёты честно показывают «история неполная».
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Optional

from . import config

_SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS events (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        TEXT NOT NULL,                 -- ISO-8601 (UTC), monotonic для интервалов
    category  TEXT NOT NULL,                 -- connection|speed|performance|decision|market|trade|system
    level     TEXT NOT NULL DEFAULT 'info',  -- info|warn|error|critical
    message   TEXT NOT NULL,
    payload   TEXT                           -- JSON доп. полей (без секретов)
);

CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
CREATE INDEX IF NOT EXISTS idx_events_category ON events(category);

CREATE TABLE IF NOT EXISTS strategy_assignments (
    ticker          TEXT PRIMARY KEY,
    strategy        TEXT NOT NULL,           -- одна из STRATEGY_TYPES
    enabled         INTEGER NOT NULL DEFAULT 0,
    monitoring_mode TEXT NOT NULL DEFAULT 'Фоновый',
    assigned_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assignment_history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker     TEXT NOT NULL,
    strategy   TEXT NOT NULL,
    enabled    INTEGER NOT NULL,
    changed_at TEXT NOT NULL,
    note       TEXT
);
CREATE INDEX IF NOT EXISTS idx_ah_ticker ON assignment_history(ticker);

CREATE TABLE IF NOT EXISTS fills (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_group_id    TEXT,                  -- группа позиции
    ticker            TEXT NOT NULL,
    side              TEXT NOT NULL,         -- BUY|SELL
    qty               REAL NOT NULL,
    price             REAL NOT NULL,
    ts                TEXT NOT NULL,
    strategy_id       TEXT,
    strategy_version  TEXT,
    account_alias     TEXT,
    source            TEXT NOT NULL DEFAULT 'manual', -- manual|robot|broker
    is_synthetic      INTEGER NOT NULL DEFAULT 0,
    commission        REAL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS orders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id    TEXT UNIQUE,
    ticker      TEXT NOT NULL,
    side        TEXT NOT NULL,
    qty         REAL NOT NULL,
    price       REAL,
    status      TEXT NOT NULL,
    ts          TEXT NOT NULL,
    is_robot    INTEGER NOT NULL DEFAULT 0,
    is_entry    INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS positions (
    ticker      TEXT PRIMARY KEY,
    qty         REAL NOT NULL,
    avg_price   REAL NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS market_candles (
    ticker      TEXT NOT NULL,
    tf          TEXT NOT NULL,               -- M1|M5|M15|M30|H1|H4|D|W|MN|M10(local)
    ts          TEXT NOT NULL,               -- время открытия бара ISO
    o           REAL NOT NULL,
    h           REAL NOT NULL,
    l           REAL NOT NULL,
    c           REAL NOT NULL,
    v           REAL NOT NULL DEFAULT 0,
    source      TEXT NOT NULL DEFAULT 'user_csv',  -- помечаем происхождение
    PRIMARY KEY (ticker, tf, ts)
);

CREATE TABLE IF NOT EXISTS audit (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL,
    kind    TEXT NOT NULL,                   -- signal|veto|order|fill|cancel|position|stop|stop_trading|android_cmd
    payload TEXT                            -- JSON; НИКОГДА не содержит токены/пароли/ключи
);

CREATE TABLE IF NOT EXISTS update_audit (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        TEXT NOT NULL,
    action    TEXT NOT NULL,                 -- import|verify|apply|rollback
    version   TEXT,
    file_hash TEXT,
    result    TEXT NOT NULL                  -- ok|fail|skipped
);
"""


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


class Storage:
    def __init__(self, db_path: Optional[Path] = None):
        config.ensure_dirs()
        self.db_path = db_path or config.DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    @contextmanager
    def conn(self):
        yield self._conn

    # ----- events / work log -----
    def add_event(self, category: str, message: str, level: str = "info",
                  payload: Optional[dict] = None, ts: Optional[str] = None) -> int:
        import json
        ts = ts or _now_iso()
        cur = self._conn.execute(
            "INSERT INTO events (ts, category, level, message, payload) VALUES (?,?,?,?,?)",
            (ts, category, level, message, json.dumps(payload or {}, ensure_ascii=False)),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def get_events(self, limit: int = 500, category: Optional[str] = None) -> list[dict]:
        sql = "SELECT * FROM events"
        args: list[Any] = []
        if category:
            sql += " WHERE category=?"
            args.append(category)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        rows = self._conn.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def count_events(self) -> int:
        return int(self._conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])

    # ----- strategy assignments -----
    def set_assignment(self, ticker: str, strategy: str, enabled: bool,
                       monitoring_mode: str, ts: Optional[str] = None) -> None:
        ts = ts or _now_iso()
        self._conn.execute(
            "INSERT INTO strategy_assignments (ticker, strategy, enabled, monitoring_mode, assigned_at) "
            "VALUES (?,?,?,?,?) "
            "ON CONFLICT(ticker) DO UPDATE SET strategy=excluded.strategy, "
            "enabled=excluded.enabled, monitoring_mode=excluded.monitoring_mode, assigned_at=excluded.assigned_at",
            (ticker, strategy, int(enabled), monitoring_mode, ts),
        )
        self._conn.execute(
            "INSERT INTO assignment_history (ticker, strategy, enabled, changed_at, note) VALUES (?,?,?,?,?)",
            (ticker, strategy, int(enabled), ts, "ui_change"),
        )
        self._conn.commit()

    def get_assignments(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM strategy_assignments ORDER BY ticker").fetchall()
        return [dict(r) for r in rows]

    def get_assignment(self, ticker: str) -> Optional[dict]:
        row = self._conn.execute(
            "SELECT * FROM strategy_assignments WHERE ticker=?", (ticker,)).fetchone()
        return dict(row) if row else None

    def assignment_history(self, ticker: str) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM assignment_history WHERE ticker=? ORDER BY changed_at",
            (ticker,)).fetchall()
        return [dict(r) for r in rows]

    # ----- fills / orders / positions -----
    def add_fill(self, **kwargs) -> int:
        cols = ["trade_group_id", "ticker", "side", "qty", "price", "ts",
                "strategy_id", "strategy_version", "account_alias", "source",
                "is_synthetic", "commission"]
        vals = {c: kwargs.get(c) for c in cols}
        if vals.get("source") is None:
            vals["source"] = "manual"
        if vals.get("is_synthetic") is None:
            vals["is_synthetic"] = 0
        if vals.get("commission") is None:
            vals["commission"] = 0.0
        if vals.get("ts") is None:
            vals["ts"] = _now_iso()
        cur = self._conn.execute(
            f"INSERT INTO fills ({','.join(cols)}) VALUES ({','.join('?'*len(cols))})",
            [vals[c] for c in cols],
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def get_fills(self, ticker: Optional[str] = None,
                  source: Optional[str] = None) -> list[dict]:
        sql = "SELECT * FROM fills"
        args: list[Any] = []
        where = []
        if ticker:
            where.append("ticker=?"); args.append(ticker)
        if source:
            where.append("source=?"); args.append(source)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY ts"
        rows = self._conn.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def upsert_position(self, ticker: str, qty: float, avg_price: float,
                        ts: Optional[str] = None) -> None:
        ts = ts or _now_iso()
        self._conn.execute(
            "INSERT INTO positions (ticker, qty, avg_price, updated_at) VALUES (?,?,?,?) "
            "ON CONFLICT(ticker) DO UPDATE SET qty=excluded.qty, avg_price=excluded.avg_price, updated_at=excluded.updated_at",
            (ticker, qty, avg_price, ts))
        self._conn.commit()

    def get_positions(self) -> list[dict]:
        rows = self._conn.execute("SELECT * FROM positions ORDER BY ticker").fetchall()
        return [dict(r) for r in rows]

    # ----- candles -----
    def add_candles(self, ticker: str, tf: str, candles: Iterable[dict]) -> int:
        n = 0
        for c in candles:
            self._conn.execute(
                "INSERT OR REPLACE INTO market_candles (ticker, tf, ts, o, h, l, c, v, source) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (ticker, tf, c["ts"], c["o"], c["h"], c["l"], c["c"], c.get("v", 0),
                 c.get("source", "user_csv")))
            n += 1
        self._conn.commit()
        return n

    def get_candles(self, ticker: str, tf: str, limit: int = 500) -> list[dict]:
        rows = self._conn.execute(
            "SELECT ts,o,h,l,c,v FROM market_candles WHERE ticker=? AND tf=? ORDER BY ts LIMIT ?",
            (ticker, tf, limit)).fetchall()
        return [dict(r) for r in rows]

    def has_candles(self, ticker: str, tf: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM market_candles WHERE ticker=? AND tf=? LIMIT 1",
            (ticker, tf)).fetchone()
        return row is not None

    # ----- audit (mandatory, cannot be disabled at live) -----
    def add_audit(self, kind: str, payload: Optional[dict] = None, ts: Optional[str] = None) -> int:
        import json
        ts = ts or _now_iso()
        cur = self._conn.execute(
            "INSERT INTO audit (ts, kind, payload) VALUES (?,?,?)",
            (ts, kind, json.dumps(payload or {}, ensure_ascii=False)))
        self._conn.commit()
        return int(cur.lastrowid)

    # ----- update audit -----
    def add_update_audit(self, action: str, version: Optional[str], file_hash: Optional[str],
                        result: str, ts: Optional[str] = None) -> None:
        ts = ts or _now_iso()
        self._conn.execute(
            "INSERT INTO update_audit (ts, action, version, file_hash, result) VALUES (?,?,?,?,?)",
            (ts, action, version, file_hash, result))
        self._conn.commit()

    def close(self):
        try:
            self._conn.close()
        except Exception:
            pass


_storage_singleton: Optional[Storage] = None


def get_storage() -> Storage:
    global _storage_singleton
    if _storage_singleton is None:
        _storage_singleton = Storage()
    return _storage_singleton
