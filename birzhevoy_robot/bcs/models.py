"""Внутренние модели рыночных данных и ответов BCS.

Всё, что приходит снаружи, превращается в эти типы в адаптере.
Дальше по коду JSON не ходит.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass(frozen=True)
class Quote:
    """Котировка инструмента."""

    ticker: str = ""
    class_code: str = ""
    bid: float = 0.0
    ask: float = 0.0
    last: float = 0.0
    open: float = 0.0
    close: float = 0.0
    high: float = 0.0
    low: float = 0.0
    change: float = 0.0
    change_rate: float = 0.0
    time: Optional[datetime] = None

    @property
    def price(self) -> float:
        """Цена, по которой считается «сейчас»: последняя сделка или середина спреда."""
        if self.last:
            return self.last
        if self.bid and self.ask:
            return (self.bid + self.ask) / 2
        return self.bid or self.ask

    @property
    def spread(self) -> float:
        return max(self.ask - self.bid, 0.0)


@dataclass(frozen=True)
class Level:
    price: float
    quantity: float


@dataclass
class OrderBook:
    """Стакан: уровни спроса и предложения, 20 с каждой стороны."""

    ticker: str = ""
    class_code: str = ""
    bids: list[Level] = field(default_factory=list)
    asks: list[Level] = field(default_factory=list)
    updated_at: Optional[datetime] = None

    @property
    def best_bid(self) -> float:
        return self.bids[0].price if self.bids else 0.0

    @property
    def best_ask(self) -> float:
        return self.asks[0].price if self.asks else 0.0


@dataclass(frozen=True)
class TapeTrade:
    price: float
    quantity: float
    side: str
    time: Optional[datetime]
    volume: float = 0.0


@dataclass(frozen=True)
class Candle:
    time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


@dataclass(frozen=True)
class Instrument:
    """Справочные данные бумаги."""

    ticker: str
    class_code: str = ""
    name: str = ""
    lot_size: int = 1
    min_step: float = 0.01
    scale: int = 2


@dataclass
class OrderReport:
    """Ответ BCS по заявке. status: 1 отменена, 2 исполнена, 3 активна."""

    client_order_id: str = ""
    status: str = ""
    order_quantity: int = 0
    filled_quantity: int = 0
    price: float = 0.0
    average_price: float = 0.0
    ticker: str = ""
    class_code: str = ""
    side: str = ""
    created_at: str = ""
    raw: dict = field(default_factory=dict)
