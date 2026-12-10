"""Клиент БКС Trade API — ТОЛЬКО авторизация и чтение (alpha, ТЗ разделы 3/7/10.8).

Реализованы:
- локальный ввод refresh-токена пользователем;
- обмен refresh -> access по HTTPS;
- чтение портфеля (GET).

НЕ реализовано (и намеренно отсутствует):
- любые методы создания/изменения/отмены заявок (нет order placement/cancel/stop);
- сохранение токена на диск — секреты ХРАНЯТСЯ ТОЛЬКО В ПАМЯТИ и очищаются при выходе;
- scope trade-api-write запрашивается только отдельным явным подтверждением.

URL и точные поля эндпоинтов должны быть повторно сверены с актуальной документацией
БКС (https://trade-api.bcs.ru/) перед интеграцией. Реализация не отправляет торговые
поручения и не выводит фиктивные котировки.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import requests

from . import config


@dataclass
class Portfolio:
    raw: dict = field(default_factory=dict)
    fetched_at: Optional[str] = None
    error: Optional[str] = None


class BcsClient:
    def __init__(self, timeout: float = 8.0):
        self._refresh_token: Optional[str] = None
        self._access_token: Optional[str] = None
        self._token_type: str = "Bearer"
        self._scope: str = config.BCS_AUTH_SCOPE_DEFAULT  # read-only по умолчанию
        self._timeout = timeout
        self._connected = False
        self._last_error: Optional[str] = None

    # --- секреты только в памяти ---
    def set_refresh_token(self, token: str) -> None:
        """Локальный ввод refresh-токена. Не сохраняется на диск."""
        self._refresh_token = token.strip() if token else None
        # при смене токена сбрасываем access
        self._access_token = None
        self._connected = False

    def clear_secrets(self) -> None:
        """Очистка секретов из памяти при выходе."""
        self._refresh_token = None
        self._access_token = None
        self._connected = False

    @property
    def has_refresh_token(self) -> bool:
        return bool(self._refresh_token)

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def last_error(self) -> Optional[str]:
        return self._last_error

    def set_write_scope(self, allowed: bool) -> None:
        """Write scope — ТОЛЬКО по отдельному явному подтверждению пользователя."""
        self._scope = "trade-api trade-api-write" if allowed else config.BCS_AUTH_SCOPE_DEFAULT

    # --- обмен токенов ---
    def exchange_token(self) -> bool:
        """Обмен refresh-токена на access по HTTPS. Без токена/сети — неудача, честно."""
        if not self._refresh_token:
            self._last_error = "refresh-токен не задан"
            return False
        try:
            # NOTE: точные поля grant_type/client_id/client_secret сверить по документации БКС.
            resp = requests.post(
                config.BCS_TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": self._refresh_token,
                    # client_id/client_secret вводятся пользователем отдельно; здесь не храним
                },
                timeout=self._timeout,
            )
            if resp.status_code == 200:
                j = resp.json()
                self._access_token = j.get("access_token")
                self._token_type = j.get("token_type", "Bearer")
                self._connected = bool(self._access_token)
                self._last_error = None
                return self._connected
            self._last_error = f"HTTP {resp.status_code}"
            self._connected = False
            return False
        except requests.RequestException as e:
            self._last_error = f"сетевая ошибка: {e}"
            self._connected = False
            return False

    # --- чтение портфеля ---
    def get_portfolio(self) -> Portfolio:
        if not self._access_token:
            return Portfolio(error="нет access-токена (выполните обмен токенов)")
        try:
            resp = requests.get(
                config.BCS_PORTFOLIO_URL,
                headers={"Authorization": f"{self._token_type} {self._access_token}"},
                timeout=self._timeout,
            )
            if resp.status_code == 200:
                return Portfolio(raw=resp.json(), fetched_at=_now_iso())
            return Portfolio(error=f"HTTP {resp.status_code}")
        except requests.RequestException as e:
            return Portfolio(error=f"сетевая ошибка: {e}")

    # --- НЕТ методов ордеров. Намеренно. ---


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()
