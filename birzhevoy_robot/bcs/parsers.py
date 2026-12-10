"""Разбор ответов BCS во внутренние модели.

Здесь собраны все знания о том, как выглядит JSON сервиса: структуры ответа
на заявку, портфель, котировки, стакан, ленту и свечи. Один файл — одно место,
где можно поправить разбор, не задевая ни торговлю, ни интерфейс.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from ..core import (Account, Direction, Holding, add_money, merged_holdings,
                   status_from_order)
from .models import Candle, Instrument, Level, OrderBook, OrderReport, Quote, TapeTrade

MSK = timezone(timedelta(hours=3))


# --- мелочи ------------------------------------------------------------------
def to_float(value: Any, default: float = 0.0) -> float:
    try:
        if isinstance(value, bool):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def to_int(value: Any, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def nested_value(value: Any) -> float:
    """Деньги приходят либо числом, либо объектом {type: "T1", value: 1234.5}."""
    if isinstance(value, dict):
        return to_float(value.get("value"))
    return to_float(value)


def parse_time(raw: Any) -> Optional[datetime]:
    if not raw:
        return None
    if isinstance(raw, datetime):
        return raw
    # время может прийти секундами эпохи — это нормальный ответ API, а не мусор
    if isinstance(raw, (int, float)) or str(raw).strip().isdigit():
        try:
            return datetime.fromtimestamp(float(raw), MSK)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(raw).strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=MSK)


def first_list(payload: Any, keys: Iterable[str]) -> list[dict]:
    """Достать список объектов из ответа: список, data, instruments, orders и т. п."""
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in keys:
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        for key in ("data", "items"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    return []


def unwrap(payload: Any) -> dict:
    """Ответ может быть объектом, списком из одного объекта или {data: {...}}."""
    if isinstance(payload, list) and payload and isinstance(payload[0], dict):
        return payload[0]
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, dict):
            return data
        if isinstance(data, list) and data and isinstance(data[0], dict):
            return data[0]
        return payload
    return {}


# --- рыночные данные ---------------------------------------------------------
def parse_quote(item: dict) -> Optional[Quote]:
    ticker = str(item.get("ticker") or "").strip().upper()
    if not ticker:
        return None
    return Quote(
        ticker=ticker,
        class_code=str(item.get("classCode") or ""),
        bid=to_float(item.get("bid")),
        ask=to_float(item.get("offer") if item.get("offer") is not None else item.get("ask")),
        last=to_float(item.get("last")),
        open=to_float(item.get("open")),
        close=to_float(item.get("close")),
        high=to_float(item.get("high")),
        low=to_float(item.get("low")),
        change=to_float(item.get("change")),
        change_rate=to_float(item.get("changeRate")),
        time=parse_time(item.get("dateTime")),
    )


def parse_quotes(payload: Any) -> dict[str, Quote]:
    result: dict[str, Quote] = {}
    for item in first_list(payload, ("quotes", "instruments")):
        quote = parse_quote(item)
        if quote:
            result[quote.ticker] = quote
    if not result:
        quote = parse_quote(unwrap(payload))
        if quote:
            result[quote.ticker] = quote
    return result


def parse_order_book(payload: Any, ticker: str = "", class_code: str = "") -> OrderBook:
    data = unwrap(payload)
    book = OrderBook(ticker=str(data.get("ticker") or ticker).upper(),
                     class_code=str(data.get("classCode") or class_code),
                     updated_at=parse_time(data.get("dateTime")))
    for side, target in (("bids", book.bids), ("asks", book.asks)):
        for level in data.get(side) or []:
            if isinstance(level, dict):
                target.append(Level(to_float(level.get("price")), to_float(level.get("quantity"))))
    book.bids.sort(key=lambda level: level.price, reverse=True)
    book.asks.sort(key=lambda level: level.price)
    return book


def parse_tape(payload: Any) -> list[TapeTrade]:
    items = first_list(payload, ("trades", "lastTrades"))
    if not items and isinstance(payload, dict) and payload.get("price") is not None:
        items = [payload]
    trades = [
        TapeTrade(price=to_float(item.get("price")), quantity=to_float(item.get("quantity")),
                  side=str(item.get("side") or "").upper(),
                  time=parse_time(item.get("dateTime") or item.get("time")),
                  volume=to_float(item.get("volume")))
        for item in items
    ]
    trades.sort(key=lambda trade: trade.time or datetime.min.replace(tzinfo=MSK), reverse=True)
    return trades


def parse_candles(payload: Any) -> list[Candle]:
    candles = []
    for bar in first_list(payload, ("bars", "candles")):
        moment = parse_time(bar.get("time") or bar.get("dateTime") or bar.get("date"))
        if moment is None:
            continue
        candles.append(Candle(time=moment.astimezone(MSK), open=to_float(bar.get("open")),
                              high=to_float(bar.get("high")), low=to_float(bar.get("low")),
                              close=to_float(bar.get("close")), volume=to_float(bar.get("volume"))))
    candles.sort(key=lambda candle: candle.time)
    return candles


def parse_instrument(item: dict) -> Instrument:
    return Instrument(
        ticker=str(item.get("ticker") or "").upper(),
        class_code=str(item.get("classCode") or ""),
        name=str(item.get("name") or item.get("shortName") or ""),
        lot_size=max(to_int(item.get("lotSize") or item.get("ratioQuantity"), 1), 1),
        min_step=to_float(item.get("minStep") or item.get("minimumStep"), 0.01) or 0.01,
        scale=to_int(item.get("scale"), 2),
    )


def parse_instruments(payload: Any) -> dict[str, Instrument]:
    result = {}
    for item in first_list(payload, ("instruments",)):
        instrument = parse_instrument(item)
        if instrument.ticker:
            result[instrument.ticker] = instrument
    return result


# --- заявки ------------------------------------------------------------------
def parse_order(payload: Any, *, client_order_id: str = "") -> OrderReport:
    data = unwrap(payload)
    return OrderReport(
        client_order_id=str(data.get("clientOrderId") or client_order_id),
        # статус мог прийти строкой в status или цифрой в orderStatus
        status=status_from_order(data),
        order_quantity=to_int(data.get("orderQuantity")),
        filled_quantity=to_int(data.get("filledQuantity") or data.get("executedQuantity")),
        price=to_float(data.get("price")),
        average_price=to_float(data.get("averagePrice")),
        ticker=str(data.get("ticker") or "").upper(),
        class_code=str(data.get("classCode") or ""),
        side=str(data.get("side") or ""),
        created_at=str(data.get("createdAt") or ""),
        raw=data,
    )


def parse_orders(payload: Any) -> list[OrderReport]:
    return [parse_order(item) for item in first_list(payload, ("orders",))]


# --- счёт --------------------------------------------------------------------
def _holding(item: dict) -> Optional[Holding]:
    ticker = str(item.get("ticker") or item.get("baseAssetTicker") or "").strip().upper()
    if not ticker or ticker in {"RUB", "USD", "EUR"}:
        return None
    quantity = abs(nested_value(item.get("quantity")))
    lot_size = max(to_int(item.get("ratioQuantity") or item.get("lotSize"), 1), 1)
    current = to_float(item.get("currentPrice"))
    average = to_float(item.get("balancePrice") or item.get("averagePrice") or item.get("openPrice"))
    value = to_float(item.get("currentValueRub")) or to_float(item.get("currentValue"))
    cost = to_float(item.get("balanceValueRub")) or to_float(item.get("balanceValue"))
    if not value and current:
        value = current * quantity
    if not cost and average:
        cost = average * quantity
    if not current and quantity:
        current = value / quantity
    return Holding(
        ticker=ticker,
        quantity=quantity,
        lot_size=lot_size,
        average_price=average,
        current_price=current,
        value_rub=value,
        cost_rub=cost,
        name=str(item.get("displayName") or item.get("shortName") or ""),
        class_code=str(item.get("board") or item.get("classCode") or ""),
    )


def parse_account(payload: Any, *, cash_free: float = 0.0, cash_blocked: float = 0.0,
                  cash_total: float = 0.0, fetched_at: str = "") -> Account:
    """Портфель: деньги без двойного счёта, бумаги — по одной позиции на тикер."""
    rows = payload if isinstance(payload, list) else first_list(payload, ("positions", "portfolio"))
    accounts: set[str] = set()
    money: dict[str, float] = {}
    holdings: list[Holding] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        account = str(row.get("account") or "")
        if account:
            accounts.add(account)
        kind = str(row.get("type") or "").lower()
        if kind.startswith("money"):
            currency = str(row.get("currencyCode") or row.get("currency") or "RUB")
            value = (to_float(row.get("currentValueRub")) or to_float(row.get("currentValue"))
                     or nested_value(row.get("quantity")) or to_float(row.get("balanceValueRub")))
            add_money(money, currency, value)
        elif kind.startswith(("depolimit", "futuresholding")):
            holding = _holding(row)
            if holding and holding.quantity:
                holdings.append(holding)
    merged = merged_holdings(holdings)
    total = cash_total or max(money.values(), default=0.0)
    return Account(
        holdings=merged,
        cash_free=cash_free or total,
        cash_blocked=cash_blocked,
        cash_total=total,
        accounts=sorted(accounts),
        loaded=True,
        fetched_at=fetched_at,
    )


def parse_limits(payload: Any) -> tuple[float, float, float]:
    """(свободно, заблокировано, всего) по сервису «Лимиты»."""
    data = unwrap(payload)
    rows = data.get("moneyLimits") or data.get("moneyLimit") or []
    free = blocked = total = 0.0
    for row in rows:
        if not isinstance(row, dict):
            continue
        row_free = (to_float(row.get("free")) or to_float(row.get("openBalance"))
                    or nested_value(row.get("quantity")))
        row_blocked = to_float(row.get("locked") or row.get("blocked"))
        row_total = to_float(row.get("currentBalance")) or (row_free + row_blocked)
        free = max(free, row_free)
        blocked = max(blocked, row_blocked)
        total = max(total, row_total)
    return free, blocked, total


def direction_from_side(side: Any) -> Direction:
    return Direction.from_bcs(side)
