"""Тело заявки — единственное место, где оно собирается.

Правило (спецификация §2.2): только документированные поля. Любое лишнее поле
живой /orders/sync отбивает ответом 422 REQUIRED_FIELD — именно так и появлялась
ошибка «orderId REQUIRED_FIELD», когда в тело добавляли orderId «на всякий случай».
"""

from __future__ import annotations

import uuid
from typing import Any, Optional

from ..core import Direction

REQUIRED_FIELDS = ("clientOrderId", "side", "orderType", "orderQuantity",
                   "ticker", "classCode")

ALLOWED_FIELDS = REQUIRED_FIELDS + ("price",)

MARKET = "1"
LIMIT = "2"


class OrderBodyError(ValueError):
    """Заявку нельзя собрать — данные некорректны."""


def order_type_code(limit: bool) -> str:
    return LIMIT if limit else MARKET


def build_order_body(*, direction: Direction, ticker: str, class_code: str,
                     quantity: int, limit: bool, price: Optional[float] = None,
                     client_order_id: Optional[str] = None) -> dict[str, Any]:
    """Собрать тело заявки по документации BCS."""
    ticker = (ticker or "").strip().upper()
    class_code = (class_code or "").strip()
    if not ticker:
        raise OrderBodyError("Не указан тикер")
    if not class_code:
        raise OrderBodyError("Не указан класс бумаги")
    if quantity <= 0:
        raise OrderBodyError("Количество должно быть больше нуля")
    body: dict[str, Any] = {
        "clientOrderId": client_order_id or str(uuid.uuid4()),
        "side": direction.bcs_code,
        "orderType": order_type_code(limit),
        "orderQuantity": int(quantity),
        "ticker": ticker,
        "classCode": class_code,
    }
    if limit:
        if price is None or price <= 0:
            raise OrderBodyError("Для лимитной заявки нужна цена больше нуля")
        body["price"] = round(float(price), 8)
    assert set(body) <= set(ALLOWED_FIELDS), "в тело попали поля вне контракта"
    return body


def validate_body(body: dict[str, Any]) -> None:
    """Страховка: тело не содержит полей вне контракта и содержит все обязательные."""
    extra = set(body) - set(ALLOWED_FIELDS)
    if extra:
        raise OrderBodyError(f"лишние поля в заявке: {', '.join(sorted(extra))}")
    missing = [field for field in REQUIRED_FIELDS if not body.get(field)]
    if missing:
        raise OrderBodyError(f"не хватает полей: {', '.join(missing)}")
    if body["orderType"] == LIMIT and to_float(body.get("price")) <= 0:
        raise OrderBodyError("у лимитной заявки должна быть цена")


def to_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
