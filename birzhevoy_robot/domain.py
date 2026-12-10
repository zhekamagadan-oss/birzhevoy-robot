"""Независимые от GUI правила расчёта и проверки торговой заявки."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from uuid import uuid4


def dec(value: object) -> Decimal:
    try:
        return Decimal(str(value))
    except Exception:
        return Decimal("0")


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"

    @property
    def title(self) -> str:
        return "Покупка" if self is Side.BUY else "Продажа"

    @property
    def api_code(self) -> str:
        return "1" if self is Side.BUY else "2"

    @property
    def opposite(self) -> "Side":
        return Side.SELL if self is Side.BUY else Side.BUY


class OrderType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"

    @property
    def api_code(self) -> str:
        return "1" if self is OrderType.MARKET else "2"

    @property
    def title(self) -> str:
        return "Рыночная" if self is OrderType.MARKET else "Лимитная"


class OrderState(str, Enum):
    NEW = "Новая"
    ACTIVE = "В стакане"
    PARTIAL = "Исполнена частично"
    FILLED = "Исполнена"
    CANCELLED = "Отменена"
    REJECTED = "Отклонена"
    UNKNOWN = "Статус уточняется"


def state_from_bcs(value: object) -> OrderState:
    return {
        "0": OrderState.NEW,
        "1": OrderState.CANCELLED,
        "2": OrderState.FILLED,
        "3": OrderState.ACTIVE,
        "4": OrderState.PARTIAL,
        "5": OrderState.CANCELLED,
        "10": OrderState.NEW,
        "11": OrderState.FILLED,
    }.get(str(value or ""), OrderState.UNKNOWN)


@dataclass(frozen=True)
class Instrument:
    ticker: str
    name: str
    lot_size: int = 1
    class_code: str = "TQBR"
    tick_size: Decimal = Decimal("0.01")

    def __post_init__(self) -> None:
        if self.lot_size < 1:
            raise ValueError("Размер лота должен быть не меньше одного")
        if dec(self.tick_size) <= 0:
            raise ValueError("Шаг цены должен быть больше нуля")
        object.__setattr__(self, "ticker", self.ticker.upper().strip())
        object.__setattr__(self, "tick_size", dec(self.tick_size))


@dataclass
class Quote:
    ticker: str
    last: Decimal = Decimal("0")
    bid: Decimal = Decimal("0")
    ask: Decimal = Decimal("0")
    change_pct: Decimal = Decimal("0")
    updated_at: str = ""

    @property
    def executable_price(self) -> Decimal:
        """Оценка цены для проверки заявки, а не обещание цены исполнения."""
        if self.last <= 0:
            return Decimal("0")
        if self.bid > 0 and self.ask > 0:
            return self.ask if self.last >= (self.bid + self.ask) / 2 else self.bid
        return self.ask or self.bid or self.last

    def price_for(self, side: Side) -> Decimal:
        if side is Side.BUY:
            return self.ask or self.last
        return self.bid or self.last


@dataclass
class OrderDraft:
    ticker: str
    side: Side
    order_type: OrderType
    lots: int
    price: Decimal = Decimal("0")
    stop_price: Decimal | None = None
    take_price: Decimal | None = None
    client_order_id: str = field(default_factory=lambda: str(uuid4()))

    @property
    def quantity(self) -> int:
        return self.lots

    def shares(self, instrument: Instrument) -> int:
        return self.lots * instrument.lot_size

    def estimated_price(self, quote: Quote) -> Decimal:
        return (
            self.price
            if self.order_type is OrderType.LIMIT
            else quote.price_for(self.side)
        )

    def notional(self, instrument: Instrument, quote: Quote) -> Decimal:
        return self.estimated_price(quote) * self.shares(instrument)

    def estimated_risk(self, instrument: Instrument, quote: Quote) -> Decimal:
        if self.stop_price is None:
            return Decimal("0")
        return abs(self.estimated_price(quote) - self.stop_price) * self.shares(
            instrument
        )


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    message: str = ""
    estimated_price: Decimal = Decimal("0")
    notional: Decimal = Decimal("0")
    quantity: int = 0


def round_to_tick(price: object, tick_size: object) -> Decimal:
    price_d, tick_d = dec(price), dec(tick_size)
    if tick_d <= 0:
        return price_d
    ticks = (price_d / tick_d).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return (ticks * tick_d).quantize(Decimal("0.000001"))


def validate_order(
    draft: OrderDraft,
    instrument: Instrument,
    quote: Quote,
    *,
    cash_available: Decimal | None = None,
    shares_available: int | None = None,
    can_trade: bool = True,
) -> ValidationResult:
    """Preflight заявки. Не заменяет проверки брокера и биржи."""
    if not can_trade:
        return ValidationResult(False, "У токена нет права выставлять заявки.")
    if draft.ticker.upper() != instrument.ticker:
        return ValidationResult(
            False, "Тикер заявки не совпадает с выбранным инструментом."
        )
    if draft.lots < 1:
        return ValidationResult(False, "Количество лотов должно быть не меньше одного.")

    qty = draft.shares(instrument)
    price = draft.estimated_price(quote)
    if price <= 0:
        return ValidationResult(False, "Нет актуальной цены для расчёта заявки.")
    if draft.order_type is OrderType.LIMIT:
        normalized = round_to_tick(draft.price, instrument.tick_size)
        if normalized != draft.price:
            return ValidationResult(
                False,
                f"Цена должна соответствовать шагу {instrument.tick_size}; ближайшая цена — {normalized}.",
                normalized,
                normalized * qty,
                qty,
            )

    for label, level in (("стоп", draft.stop_price), ("тейк", draft.take_price)):
        if level is not None and level <= 0:
            return ValidationResult(
                False, f"Цена уровня «{label}» должна быть больше нуля."
            )
    reference = price
    if draft.stop_price is not None:
        if draft.side is Side.BUY and draft.stop_price >= reference:
            return ValidationResult(
                False, "Для покупки стоп должен быть ниже цены входа."
            )
        if draft.side is Side.SELL and draft.stop_price <= reference:
            return ValidationResult(
                False, "Для продажи стоп должен быть выше цены входа."
            )
    if draft.take_price is not None:
        if draft.side is Side.BUY and draft.take_price <= reference:
            return ValidationResult(
                False, "Для покупки тейк должен быть выше цены входа."
            )
        if draft.side is Side.SELL and draft.take_price >= reference:
            return ValidationResult(
                False, "Для продажи тейк должен быть ниже цены входа."
            )
    if draft.stop_price is not None and draft.take_price is not None:
        risk = abs(reference - draft.stop_price)
        reward = abs(draft.take_price - reference)
        if risk > 0 and reward / risk > 50:
            return ValidationResult(
                False, "Проверьте уровни: соотношение риска к цели больше 50:1."
            )

    notional = price * qty
    if (
        draft.side is Side.BUY
        and cash_available is not None
        and notional > cash_available
    ):
        return ValidationResult(
            False,
            f"Недостаточно свободных средств: нужно около {notional:.2f} ₽, доступно {cash_available:.2f} ₽.",
            price,
            notional,
            qty,
        )
    if (
        draft.side is Side.SELL
        and shares_available is not None
        and qty > shares_available
    ):
        return ValidationResult(
            False,
            f"Недостаточно бумаг: нужно {qty} шт., доступно {shares_available} шт.",
            price,
            notional,
            qty,
        )
    return ValidationResult(True, "Проверка пройдена.", price, notional, qty)


def protective_levels(
    side: Side,
    entry: Decimal,
    stop_percent: Decimal | None = None,
    take_percent: Decimal | None = None,
) -> tuple[Decimal | None, Decimal | None]:
    """Рассчитать отображаемые уровни от цены входа."""
    stop = take = None
    if stop_percent is not None and stop_percent > 0:
        stop = (
            entry * (Decimal("1") - stop_percent / 100)
            if side is Side.BUY
            else entry * (Decimal("1") + stop_percent / 100)
        )
    if take_percent is not None and take_percent > 0:
        take = (
            entry * (Decimal("1") + take_percent / 100)
            if side is Side.BUY
            else entry * (Decimal("1") - take_percent / 100)
        )
    return stop, take
