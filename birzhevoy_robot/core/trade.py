"""Сделка: снимок решения пользователя и её жизненный цикл.

Уровни фиксируются при создании и никогда не пересчитываются формой — журнал
не может «поплыть» после того, как пользователь поменял поля.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional

from .direction import Direction, distances


class TradeStatus(Enum):
    SENT = "отправлена, статус неизвестен"   # брокер ещё не подтвердил ничего
    PENDING = "ждёт исполнения"
    ACTIVE = "в работе"
    CLOSING = "закрывается"
    CLOSED = "закрыта"
    REJECTED = "отклонена"
    CANCELLED = "отменена"

    @property
    def is_position(self) -> bool:
        """Статус означает реальную бумагу на счёте."""
        return self is TradeStatus.ACTIVE

    @property
    def is_unconfirmed(self) -> bool:
        """Статус «мы отправили, но подтверждения от брокера нет»."""
        return self in (TradeStatus.SENT, TradeStatus.PENDING)

    @property
    def is_finished(self) -> bool:
        return self in (TradeStatus.CLOSED, TradeStatus.REJECTED, TradeStatus.CANCELLED)


# какие переходы разрешены; всё остальное — ошибка логики, а не «редкий случай»
TRANSITIONS: dict[TradeStatus, set[TradeStatus]] = {
    # без подтверждения брокера сделка может только ждать или быть отклонённой
    # ACTIVE из SENT — когда исполнение подтвердил портфель, а не ответ заявки
    TradeStatus.SENT: {TradeStatus.PENDING, TradeStatus.ACTIVE, TradeStatus.REJECTED,
                       TradeStatus.CANCELLED},
    TradeStatus.PENDING: {TradeStatus.ACTIVE, TradeStatus.REJECTED, TradeStatus.CANCELLED},
    TradeStatus.ACTIVE: {TradeStatus.CLOSING, TradeStatus.CLOSED},
    TradeStatus.CLOSING: {TradeStatus.CLOSED, TradeStatus.ACTIVE},
    TradeStatus.CLOSED: set(),
    TradeStatus.REJECTED: set(),
    TradeStatus.CANCELLED: set(),
}


class TransitionError(ValueError):
    """Попытка перевести сделку в недопустимый статус."""


@dataclass
class Trade:
    direction: Direction
    ticker: str
    class_code: str
    lots: int
    lot_size: int
    entry_price: float
    stop_price: Optional[float] = None
    take_price: Optional[float] = None
    client_order_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    created_at: datetime = field(default_factory=datetime.now)
    status: TradeStatus = TradeStatus.SENT
    exit_price: Optional[float] = None
    exit_reason: str = ""
    # заявка на выход: её id фиксируется заранее, чтобы после перезапуска не дублировать выход
    exit_order_id: str = ""
    # фактическая цена исполнения входа (если брокер её сообщил)
    filled_price: float = 0.0
    message: str = ""
    account: str = ""
    # сколько бумаги было на счёте, когда ставили заявку (для сверки с портфелем)
    baseline_position: float = 0.0
    # исполнение подтверждено ответом /portfolio
    confirmed_by_portfolio: bool = False
    # расхождение с реальным счётом
    warning: str = ""
    # счёт разошёлся с ожиданием робота — позицию больше не контролируем
    drifted: bool = False
    commission_rate: float = 0.0004

    def __post_init__(self) -> None:
        if self.lots <= 0:
            raise ValueError("Количество лотов должно быть больше нуля")
        if self.lot_size <= 0:
            raise ValueError("Лотность должна быть больше нуля")
        if self.entry_price <= 0:
            raise ValueError("Цена входа должна быть больше нуля")
        # снимок уровней: дальше меняется только через явный API
        self.stop_at_entry = self.stop_price
        self.take_at_entry = self.take_price

    # --- количество и деньги -------------------------------------------------
    @property
    def quantity(self) -> int:
        """Количество в штуках — именно его ждёт биржа."""
        return int(self.lots) * int(self.lot_size)

    @property
    def notional(self) -> float:
        return self.quantity * self.entry_price

    @property
    def commission(self) -> float:
        return self.notional * self.commission_rate * 2

    @property
    def position_change(self) -> int:
        """Сколько бумаг эта сделка добавляет на счёт (+ покупка, − продажа)."""
        size = self.quantity
        return size if self.direction is Direction.BUY else -size

    # --- уровни (только снимок) ---------------------------------------------
    @property
    def stop(self) -> Optional[float]:
        return self.stop_at_entry

    @property
    def take(self) -> Optional[float]:
        return self.take_at_entry

    @property
    def risk_points(self) -> float:
        return distances(self.direction, self.entry_price, self.stop, self.take)[0]

    @property
    def reward_points(self) -> float:
        return distances(self.direction, self.entry_price, self.stop, self.take)[1]

    @property
    def risk_money(self) -> float:
        return self.risk_points * self.quantity

    @property
    def reward_money(self) -> float:
        return self.reward_points * self.quantity

    @property
    def rr(self) -> Optional[float]:
        if not self.risk_points or not self.reward_points:
            return None
        return self.reward_points / self.risk_points

    @property
    def entry_actual(self) -> float:
        """Цена входа, по которой реально исполнено (или заявленная, если ответа нет)."""
        return self.filled_price or self.entry_price

    # --- результат -----------------------------------------------------------
    def points_at(self, price: float) -> float:
        """Текущий результат в пунктах при заданной цене (для открытой позиции)."""
        if price <= 0:
            return 0.0
        diff = price - self.entry_actual
        return round(diff if self.direction is Direction.BUY else -diff, 6)

    def pnl_at(self, price: float) -> float:
        """Текущий результат в рублях при заданной цене (без комиссии закрытия)."""
        return round(self.points_at(price) * self.quantity - self.commission, 2)

    @property
    def pnl_points(self) -> Optional[float]:
        """Результат в пунктах — только для закрытой сделки."""
        if self.status is not TradeStatus.CLOSED or self.exit_price is None:
            return None
        diff = self.exit_price - self.entry_actual
        return round(diff if self.direction is Direction.BUY else -diff, 6)

    @property
    def pnl(self) -> Optional[float]:
        points = self.pnl_points
        if points is None:
            return None
        return round(points * self.quantity - self.commission, 2)

    @property
    def pnl_percent(self) -> Optional[float]:
        value = self.pnl
        if value is None or not self.notional:
            return None
        return value / self.notional * 100

    # --- жизненный цикл ------------------------------------------------------
    def can_move_to(self, status: TradeStatus) -> bool:
        return status in TRANSITIONS[self.status]

    def move_to(self, status: TradeStatus, *, message: str = "") -> None:
        """Перевести сделку в новый статус, проверив допустимость перехода."""
        if status is self.status:
            if message:
                self.message = message
            return
        if not self.can_move_to(status):
            raise TransitionError(
                f"{self.ticker}: нельзя перевести сделку из «{self.status.value}» "
                f"в «{status.value}»")
        self.status = status
        if message:
            self.message = message

    def close(self, exit_price: float, reason: str) -> None:
        """Закрыть сделку: фиксируем цену выхода и причину."""
        if exit_price <= 0:
            raise ValueError("Цена выхода должна быть больше нуля")
        self.move_to(TradeStatus.CLOSED, message=reason)
        self.exit_price = float(exit_price)
        self.exit_reason = reason
