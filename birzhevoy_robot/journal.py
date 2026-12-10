"""Журнал сделок на диске: SQLite, одна таблица, атомарная запись.

Журнал переживает перезапуск: после старта сделки в статусе ACTIVE снова
берутся под контроль роботом (спецификация §5). Никакой бизнес-логики здесь нет —
только «сохранить снимок сделки» и «прочитать все снимки».
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

from .core import Direction, Trade, TradeStatus

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    client_order_id TEXT PRIMARY KEY,
    ticker          TEXT NOT NULL,
    class_code      TEXT NOT NULL DEFAULT '',
    direction       TEXT NOT NULL,
    status          TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    entry_price     REAL NOT NULL DEFAULT 0,
    stop_price      REAL,
    take_price      REAL,
    exit_price      REAL,
    lots            INTEGER NOT NULL DEFAULT 1,
    lot_size        INTEGER NOT NULL DEFAULT 1,
    payload         TEXT NOT NULL DEFAULT '{}'
);
"""

MIGRATIONS = {
    # колонка -> тип; добавляется, если в старой базе её нет
    "exit_reason": "TEXT",
    "message": "TEXT",
    "payload": "TEXT",
}


class Journal:
    """Хранилище сделок. Один файл, один поток записи, чтение — сколько угодно."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._migrate()
            self._conn.commit()

    def _migrate(self) -> None:
        columns = {row["name"] for row in self._conn.execute("PRAGMA table_info(trades)")}
        for name, kind in MIGRATIONS.items():
            if name not in columns:
                self._conn.execute(f"ALTER TABLE trades ADD COLUMN {name} {kind}")

    # --- запись ---------------------------------------------------------------
    def save(self, trade: Trade) -> None:
        """Сохранить состояние сделки (upsert по client_order_id)."""
        with self._lock:
            self._conn.execute(
                """INSERT INTO trades (client_order_id, ticker, class_code, direction, status,
                                       created_at, entry_price, stop_price, take_price, exit_price,
                                       lots, lot_size, exit_reason, message, payload)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(client_order_id) DO UPDATE SET
                       status=excluded.status,
                       stop_price=excluded.stop_price,
                       take_price=excluded.take_price,
                       exit_price=excluded.exit_price,
                       exit_reason=excluded.exit_reason,
                       message=excluded.message,
                       payload=excluded.payload""",
                (trade.client_order_id, trade.ticker.upper(), trade.class_code,
                 trade.direction.name, trade.status.name, trade.created_at.isoformat(),
                 trade.entry_price, trade.stop, trade.take, trade.exit_price,
                 int(trade.lots), int(trade.lot_size), trade.exit_reason, trade.message,
                 json.dumps(self._snapshot(trade), ensure_ascii=False)),
            )
            self._conn.commit()

    def save_all(self, trades: Iterable[Trade]) -> None:
        for trade in trades:
            self.save(trade)

    @staticmethod
    def _snapshot(trade: Trade) -> dict:
        return {
            "client_order_id": trade.client_order_id,
            "filled_price": trade.filled_price,
            "exit_order_id": trade.exit_order_id,
            "baseline_position": trade.baseline_position,
            "confirmed_by_portfolio": trade.confirmed_by_portfolio,
            "warning": trade.warning,
            "drifted": trade.drifted,
            "account": trade.account,
            "commission_rate": trade.commission_rate,
        }

    # --- чтение ---------------------------------------------------------------
    def load(self) -> list[Trade]:
        """Прочитать все сделки; битые записи пропускаются, а не роняют приложение."""
        with self._lock:
            rows = self._conn.execute("SELECT * FROM trades ORDER BY created_at").fetchall()
        trades: list[Trade] = []
        for row in rows:
            trade = self._row_to_trade(row)
            if trade is not None:
                trades.append(trade)
        return trades

    def _row_to_trade(self, row: sqlite3.Row) -> Optional[Trade]:
        payload: dict = {}
        try:
            payload = json.loads(row["payload"] or "{}")
        except ValueError:
            payload = {}
        try:
            trade = Trade(
                direction=Direction[row["direction"]],
                ticker=row["ticker"],
                class_code=row["class_code"] or "",
                lots=int(row["lots"] or 1),
                lot_size=int(row["lot_size"] or 1),
                entry_price=float(row["entry_price"] or 0),
                stop_price=row["stop_price"],
                take_price=row["take_price"],
                client_order_id=row["client_order_id"],
                created_at=datetime.fromisoformat(row["created_at"]),
                status=TradeStatus[row["status"]],
                exit_price=row["exit_price"],
                exit_reason=row["exit_reason"] or "",
                message=row["message"] or "",
                exit_order_id=str(payload.get("exit_order_id") or ""),
                filled_price=float(payload.get("filled_price") or 0),
                baseline_position=float(payload.get("baseline_position") or 0),
                confirmed_by_portfolio=bool(payload.get("confirmed_by_portfolio")),
                warning=str(payload.get("warning") or ""),
                drifted=bool(payload.get("drifted")),
                account=str(payload.get("account") or ""),
                commission_rate=float(payload.get("commission_rate") or 0.0004),
            )
        except (KeyError, ValueError, TypeError):
            return None
        return trade

    def close(self) -> None:
        with self._lock:
            self._conn.close()
