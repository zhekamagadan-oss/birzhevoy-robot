"""Живой поток рыночных данных (ТЗ 2.1 / 3 / Приложение A).

Базовый класс Feed + два источника:
- SimulatedFeed — локальный живой поток (random-walk цены, формирование свечей,
  стакан и лента сделок). Помечается «демо» и НЕ является брокерским feed. Нужен,
  чтобы интерфейс был «живым» до подключения к БКС и для офлайн-демонстрации.
- BCSMarketFeed — реальный источник БКС Trade API (HTTP-свечи + WebSocket стакан/
  сделки/последняя свеча). Требует брокерский токен БКС. Точные поля схемы БКС
  должны быть сверены с документацией перед промышленной эксплуатацией (ТЗ 3).
"""

from __future__ import annotations

import threading
import time
import random
import weakref
from datetime import datetime, timezone
from typing import Callable, List, Optional, Tuple


class MarketSnapshot:
    """Снимок рынка для одного тикера в момент времени."""

    def __init__(self, symbol: str, last: float, bids: List[Tuple[float, float]],
                 asks: List[Tuple[float, float]], trades: List[Tuple[str, float, float, str]],
                 candle: dict):
        self.symbol = symbol
        self.last = last
        self.bids = bids          # [(price, qty)] по убыванию цены
        self.asks = asks          # [(price, qty)] по возрастанию цены
        self.trades = trades      # [(time, price, qty, side)] последние
        self.candle = candle      # текущая формирующаяся свеча


class BaseFeed:
    def __init__(self, symbol: str, interval: str = "M5"):
        self.symbol = symbol
        self.interval = interval
        self.source = "unknown"
        self._cb: Optional[Callable[[MarketSnapshot], None]] = None
        self._running = False
        self._thread: Optional[threading.Thread] = None

    def set_callback(self, cb: Callable[[MarketSnapshot], None]) -> None:
        self._cb = cb

    def start(self) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        self._running = False

    def _emit(self, snap: MarketSnapshot) -> None:
        if self._cb is not None:
            try:
                self._cb(snap)
            except Exception:
                pass


class SimulatedFeed(BaseFeed):
    """Локальный живой поток: цена блуждает, свечи формируются, стакан и сделки генерируются."""

    def __init__(self, symbol: str, interval: str = "M5", base: float = 100.0, tick_ms: int = 400):
        super().__init__(symbol, interval)
        self.source = "demo"
        self.base = base
        self.tick_ms = tick_ms
        self.price = base
        self.candle = {"o": base, "h": base, "l": base, "c": base, "v": 0.0, "ts": ""}
        self.history: List[dict] = []
        self.trades: List[Tuple[str, float, float, str]] = []
        self._ticks = 0
        self._step = max(0.01, base * 0.0008)

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while self._running:
            self._tick()
            time.sleep(self.tick_ms / 1000.0)

    def _tick(self) -> None:
        self.price = max(1.0, self.price + random.uniform(-self._step, self._step))
        c = round(self.price, 2)
        self.candle["c"] = c
        self.candle["h"] = round(max(self.candle["h"], c), 2)
        self.candle["l"] = round(min(self.candle["l"], c), 2)
        self.candle["v"] = round(self.candle["v"] + random.uniform(10, 80), 1)
        if random.random() < 0.55:
            side = "BUY" if random.random() < 0.5 else "SELL"
            self.trades.append((datetime.now().strftime("%H:%M:%S"), c,
                               round(random.uniform(1, 20), 0), side))
            if len(self.trades) > 60:
                self.trades = self.trades[-60:]
        self._ticks += 1
        # закрываем свечу каждые ~12 тиков (ускоренно для наглядности)
        if self._ticks % 12 == 0:
            self.candle["ts"] = datetime.now(timezone.utc).isoformat()
            self.history.append(dict(self.candle))
            if len(self.history) > 400:
                self.history = self.history[-400:]
            self.candle = {"o": c, "h": c, "l": c, "c": c, "v": 0.0, "ts": ""}
        bids = [(round(c - i * 0.05, 2), round(random.uniform(50, 500), 0)) for i in range(1, 11)]
        asks = [(round(c + i * 0.05, 2), round(random.uniform(50, 500), 0)) for i in range(1, 11)]
        snap = MarketSnapshot(self.symbol, c, bids, asks, list(self.trades), dict(self.candle))
        self._emit(snap)
