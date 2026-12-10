"""Реальный рыночный клиент БКС Trade API (ТЗ 3 / Приложение A).

Исторические свечи по HTTP и стакан/сделки/последняя свеча по WebSocket. Требует
брокерский access-токен БКС (получается обменом refresh-токена в bcs.py).

ВНИМАНИЕ: точные пути, имена параметров и поля ответа взяты из опубликованной
документации БКС (trade-api.bcs.ru) и ОБЯЗАНЫ быть сверены перед промышленной
эксплуатацией (ТЗ 3: «Обязательная сверка схемы API перед кодированием»). Здесь
реализован рабочий каркас; если схема отличается — поправьте парсеры в одном месте.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Callable, List, Optional, Tuple

import requests

from . import config
from .market_feed import BaseFeed, MarketSnapshot

BCS_HTTP_BASE = "https://trade-api.bcs.ru/http"
BCS_WS_OB = "wss://trade-api.bcs.ru/websocket/market-data/order-book/"
BCS_WS_LC = "wss://trade-api.bcs.ru/websocket/market-data/last-candle/"
BCS_WS_TR = "wss://trade-api.bcs.ru/websocket/market-data/trades/"


def get_candles(symbol: str, interval: str, count: int = 200,
                access_token: Optional[str] = None) -> List[dict]:
    """Исторические свечи по HTTP. Параметры/поля сверить с docs БКС (ТЗ 3)."""
    url = f"{BCS_HTTP_BASE}/market-data/get-candles-chart/"
    headers = {"Authorization": f"Bearer {access_token}"} if access_token else {}
    params = {"symbol": symbol, "interval": interval, "count": count}
    try:
        r = requests.get(url, headers=headers, params=params, timeout=10)
        if r.status_code == 200:
            return _parse_candles(r.json())
    except Exception:
        pass
    return []


def _parse_candles(j: dict) -> List[dict]:
    out: List[dict] = []
    for c in (j.get("candles") or []):
        out.append({
            "ts": c.get("time") or c.get("ts") or "",
            "o": float(c["open"]), "h": float(c["high"]),
            "l": float(c["low"]), "c": float(c["close"]),
            "v": float(c.get("volume", 0) or 0),
        })
    return out


class BCSMarketFeed(BaseFeed):
    """Живой поток БКС поверх WebSocket. Требует брокерский access-токен."""

    def __init__(self, symbol: str, interval: str, access_token: str):
        super().__init__(symbol, interval)
        self.source = "bcs"
        self._token = access_token
        self._ws = None
        self._ws_thread: Optional[threading.Thread] = None
        self.history: List[dict] = []
        self.trades: List[Tuple[str, float, float, str]] = []
        self.candle: dict = {"o": 0, "h": 0, "l": 0, "c": 0, "v": 0, "ts": ""}
        self.last = 0.0

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._ws_thread = threading.Thread(target=self._run, daemon=True)
        self._ws_thread.start()

    def _run(self) -> None:
        try:
            from websocket import WebSocketApp  # type: ignore
        except Exception:
            # библиотека websocket-client не установлена — не можем подключиться к WS
            self._running = False
            return
        # пример подключения: токен в query; точный формат сверить с docs БКС
        url = f"{BCS_WS_OB}?token={self._token}&symbol={self.symbol}"
        self._ws = WebSocketApp(url, on_message=self._on_message,
                                on_error=lambda *a: None, on_close=lambda *a: None)
        self._ws.run_forever()

    def _on_message(self, ws, message: str) -> None:
        # парсер под конкретную схему БКС (сверить с docs); здесь — каркас
        try:
            data = json.loads(message)
        except Exception:
            return
        # TODO: сопоставить поля стакана/сделок/последней свечи из data
        # self._emit(MarketSnapshot(...))  # после корректного парсинга
        pass

    def stop(self) -> None:
        self._running = False
        try:
            if self._ws:
                self._ws.close()
        except Exception:
            pass
