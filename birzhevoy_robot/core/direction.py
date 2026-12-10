"""Направление сделки.

Сторона — тип, а не флаг по умолчанию: у всех функций, которые зависят от направления,
она обязательный первый аргумент. Забыть сторону нельзя — код не собрать.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional


class Direction(Enum):
    BUY = "BUY"
    SELL = "SELL"

    @property
    def bcs_code(self) -> str:
        """Код стороны в BCS: 1 — покупка, 2 — продажа."""
        return "1" if self is Direction.BUY else "2"

    @property
    def opposite(self) -> "Direction":
        return Direction.SELL if self is Direction.BUY else Direction.BUY

    @property
    def title(self) -> str:
        return "Покупка" if self is Direction.BUY else "Продажа"

    @property
    def arrow(self) -> str:
        """Стрелка для графика: покупка ждёт роста, продажа — падения."""
        return "↑" if self is Direction.BUY else "↓"

    @classmethod
    def from_bcs(cls, value: object) -> "Direction":
        return cls.BUY if str(value) == "1" else cls.SELL


def stop_for(direction: Direction, entry: float, points: float) -> float:
    """Цена стопа на заданном расстоянии в пунктах.

    Для покупки стоп ниже входа (защита от падения), для продажи — выше.
    """
    if entry <= 0:
        return 0.0
    if direction is Direction.BUY:
        return round(entry - points, 6)
    return round(entry + points, 6)


def take_for(direction: Direction, entry: float, points: float) -> float:
    """Цена тейка: для покупки выше входа, для продажи — ниже."""
    if entry <= 0:
        return 0.0
    if direction is Direction.BUY:
        return round(entry + points, 6)
    return round(entry - points, 6)


def distances(direction: Direction, entry: float,
              stop: Optional[float], take: Optional[float]) -> tuple[float, float]:
    """Расстояния до стопа и тейка в пунктах (0, если уровень не задан)."""
    if entry <= 0:
        return 0.0, 0.0
    risk = round(abs(entry - stop), 6) if stop else 0.0
    reward = round(abs(take - entry), 6) if take else 0.0
    return risk, reward


def valid_levels(direction: Direction, entry: float, stop: Optional[float],
                 take: Optional[float]) -> tuple[bool, str]:
    """Проверить, что уровни стоят с нужной стороны от входа.

    Пустой уровень допустим — значит, он просто не задан.
    """
    if entry <= 0:
        return False, "Не задана цена входа — не от чего считать стоп и тейк."
    if stop:
        if direction is Direction.BUY and stop >= entry:
            return False, "Для покупки стоп должен быть ниже цены входа."
        if direction is Direction.SELL and stop <= entry:
            return False, "Для продажи стоп должен быть выше цены входа."
    if take:
        if direction is Direction.BUY and take <= entry:
            return False, "Для покупки тейк должен быть выше цены входа."
        if direction is Direction.SELL and take >= entry:
            return False, "Для продажи тейк должен быть ниже цены входа."
    return True, ""
