"""Локальный журнал и пользовательский список бумаг. Токены здесь не сохраняются."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from . import config


class LocalStore:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else config.DATABASE_FILE
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(self.path.parent, 0o700)
        except OSError:
            pass
        self._connection = sqlite3.connect(str(self.path), check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.execute("PRAGMA foreign_keys=ON")
        self._create_schema()
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def _create_schema(self) -> None:
        with self._connection:
            self._connection.execute(
                """CREATE TABLE IF NOT EXISTS journal (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    ticker TEXT NOT NULL DEFAULT '',
                    side TEXT NOT NULL DEFAULT '',
                    quantity INTEGER NOT NULL DEFAULT 0,
                    price TEXT NOT NULL DEFAULT '',
                    amount TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT '',
                    client_order_id TEXT NOT NULL DEFAULT '',
                    details TEXT NOT NULL DEFAULT ''
                )"""
            )
            self._connection.execute(
                """CREATE TABLE IF NOT EXISTS preferences (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )"""
            )

    def record(
        self,
        event_type: str,
        *,
        ticker: str = "",
        side: str = "",
        quantity: int = 0,
        price: object = "",
        amount: object = "",
        status: str = "",
        client_order_id: str = "",
        details: str = "",
    ) -> None:
        # Не записываем HTTP headers, токены, тело авторизации или произвольные объекты.
        clean = str(details).replace("\n", " ")[:500]
        with self._connection:
            self._connection.execute(
                """INSERT INTO journal
                (created_at,event_type,ticker,side,quantity,price,amount,status,client_order_id,details)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    datetime.now().astimezone().isoformat(timespec="seconds"),
                    str(event_type)[:50],
                    str(ticker)[:20],
                    str(side)[:20],
                    int(quantity),
                    str(price)[:40],
                    str(amount)[:40],
                    str(status)[:50],
                    str(client_order_id)[:100],
                    clean,
                ),
            )

    def journal(self, limit: int = 500) -> list[dict[str, Any]]:
        rows = self._connection.execute(
            "SELECT * FROM journal ORDER BY id DESC LIMIT ?",
            (max(1, min(limit, 5000)),),
        ).fetchall()
        return [dict(row) for row in rows]

    def save_watchlist(self, tickers: list[str]) -> None:
        cleaned = list(dict.fromkeys(t.upper().strip() for t in tickers if t.strip()))
        value = json.dumps(cleaned, ensure_ascii=False)
        with self._connection:
            self._connection.execute(
                "INSERT INTO preferences(key,value) VALUES('watchlist',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (value,),
            )

    def load_watchlist(self) -> list[str] | None:
        row = self._connection.execute(
            "SELECT value FROM preferences WHERE key='watchlist'"
        ).fetchone()
        if not row:
            return None
        try:
            data = json.loads(row["value"])
        except (TypeError, json.JSONDecodeError):
            return None
        return (
            [str(item).upper() for item in data if isinstance(item, str)]
            if isinstance(data, list)
            else None
        )

    def save_instruments(self, instruments: list[dict[str, Any]]) -> None:
        safe_rows = []
        for item in instruments:
            ticker = str(item.get("ticker") or "").upper().strip()
            if not ticker:
                continue
            safe_rows.append(
                {
                    "ticker": ticker,
                    "name": str(item.get("name") or ticker)[:80],
                    "lot_size": max(1, int(item.get("lot_size") or 1)),
                    "class_code": str(item.get("class_code") or "TQBR")[:20],
                    "tick_size": str(item.get("tick_size") or "0.01")[:24],
                }
            )
        value = json.dumps(safe_rows, ensure_ascii=False)
        with self._connection:
            self._connection.execute(
                "INSERT INTO preferences(key,value) VALUES('instruments',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (value,),
            )

    def load_instruments(self) -> list[dict[str, Any]] | None:
        row = self._connection.execute(
            "SELECT value FROM preferences WHERE key='instruments'"
        ).fetchone()
        if not row:
            return None
        try:
            data = json.loads(row["value"])
        except (TypeError, json.JSONDecodeError):
            return None
        return (
            [item for item in data if isinstance(item, dict)]
            if isinstance(data, list)
            else None
        )

    def close(self) -> None:
        self._connection.close()
