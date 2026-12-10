"""Изолированный REST/OAuth-клиент BCS Trade API.

Токен хранится только в экземпляре клиента. Торговые POST не повторяются после
сетевого тайм-аута; результат уточняется по clientOrderId.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import requests

from . import config
from .domain import Instrument, OrderDraft, OrderState, OrderType, dec, state_from_bcs

MSK = timezone(timedelta(hours=3))


class BcsError(RuntimeError):
    def __init__(
        self, message: str, *, status: int | None = None, uncertain: bool = False
    ):
        super().__init__(message)
        self.status = status
        self.uncertain = uncertain


@dataclass
class BookLevel:
    price: Decimal
    quantity: Decimal


@dataclass
class OrderBook:
    ticker: str
    bids: list[BookLevel] = field(default_factory=list)
    asks: list[BookLevel] = field(default_factory=list)
    updated_at: str = ""


@dataclass
class Candle:
    time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


@dataclass
class TapeTrade:
    time: datetime
    price: Decimal
    quantity: Decimal
    side: str


@dataclass
class Holding:
    ticker: str
    name: str
    quantity: int
    lot_size: int
    average_price: Decimal
    last_price: Decimal
    market_value: Decimal
    pnl: Decimal


@dataclass
class Portfolio:
    cash_free: Decimal = Decimal("0")
    cash_total: Decimal = Decimal("0")
    cash_blocked: Decimal = Decimal("0")
    holdings: list[Holding] = field(default_factory=list)
    accounts: list[str] = field(default_factory=list)
    received_at: str = ""

    @property
    def securities_value(self) -> Decimal:
        return sum((row.market_value for row in self.holdings), Decimal("0"))

    @property
    def total_value(self) -> Decimal:
        return self.cash_total + self.securities_value


@dataclass
class OrderReport:
    client_order_id: str
    ticker: str
    side: str
    quantity: int
    filled_quantity: int
    price: Decimal
    average_price: Decimal
    state: OrderState
    raw_status: str = ""
    message: str = ""


class BcsClient:
    """Один экземпляр клиента соответствует одному refresh-токену и его scope."""

    def __init__(
        self,
        refresh_token: str,
        *,
        write_access: bool = True,
        timeout: float = 12.0,
        session: requests.Session | None = None,
    ) -> None:
        self._refresh_token = refresh_token.strip()
        self._client_id = "trade-api-write" if write_access else "trade-api-read"
        self.write_access = write_access
        self._timeout = timeout
        self._session = session or requests.Session()
        self._session.headers.update(
            {
                "Accept": "application/json",
                "User-Agent": f"BirzhevoyRobot/{config.APP_VERSION}",
            }
        )
        self._access_token = ""
        self._access_expiry = 0.0
        self._last_call = 0.0
        self._lock = threading.RLock()

    def clear(self) -> None:
        """Убрать токены из живого клиента при отключении."""
        with self._lock:
            self._refresh_token = ""
            self._access_token = ""
            self._access_expiry = 0.0
            self._session.close()

    def access_token(self, *, force: bool = False) -> str:
        with self._lock:
            if not self._refresh_token:
                raise BcsError("Сначала подключите счёт БКС.")
            if (
                self._access_token
                and not force
                and time.time() < self._access_expiry - 60
            ):
                return self._access_token
            self._throttle()
            try:
                response = self._session.post(
                    config.TOKEN_URL,
                    data={
                        "grant_type": "refresh_token",
                        "client_id": self._client_id,
                        "refresh_token": self._refresh_token,
                    },
                    timeout=self._timeout,
                )
            except requests.RequestException as exc:
                raise BcsError(_network_message(exc, "авторизацией БКС")) from exc
            payload = _response_json(response)
            if response.status_code != 200:
                code = (
                    str(payload.get("error") or payload.get("code") or "")
                    if isinstance(payload, dict)
                    else ""
                )
                detail = (
                    str(
                        payload.get("error_description") or payload.get("message") or ""
                    )
                    if isinstance(payload, dict)
                    else ""
                )
                hints = {
                    "invalid_grant": "БКС не принял refresh-токен: проверьте, что скопирован полный токен и он не отозван/не истёк.",
                    "invalid_client": "БКС не принял client_id; проверьте тип выпущенного токена.",
                    "unauthorized_client": "Для выбранного типа доступа токен не разрешён.",
                }
                hint = hints.get(code, "Не удалось авторизоваться в БКС.")
                suffix = f" — {detail or code}" if detail or code else ""
                raise BcsError(
                    f"{hint} HTTP {response.status_code}{suffix}",
                    status=response.status_code,
                )
            if not isinstance(payload, dict) or not payload.get("access_token"):
                raise BcsError("Ответ авторизации БКС не содержит access_token.")
            self._access_token = str(payload["access_token"])
            try:
                ttl = max(int(payload.get("expires_in", 86400)), 60)
            except (TypeError, ValueError):
                ttl = 86400
            self._access_expiry = time.time() + ttl
            return self._access_token

    def check_connection(self) -> Portfolio:
        """Проверка токена и чтение портфеля; не выставляет заявок."""
        self.access_token(force=True)
        return self.portfolio()

    def _throttle(self) -> None:
        wait = 0.12 - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict | None = None,
        body: dict | None = None,
    ) -> Any:
        """Один REST-вызов; POST заявки не повторяется после неопределённого ответа."""
        with self._lock:
            for auth_try in range(2):
                token = self.access_token()
                self._throttle()
                try:
                    response = self._session.request(
                        method,
                        url,
                        params=params,
                        json=body,
                        headers={"Authorization": f"Bearer {token}"},
                        timeout=self._timeout,
                    )
                except requests.RequestException as exc:
                    raise BcsError(
                        _network_message(exc, "BCS Trade API"),
                        uncertain=method.upper() == "POST",
                    ) from exc
                if response.status_code == 401 and auth_try == 0:
                    self.access_token(force=True)
                    if method.upper() == "POST" and "/orders" in url:
                        raise BcsError(
                            "БКС вернул 401 на торговый POST. Заявка не отправлялась повторно; "
                            "проверьте авторизацию и список заявок.",
                            status=401,
                        )
                    continue
                payload = _response_json(response)
                if response.status_code >= 400:
                    raise BcsError(
                        _http_message(response.status_code, payload),
                        status=response.status_code,
                    )
                return payload if payload is not None else {}
        raise BcsError("Не удалось выполнить запрос к BCS Trade API.")

    def quote(self, instruments: list[Instrument]) -> dict[str, dict[str, Any]]:
        body = {
            "instruments": [
                {"ticker": item.ticker, "classCode": item.class_code}
                for item in instruments
            ]
        }
        payload = self._request("POST", f"{config.MARKET_URL}/quotes", body=body)
        rows = _list_from(payload, ("quotes", "instruments", "data", "items"))
        if not rows and isinstance(payload, dict) and payload.get("ticker"):
            rows = [payload]
        return {str(row["ticker"]).upper(): row for row in rows if row.get("ticker")}

    def candles(
        self, instrument: Instrument, timeframe: str = "M5", bars: int = 220
    ) -> list[Candle]:
        tf = timeframe.upper()
        minutes = {
            "M1": 1,
            "M5": 5,
            "M15": 15,
            "M30": 30,
            "H1": 60,
            "H4": 240,
            "D": 1440,
        }.get(tf, 5)
        end = datetime.now(MSK)
        span = minutes * min(max(bars * 2, 120), 1400)
        start = end - timedelta(minutes=span)
        payload = self._request(
            "GET",
            f"{config.MARKET_URL}/candles-chart",
            params={
                "classCode": instrument.class_code,
                "ticker": instrument.ticker,
                "startDate": _iso_msk(start),
                "endDate": _iso_msk(end),
                "timeFrame": tf,
            },
        )
        result = []
        for row in _list_from(payload, ("bars", "candles", "data", "items")):
            stamp = _parse_datetime(
                row.get("time") or row.get("dateTime") or row.get("date")
            )
            if stamp is None:
                continue
            result.append(
                Candle(
                    stamp,
                    dec(row.get("open")),
                    dec(row.get("high")),
                    dec(row.get("low")),
                    dec(row.get("close")),
                    dec(row.get("volume")),
                )
            )
        return sorted(result, key=lambda row: row.time)[-bars:]

    def order_book(self, instrument: Instrument, depth: int = 20) -> OrderBook:
        payload = self._request(
            "GET",
            f"{config.MARKET_URL}/order-book",
            params={
                "classCode": instrument.class_code,
                "ticker": instrument.ticker,
                "depth": depth,
            },
        )
        data = (
            payload.get("data")
            if isinstance(payload, dict) and isinstance(payload.get("data"), dict)
            else payload
        )
        data = data if isinstance(data, dict) else {}
        bids = [
            _book_level(row) for row in data.get("bids", []) if isinstance(row, dict)
        ]
        asks = [
            _book_level(row) for row in data.get("asks", []) if isinstance(row, dict)
        ]
        return OrderBook(
            instrument.ticker,
            sorted(
                (row for row in bids if row.price > 0),
                key=lambda row: row.price,
                reverse=True,
            ),
            sorted((row for row in asks if row.price > 0), key=lambda row: row.price),
            str(data.get("dateTime") or ""),
        )

    def last_trades(self, instrument: Instrument) -> list[TapeTrade]:
        payload = self._request(
            "POST",
            f"{config.MARKET_URL}/last-trades",
            body={"ticker": instrument.ticker, "classCode": instrument.class_code},
        )
        rows = _list_from(payload, ("trades", "lastTrades", "data", "items"))
        if not rows and isinstance(payload, dict) and payload.get("price") is not None:
            rows = [payload]
        result = []
        for row in rows:
            stamp = _parse_datetime(row.get("dateTime") or row.get("time"))
            if stamp:
                result.append(
                    TapeTrade(
                        stamp,
                        dec(row.get("price")),
                        dec(row.get("quantity")),
                        str(row.get("side") or "").upper(),
                    )
                )
        return sorted(result, key=lambda row: row.time, reverse=True)

    def instruments(self, tickers: list[str]) -> list[dict[str, Any]]:
        payload = self._request(
            "POST",
            f"{config.INFO_URL}/instruments/by-tickers",
            params={"size": max(100, len(tickers))},
            body={
                "tickers": [item.strip().upper() for item in tickers if item.strip()]
            },
        )
        return _list_from(payload, ("instruments", "data", "items"))

    def portfolio(self) -> Portfolio:
        payload = self._request("GET", config.PORTFOLIO_URL)
        rows = _list_from(payload, ("data", "portfolio", "positions", "items"))
        if isinstance(payload, list):
            rows = [row for row in payload if isinstance(row, dict)]
        result = Portfolio(received_at=datetime.now(MSK).isoformat(timespec="seconds"))
        money: dict[tuple[str, str], Decimal] = {}
        positions: dict[str, Holding] = {}
        accounts: set[str] = set()
        for row in rows:
            account = str(row.get("account") or "")
            if account:
                accounts.add(account)
            row_type = str(row.get("type") or "").lower()
            if row_type.startswith("money"):
                currency = str(row.get("currencyCode") or row.get("currency") or "RUB")
                exchange = str(row.get("exchange") or "")
                value = (
                    _money(row.get("currentValueRub"))
                    or _money(row.get("currentValue"))
                    or _money(row.get("quantity"))
                )
                if value:
                    key = (exchange, currency)
                    money[key] = max(money.get(key, Decimal("0")), value)
                continue
            if not (row_type.startswith("depolimit") or row_type == "futuresholding"):
                continue
            ticker = str(row.get("ticker") or row.get("baseAssetTicker") or "").upper()
            if not ticker or ticker == "RUB":
                continue
            quantity = int(abs(_money(row.get("quantity"))))
            if not quantity:
                continue
            lot_size = max(
                1, int(_money(row.get("ratioQuantity") or row.get("lotSize") or 1))
            )
            current = _money(row.get("currentPrice"))
            average = _money(
                row.get("balancePrice")
                or row.get("averagePrice")
                or row.get("openPrice")
            )
            value = (
                _money(row.get("currentValueRub"))
                or _money(row.get("currentValue"))
                or current * quantity
            )
            pnl = _money(row.get("unrealizedPL")) or (
                value - average * quantity if average else Decimal("0")
            )
            holding = Holding(
                ticker=ticker,
                name=str(row.get("displayName") or row.get("shortName") or ticker),
                quantity=quantity,
                lot_size=lot_size,
                average_price=average,
                last_price=current or (value / quantity if quantity else Decimal("0")),
                market_value=value,
                pnl=pnl,
            )
            previous = positions.get(ticker)
            # depoLimit и depoLimitAcquisition могут описывать одну позицию.
            if previous is None or holding.market_value > previous.market_value:
                positions[ticker] = holding
        result.cash_total = sum(money.values(), Decimal("0"))
        result.cash_free = result.cash_total
        result.accounts = sorted(accounts)
        result.holdings = sorted(
            positions.values(), key=lambda row: row.market_value, reverse=True
        )
        try:
            limits = self._request("GET", config.LIMITS_URL)
            data = limits.get("data", limits) if isinstance(limits, dict) else {}
            money_rows = data.get("moneyLimits", []) if isinstance(data, dict) else []
            free_values, locked_values, total_values = [], [], []
            for row in money_rows if isinstance(money_rows, list) else []:
                if not isinstance(row, dict):
                    continue
                free = (
                    _money(row.get("free"))
                    or _money(row.get("openBalance"))
                    or _money(row.get("quantity"))
                )
                locked = _money(row.get("locked")) or _money(row.get("blocked"))
                total = _money(row.get("currentBalance")) or free + locked
                free_values.append(free)
                locked_values.append(locked)
                total_values.append(total)
            if free_values:
                result.cash_free = max(free_values)
                result.cash_blocked = max(locked_values or [Decimal("0")])
                result.cash_total = max(
                    total_values or [result.cash_free + result.cash_blocked]
                )
        except BcsError:
            # /portfolio остаётся полезным, если сервис лимитов временно недоступен.
            pass
        return result

    def orders(self) -> list[OrderReport]:
        payload = self._request("GET", f"{config.OPERATIONS_URL}/orders")
        rows = _list_from(payload, ("orders", "data", "items"))
        if isinstance(payload, dict) and payload.get("clientOrderId"):
            rows = [payload]
        return [_order_report(row) for row in rows]

    def place_order(self, draft: OrderDraft, instrument: Instrument) -> OrderReport:
        if not self.write_access:
            raise BcsError(
                "Подключён токен только для чтения. Нужен scope trade-api-write."
            )
        body: dict[str, Any] = {
            "clientOrderId": draft.client_order_id or str(uuid.uuid4()),
            "side": draft.side.api_code,
            "orderType": draft.order_type.api_code,
            "orderQuantity": draft.shares(instrument),
            "ticker": instrument.ticker,
            "classCode": instrument.class_code,
        }
        if draft.order_type is OrderType.LIMIT:
            body["price"] = float(draft.price)

        try:
            payload = self._request(
                "POST", f"{config.OPERATIONS_URL}/orders/sync", body=body
            )
        except BcsError as exc:
            # Только 404/405 говорят, что sync-маршрут отсутствует. 422 — ошибка
            # содержимого заявки, поэтому повторять её на другом маршруте нельзя.
            if exc.status in (404, 405):
                try:
                    payload = self._request(
                        "POST", f"{config.OPERATIONS_URL}/orders", body=body
                    )
                except BcsError as async_error:
                    if async_error.uncertain:
                        return self._resolve_ambiguous_order(
                            draft.client_order_id, async_error
                        )
                    raise
            elif exc.uncertain:
                return self._resolve_ambiguous_order(draft.client_order_id, exc)
            else:
                raise

        report = _order_report(payload)
        report.client_order_id = report.client_order_id or draft.client_order_id
        report.ticker = report.ticker or instrument.ticker
        report.side = report.side or draft.side.title
        report.quantity = report.quantity or draft.shares(instrument)
        report.price = report.price or draft.price
        if report.state is OrderState.UNKNOWN:
            try:
                found = self.order_by_client_id(draft.client_order_id)
            except BcsError:
                found = None
            if found is not None:
                return found
        return report

    def _resolve_ambiguous_order(
        self, client_order_id: str, cause: BcsError
    ) -> OrderReport:
        try:
            report = self.order_by_client_id(client_order_id)
        except BcsError:
            report = None
        if report is not None:
            return report
        raise BcsError(
            "Ответ на заявку не получен; результат неизвестен. Не отправляйте её повторно, "
            f"сначала проверьте список заявок. ID: {client_order_id}",
            uncertain=True,
        ) from cause

    def order_by_client_id(self, client_order_id: str) -> OrderReport | None:
        payload = self._request(
            "GET",
            f"{config.OPERATIONS_URL}/orders",
            params={"orderIdType": "1", "orderId": client_order_id},
        )
        rows = _list_from(payload, ("orders", "data", "items"))
        if isinstance(payload, dict) and payload.get("clientOrderId"):
            rows = [payload]
        for row in rows:
            if str(row.get("clientOrderId") or "") == client_order_id:
                return _order_report(row)
        return None

    def cancel_order(self, client_order_id: str) -> Any:
        if not self.write_access:
            raise BcsError("Для отмены заявок нужен токен с правом торговли.")
        return self._request(
            "POST",
            f"{config.OPERATIONS_URL}/orders/cancel",
            body={"clientOrderId": client_order_id},
        )


def parse_quote(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "ticker": str(row.get("ticker") or ""),
        "bid": dec(row.get("bid")),
        "ask": dec(row.get("offer") or row.get("ask")),
        "last": dec(row.get("last")),
        "change_pct": dec(row.get("changeRate")),
        "updated_at": str(row.get("dateTime") or ""),
    }


def parse_book(payload: dict[str, Any], ticker: str) -> OrderBook:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    data = data if isinstance(data, dict) else {}
    bids = [_book_level(row) for row in data.get("bids", []) if isinstance(row, dict)]
    asks = [_book_level(row) for row in data.get("asks", []) if isinstance(row, dict)]
    return OrderBook(
        str(data.get("ticker") or ticker),
        sorted(
            (row for row in bids if row.price > 0),
            key=lambda row: row.price,
            reverse=True,
        ),
        sorted((row for row in asks if row.price > 0), key=lambda row: row.price),
        str(data.get("dateTime") or ""),
    )


def _book_level(row: dict[str, Any]) -> BookLevel:
    return BookLevel(dec(row.get("price")), dec(row.get("quantity")))


def _order_report(value: Any) -> OrderReport:
    row = value
    if isinstance(row, dict) and isinstance(row.get("data"), dict):
        row = row["data"]
    elif isinstance(row, dict) and isinstance(row.get("data"), list) and row["data"]:
        row = row["data"][0]
    row = row if isinstance(row, dict) else {}
    status = str(row.get("status") or "")
    return OrderReport(
        client_order_id=str(row.get("clientOrderId") or ""),
        ticker=str(row.get("ticker") or ""),
        side=str(row.get("side") or ""),
        quantity=int(dec(row.get("orderQuantity"))),
        filled_quantity=int(
            dec(row.get("filledQuantity") or row.get("executedQuantity"))
        ),
        price=dec(row.get("price")),
        average_price=dec(row.get("averagePrice")),
        state=state_from_bcs(status),
        raw_status=status,
        message=str(row.get("message") or ""),
    )


def _money(value: Any) -> Decimal:
    if isinstance(value, dict):
        value = value.get("value")
    return dec(value)


def _list_from(payload: Any, keys: tuple[str, ...]) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if isinstance(payload, dict):
        for key in keys:
            value = payload.get(key)
            if isinstance(value, list):
                return [row for row in value if isinstance(row, dict)]
            if isinstance(value, dict):
                nested = _list_from(value, keys)
                if nested:
                    return nested
    return []


def _response_json(response: requests.Response) -> Any:
    try:
        return response.json()
    except (ValueError, AttributeError):
        return None


def _http_message(status: int, payload: Any) -> str:
    detail = ""
    if isinstance(payload, dict):
        detail = str(payload.get("message") or payload.get("error_description") or "")
        if not detail and isinstance(payload.get("errors"), list) and payload["errors"]:
            first = payload["errors"][0]
            if isinstance(first, dict):
                detail = " ".join(
                    str(first.get(key) or "") for key in ("field", "message", "type")
                ).strip()
            else:
                detail = str(first)
        if not detail:
            detail = str(payload.get("error") or payload.get("code") or "")
    prefix = {
        400: "Некорректный запрос",
        403: "Нет прав доступа",
        404: "Метод API не найден",
        422: "Заявка отклонена БКС",
        429: "Превышен лимит запросов",
    }.get(status, "Ошибка BCS Trade API")
    return f"{prefix}: HTTP {status}" + (f" — {detail}" if detail else "")


def _network_message(exc: Exception, target: str) -> str:
    text = str(exc).lower()
    if "timed out" in text or "timeout" in text:
        return f"Тайм-аут при обращении к {target}."
    if "ssl" in text or "certificate" in text:
        return f"Не удалось установить защищённое соединение с {target}; проверьте время, сертификаты и сеть."
    if "name or service not known" in text or "getaddrinfo" in text:
        return f"Нет доступа к {target}: проверьте интернет и DNS."
    return f"Сетевая ошибка при обращении к {target}: {str(exc)[:140]}"


def _parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        result = datetime.fromisoformat(text)
    except ValueError:
        return None
    return result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result


def _iso_msk(value: datetime) -> str:
    return value.astimezone(MSK).strftime("%Y-%m-%dT%H:%M:%S.000+03:00")
