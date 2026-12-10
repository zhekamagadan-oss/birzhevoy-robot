"""Локальное хранилище: настройки (JSON) и журнал заявок (SQLite).

Refresh-токен по умолчанию НЕ сохраняется на диск. Пользователь может явно включить
«запомнить токен» — тогда он пишется в settings.json с правами 0600.
"""

from __future__ import annotations

import base64
import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from . import config


def _atomic_write(path: Path, text: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _default_settings() -> dict[str, Any]:
    return {
        "watchlist": [dict(x) for x in config.DEFAULT_WATCHLIST],
        "ticker": config.DEFAULT_TICKER,
        "classCode": config.DEFAULT_CLASS_CODE,
        "timeframe": config.DEFAULT_TIMEFRAME,
        "lots": config.DEFAULT_LOTS,
        "confirmOrders": config.CONFIRM_ORDERS,
        "rememberToken": False,
        "tokenCipher": "",
        "clientId": config.BCS_CLIENT_ID_WRITE,
        "autoRefreshSec": 3,
        "windowGeometry": "",
    }


class Settings:
    def __init__(self, path: Path = config.SETTINGS_FILE):
        self.path = path
        self.data = _default_settings()
        self.load()

    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        defaults = _default_settings()
        for key, value in raw.items():
            if key in defaults or key in ("watchlist",):
                defaults[key] = value
        if not isinstance(defaults.get("watchlist"), list) or not defaults["watchlist"]:
            defaults["watchlist"] = _default_settings()["watchlist"]
        self.data = defaults

    def save(self) -> None:
        _atomic_write(self.path, json.dumps(self.data, ensure_ascii=False, indent=2))

    # --- ярлыки --------------------------------------------------------------
    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self.data[key] = value

    @property
    def watchlist(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for row in self.data.get("watchlist", []):
            if not isinstance(row, dict):
                continue
            ticker = str(row.get("ticker", "")).strip().upper()
            if not ticker:
                continue
            result.append({
                "ticker": ticker,
                "classCode": str(row.get("classCode") or config.DEFAULT_CLASS_CODE).upper(),
                "name": str(row.get("name") or ""),
                "lotSize": int(row.get("lotSize") or 1),
            })
        return result

    def set_watchlist(self, rows: list[dict[str, Any]]) -> None:
        self.data["watchlist"] = rows
        self.save()

    def add_to_watchlist(self, row: dict[str, Any]) -> None:
        rows = self.watchlist
        ticker = str(row["ticker"]).upper()
        rows = [r for r in rows if r["ticker"] != ticker]
        rows.insert(0, {
            "ticker": ticker,
            "classCode": str(row.get("classCode") or config.DEFAULT_CLASS_CODE).upper(),
            "name": str(row.get("name") or ""),
            "lotSize": int(row.get("lotSize") or 1),
        })
        self.set_watchlist(rows)

    # --- токен ---------------------------------------------------------------
    def store_token(self, token: str) -> None:
        """Сохранить токен (обфускация, не шифрование — локальное удобство)."""
        if not token:
            self.data["tokenCipher"] = ""
            self.data["rememberToken"] = False
            self.save()
            return
        self.data["tokenCipher"] = base64.b64encode(token.encode("utf-8")).decode("ascii")

    def load_token(self) -> str:
        cipher = str(self.data.get("tokenCipher") or "")
        if not cipher:
            return ""
        try:
            return base64.b64decode(cipher.encode("ascii")).decode("utf-8")
        except Exception:
            return ""

    def clear_token(self) -> None:
        self.data["tokenCipher"] = ""
        self.data["rememberToken"] = False
        self.save()


class TradeLog:
    """Журнал выставленных заявок и событий (SQLite)."""

    def __init__(self, path: Path = config.DB_FILE):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS events (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   ts TEXT NOT NULL,
                   kind TEXT NOT NULL,
                   ticker TEXT,
                   side TEXT,
                   quantity REAL,
                   price REAL,
                   detail TEXT,
                   payload TEXT
               )"""
        )
        self._conn.commit()

    def log(self, kind: str, *, ticker: str = "", side: str = "", quantity: float = 0.0,
            price: float = 0.0, detail: str = "", payload: dict | None = None) -> None:
        self._conn.execute(
            "INSERT INTO events (ts, kind, ticker, side, quantity, price, detail, payload) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                datetime.now().isoformat(timespec="seconds"),
                kind, ticker, side, quantity, price, detail,
                json.dumps(payload, ensure_ascii=False) if payload else "",
            ),
        )
        self._conn.commit()

    def recent(self, limit: int = 200) -> list[tuple]:
        cur = self._conn.execute(
            "SELECT ts, kind, ticker, side, quantity, price, detail FROM events "
            "ORDER BY id DESC LIMIT ?", (limit,)
        )
        return list(cur.fetchall())

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass
