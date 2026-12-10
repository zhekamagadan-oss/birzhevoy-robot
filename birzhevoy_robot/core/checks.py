"""Проверки перед отправкой заявки и разбор ответа брокера.

Смысл: пользователь должен узнать «нельзя, потому что…» до запроса на биржу,
а не расшифровывать 422 после него.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .account import Account
from .direction import Direction


@dataclass
class Verdict:
    ok: bool
    reason: str = ""

    def __bool__(self) -> bool:
        return self.ok


def check_order(direction: Direction, ticker: str, quantity: int, price: float,
                account: Optional[Account]) -> Verdict:
    """Можно ли выполнить заявку на этом счёте.

    Нет данных о счёте — не мешаем торговать (лучше показать честно «данные
    не загружены», чем запретить операцию из-за неизвестности).
    """
    if quantity <= 0:
        return Verdict(False, "Количество должно быть больше нуля.")
    if price <= 0:
        return Verdict(False, "Не известна цена — не могу посчитать сумму заявки.")
    if account is None or not account.loaded:
        return Verdict(True)

    if direction is Direction.SELL:
        have = account.position(ticker)
        if have <= 0:
            return Verdict(False, f"На счёте нет бумаг {ticker} — продавать нечего.")
        if quantity > have:
            return Verdict(False, f"На счёте {have:.0f} шт {ticker}, а в заявке "
                                  f"{quantity} шт. Уменьшите количество.")
        return Verdict(True)

    cost = price * quantity
    if account.cash_free and cost > account.cash_free + 0.5:
        return Verdict(False, f"Не хватает денег: нужно {cost:,.2f} ₽, свободно "
                              f"{account.cash_free:,.2f} ₽".replace(",", " "))
    return Verdict(True)


STATUS_TEXT = {
    "1": "отменена",
    "2": "исполнена",
    "3": "активна (в стакане)",
    "4": "исполнена частично",
    "0": "новая",
    "5": "заменена",
    "10": "ожидает подтверждения",
    "11": "исполнена",
}

REJECTED_STATUSES = {"1", "4"}


def describe_status(status: object) -> str:
    """Статус заявки BCS человеческим языком. 1 — отменена, 2 — исполнена, 3 — активна."""
    return STATUS_TEXT.get(str(status), f"неизвестный статус {status}" if status else "нет статуса")


def _filled_quantity(item: dict) -> int:
    for key in ("filledQuantity", "executedQuantity", "filled", "quantityExecuted"):
        value = item.get(key)
        if value:
            try:
                return int(float(value))
            except (TypeError, ValueError):
                continue
    return 0


def is_rejected(status: object) -> bool:
    return str(status) in REJECTED_STATUSES


def is_filled(status: object, filled_quantity: int) -> bool:
    return filled_quantity > 0 or str(status) in {"2", "11"}


def status_from_order(item: dict) -> str:
    """Код статуса заявки, разобранный по документации БКС.

    В разных методах одного и того же API код приходит либо строкой в `status`,
    либо цифрой в `orderStatus`/`state`. Отсюда одно правило на весь проект.
    """
    for key in ("status", "orderStatus", "state"):
        value = item.get(key)
        if value not in (None, ""):
            return str(value)
    return ""


def confirmed_fill(item: dict) -> tuple[bool, int]:
    """Брокер подтвердил исполнение?

    Только явное «исполнена» (2/11) или положительное исполненное количество.
    Пустой ответ, «принята» или неизвестный код — **не** исполнение.
    """
    filled = _filled_quantity(item)
    return is_filled(status_from_order(item), filled), filled


def is_unconfirmed(item: dict) -> bool:
    """Ответ без статуса: заявка могла уйти, но результата мы не знаем."""
    status = status_from_order(item)
    return not status and _filled_quantity(item) <= 0
