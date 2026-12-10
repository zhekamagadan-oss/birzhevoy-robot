"""Журнал обмена с брокером — доказательство того, что происходило на самом деле.

Пишется всё, что важно для разбора: тело заявки, код ответа, текст ответа.
Токены не попадают в файл никогда (ТЗ Р-12, Р-27). Файл ограничен по размеру:
при превышении переименовывается в `trade.log.1`, чтобы не забить диск.
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Optional

MAX_BYTES = 2 * 1024 * 1024

# всё, что похоже на токен, вырезается до записи
_SECRET_PATTERNS = [
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+"),
    re.compile(r"(?i)(refresh_token[\"']?\s*[:=]\s*[\"']?)[^\s\"',&}]+"),
    re.compile(r"(?i)(access_token[\"']?\s*[:=]\s*[\"']?)[^\s\"',&}]+"),
]


def mask(text: str) -> str:
    """Убрать из строки токены, оставив структуру сообщения."""
    result = text
    for pattern in _SECRET_PATTERNS:
        result = pattern.sub(lambda match: match.group(1) + "***", result)
    return result


def _compact(value: Any, limit: int = 4000) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    except (TypeError, ValueError):
        text = str(value)
    text = mask(text)
    return text if len(text) <= limit else text[:limit] + "…"


class TradeLog:
    """Лог обмена. Потокобезопасен, при ошибке записи не роняет торговлю."""

    def __init__(self, path: Optional[Path | str] = None):
        self.path = Path(path) if path else None
        self._lock = threading.Lock()
        if self.path is not None:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
            except OSError:
                # каталог недоступен — работаем без лога, торговлю это не блокирует
                self.path = None

    @property
    def enabled(self) -> bool:
        return self.path is not None

    # --- запись -----------------------------------------------------------
    def write(self, event: str, **fields: Any) -> None:
        if self.path is None:
            return
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        parts = [f"{stamp} {event}"]
        for name, value in fields.items():
            parts.append(f"{name}={_compact(value)}")
        line = " ".join(parts) + "\n"
        with self._lock:
            try:
                self._rotate()
                with open(self.path, "a", encoding="utf-8") as handle:
                    handle.write(line)
            except OSError:
                pass      # лог не должен мешать торговать

    def _rotate(self) -> None:
        if self.path is None or not self.path.exists():
            return
        if self.path.stat().st_size < MAX_BYTES:
            return
        backup = self.path.with_suffix(self.path.suffix + ".1")
        try:
            if backup.exists():
                backup.unlink()
            self.path.rename(backup)
        except OSError:
            pass

    # --- удобные сокращения -----------------------------------------------
    def request(self, method: str, url: str, *, body: Any = None) -> None:
        self.write("REQUEST", method=method, url=url, body=body)

    def response(self, method: str, url: str, status: int, payload: Any = None) -> None:
        self.write("RESPONSE", method=method, url=url, status=status, payload=payload)

    def order(self, body: Any) -> None:
        self.write("ORDER_BODY", body=body)

    def problem(self, text: str) -> None:
        self.write("PROBLEM", text=text)

    def tail(self, lines: int = 200) -> list[str]:
        if self.path is None or not self.path.exists():
            return []
        try:
            with open(self.path, "r", encoding="utf-8", errors="replace") as handle:
                return handle.readlines()[-lines:]
        except OSError:
            return []
