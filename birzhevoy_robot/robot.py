"""Логика сопровождения сделки: стоп-лосс / тейк-профит и расчёты.

Модуль не зависит от Qt и BCS — его легко покрыть тестами.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional

from . import config


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"

    @property
    def bcs_code(self) -> str:
        """Код стороны в BCS: 1 — покупка, 2 — продажа."""
        return "1" if self is Side.BUY else "2"

    @property
    def opposite(self) -> "Side":
        return Side.SELL if self is Side.BUY else Side.BUY

    @property
    def title(self) -> str:
        return "Покупка" if self is Side.BUY else "Продажа"


class TradeStatus(str, Enum):
    NEW = "новая"
    ACTIVE = "в работе"
    CLOSED = "закрыта"
    REJECTED = "отклонена"
    CANCELLED = "отменена"


@dataclass
class Trade:
    ticker: str
    class_code: str
    side: Side
    lots: int
    lot_size: int
    entry_price: float
    stop_price: Optional[float] = None
    take_price: Optional[float] = None
    client_order_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    created_at: datetime = field(default_factory=datetime.now)
    status: TradeStatus = TradeStatus.NEW
    exit_price: Optional[float] = None
    exit_reason: str = ""
    message: str = ""

    @property
    def quantity(self) -> int:
        """Количество бумаг (штук), как его ждёт BCS."""
        return int(self.lots) * max(int(self.lot_size), 1)

    @property
    def notional(self) -> float:
        return self.quantity * self.entry_price

    @property
    def commission_estimate(self) -> float:
        return self.notional * config.COMMISSION_RATE * 2

    @property
    def risk_money(self) -> float:
        if not self.stop_price:
            return 0.0
        return abs(self.entry_price - self.stop_price) * self.quantity

    @property
    def reward_money(self) -> float:
        if not self.take_price:
            return 0.0
        return abs(self.take_price - self.entry_price) * self.quantity

    @property
    def rr(self) -> Optional[float]:
        if not self.stop_price or not self.take_price:
            return None
        risk = abs(self.entry_price - self.stop_price)
        reward = abs(self.take_price - self.entry_price)
        return reward / risk if risk else None

    @property
    def risk_points(self) -> float:
        """Риск в пунктах цены: |вход − стоп| (пункт = шаг цены инструмента)."""
        if not self.stop_price or not self.entry_price:
            return 0.0
        return abs(self.entry_price - self.stop_price)

    @property
    def reward_points(self) -> float:
        """Потенциальная прибыль в пунктах: |тейк − вход|."""
        if not self.take_price or not self.entry_price:
            return 0.0
        return abs(self.take_price - self.entry_price)

    def pnl_points(self, step: float = 0.0) -> Optional[float]:
        """Результат сделки в пунктах (без комиссии)."""
        if self.exit_price is None or self.status is not TradeStatus.CLOSED:
            return None
        direction = 1 if self.side is Side.BUY else -1
        return (self.exit_price - self.entry_price) * direction

    @property
    def pnl(self) -> Optional[float]:
        if self.exit_price is None or self.status is not TradeStatus.CLOSED:
            return None
        direction = 1 if self.side is Side.BUY else -1
        gross = (self.exit_price - self.entry_price) * self.quantity * direction
        return gross - self.commission_estimate

    def pnl_pct(self) -> Optional[float]:
        value = self.pnl
        if value is None or not self.notional:
            return None
        return value / self.notional * 100


@dataclass
class ExitSignal:
    trade: Trade
    reason: str
    price: float


def validate_levels(side: Side, entry: float, stop: Optional[float],
                    take: Optional[float]) -> tuple[bool, str]:
    """Проверка логики стоп-лосса и тейк-профита относительно входа."""
    if entry <= 0:
        return False, "Не задана цена входа"
    if stop:
        if side is Side.BUY and stop >= entry:
            return False, "Для покупки стоп-лосс должен быть ниже цены входа"
        if side is Side.SELL and stop <= entry:
            return False, "Для продажи стоп-лосс должен быть выше цены входа"
    if take:
        if side is Side.BUY and take <= entry:
            return False, "Для покупки тейк-профит должен быть выше цены входа"
        if side is Side.SELL and take >= entry:
            return False, "Для продажи тейк-профит должен быть ниже цены входа"
    if stop and take:
        risk = abs(entry - stop)
        reward = abs(take - entry)
        if risk > 0 and reward / risk > 50:
            return False, "Слишком далёкий тейк-профит (соотношение более 50 к 1)"
    return True, ""


def levels_from_percent(side: Side, entry: float, stop_pct: float,
                        take_pct: float) -> tuple[Optional[float], Optional[float]]:
    """Перевод процентов риска/прибыли в цены стоп-лосса и тейк-профита."""
    if not entry:
        return None, None
    # Покупка: стоп ниже входа, тейк выше. Продажа: наоборот.
    direction = -1 if side is Side.BUY else 1
    stop = entry * (1 + direction * stop_pct / 100) if stop_pct else None
    take = entry * (1 - direction * take_pct / 100) if take_pct else None
    return stop, take


class TradeBook:
    """Набор активных сделок робота и проверка условий выхода."""

    def __init__(self):
        self.trades: list[Trade] = []

    def add(self, trade: Trade) -> Trade:
        self.trades.append(trade)
        return trade

    def active(self) -> list[Trade]:
        return [t for t in self.trades if t.status in (TradeStatus.NEW, TradeStatus.ACTIVE)]

    def find(self, client_order_id: str) -> Optional[Trade]:
        for trade in self.trades:
            if trade.client_order_id == client_order_id:
                return trade
        return None

    def check_exits(self, last_price: float, ticker: Optional[str] = None) -> list[ExitSignal]:
        """Проверить, не достигнуты ли стоп-лосс или тейк-профит по последней цене."""
        signals: list[ExitSignal] = []
        if not last_price:
            return signals
        for trade in self.active():
            if ticker and trade.ticker != ticker:
                continue
            if trade.status is TradeStatus.NEW:
                # заявка ещё не исполнена — уровни не применяем
                continue
            if trade.side is Side.BUY:
                if trade.stop_price and last_price <= trade.stop_price:
                    signals.append(ExitSignal(trade, "стоп-лосс", trade.stop_price))
                elif trade.take_price and last_price >= trade.take_price:
                    signals.append(ExitSignal(trade, "тейк-профит", trade.take_price))
            else:
                if trade.stop_price and last_price >= trade.stop_price:
                    signals.append(ExitSignal(trade, "стоп-лосс", trade.stop_price))
                elif trade.take_price and last_price <= trade.take_price:
                    signals.append(ExitSignal(trade, "тейк-профит", trade.take_price))
        return signals

    def stats(self) -> dict[str, float]:
        closed = [t for t in self.trades if t.status is TradeStatus.CLOSED and t.pnl is not None]
        wins = [t for t in closed if (t.pnl or 0) > 0]
        total = sum(t.pnl or 0 for t in closed)
        return {
            "closed": len(closed),
            "wins": len(wins),
            "winrate": (len(wins) / len(closed) * 100) if closed else 0.0,
            "pnl": total,
        }


def order_cost(price: float, lots: int, lot_size: int) -> float:
    return price * max(lots, 1) * max(lot_size, 1)
