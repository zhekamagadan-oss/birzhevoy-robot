"""Клиент BCS Trade API.

Реализовано по официальной документации https://trade-api.bcs.ru/ :

Авторизация
    POST {BCS_TOKEN_URL}  (application/x-www-form-urlencoded)
        grant_type=refresh_token, client_id=trade-api-write|trade-api-read,
        refresh_token=<refresh-токен из ЛК БКС>
    -> access_token (JWT, живёт 24 часа). Дальше Authorization: Bearer <access_token>.

Рыночные данные (REST)
    GET  {BCS_MARKET_DATA_URL}/candles-chart   ?classCode&ticker&startDate&endDate&timeFrame (<=1440 баров)
    GET  {BCS_MARKET_DATA_URL}/order-book      ?classCode&ticker&depth
    POST {BCS_MARKET_DATA_URL}/quotes          {"instruments": [{"ticker","classCode"}]}
    POST {BCS_MARKET_DATA_URL}/last-trades     {"ticker","classCode"}

Справочник / счёт
    GET  {BCS_INFORMATION_URL}/instruments/by-tickers  (POST {"tickers": [...]} — см. метод)
    GET  {BCS_PORTFOLIO_URL}
    GET  {BCS_LIMITS_URL}

Заявки (нужен scope trade-api-write)
    POST {BCS_OPERATIONS_URL}/orders            (async, подтверждение приёма)
    POST {BCS_OPERATIONS_URL}/orders/sync       (sync, итоговый статус)
        {"clientOrderId","side","orderType","orderQuantity","ticker","classCode","price"}
        side: 1 = покупка, 2 = продажа;  orderType: 1 = рыночная, 2 = лимитная
    POST {BCS_OPERATIONS_URL}/orders/cancel     {"clientOrderId"}  (новый метод)
    POST {BCS_OPERATIONS_URL}/orders/{id}/cancel  (устаревший путь, fallback)
    GET  {BCS_OPERATIONS_URL}/orders            (список заявок)

Сетевые вызовы выполняются синхронно (requests). Использовать из рабочих потоков,
не из UI-потока.
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import requests

from . import config

MSK = timezone(timedelta(hours=3))


class BcsError(Exception):
    """Ошибка обращения к API БКС (с человекочитаемым описанием)."""

    def __init__(self, message: str, status: Optional[int] = None, payload: Any = None):
        super().__init__(message)
        self.status = status
        self.payload = payload


@dataclass
class Quote:
    ticker: str
    class_code: str
    bid: float = 0.0
    ask: float = 0.0
    last: float = 0.0
    open: float = 0.0
    close: float = 0.0
    high: float = 0.0
    low: float = 0.0
    change: float = 0.0
    change_rate: float = 0.0
    trading_status: Optional[int] = None
    tick_time: str = ""

    @property
    def mid(self) -> float:
        if self.bid > 0 and self.ask > 0:
            return (self.bid + self.ask) / 2
        return self.last or self.ask or self.bid


@dataclass
class Candle:
    time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass
class OrderBookLevel:
    price: float
    quantity: float


@dataclass
class OrderBook:
    ticker: str
    class_code: str
    bids: list[OrderBookLevel] = field(default_factory=list)
    asks: list[OrderBookLevel] = field(default_factory=list)
    bid_volume: float = 0.0
    ask_volume: float = 0.0
    updated_at: Optional[datetime] = None


@dataclass
class TapeTrade:
    price: float
    quantity: float
    side: str            # BUY / SELL  (агрессор)
    time: datetime
    volume: float = 0.0


@dataclass
class OrderReport:
    client_order_id: str
    status: str = ""
    order_quantity: int = 0
    filled_quantity: int = 0
    price: float = 0.0
    average_price: float = 0.0
    ticker: str = ""
    class_code: str = ""
    side: str = ""
    raw: dict = field(default_factory=dict)

    @property
    def is_active(self) -> bool:
        """Статусы заявки в BCS (сверено с официальным SDK Bcs.InvestApi).

        1 — отменена, 2 — исполнена, 3 — активна. Старые «0/5/10» оставлены
        на случай, если сервис вернёт расширенный набор.
        """
        return str(self.status) in {"3", "0", "5", "10"}


@dataclass
class Position:
    """Строка портфеля (бумага на счёте)."""
    ticker: str
    name: str = ""
    class_code: str = ""
    quantity: float = 0.0            # штук
    lot_size: int = 1
    average_price: float = 0.0       # цена приобретения, ₽ за бумагу
    current_price: float = 0.0       # текущая цена, ₽ за бумагу
    value_rub: float = 0.0           # текущая стоимость
    cost_rub: float = 0.0            # стоимость по цене приобретения
    pnl_rub: float = 0.0
    pnl_percent: float = 0.0

    @property
    def lots(self) -> float:
        return self.quantity / self.lot_size if self.lot_size else self.quantity


@dataclass
class Portfolio:
    """Портфель по данным /portfolio + /limits."""
    cash_free: float = 0.0
    cash_total: float = 0.0
    cash_blocked: float = 0.0
    accounts: list[str] = field(default_factory=list)
    positions: list[Position] = field(default_factory=list)
    fetched_at: Optional[datetime] = None

    @property
    def positions_value(self) -> float:
        return sum(p.value_rub for p in self.positions)

    @property
    def total_value(self) -> float:
        """Деньги (свободные + заблокированные) + рыночная стоимость бумаг."""
        return self.cash_total + self.positions_value

    @property
    def pnl_rub(self) -> float:
        return sum(p.pnl_rub for p in self.positions)

    def position(self, ticker: str) -> Optional[Position]:
        ticker = ticker.upper()
        for row in self.positions:
            if row.ticker.upper() == ticker:
                return row
        return None


@dataclass
class AccountSnapshot:
    cash_free: float = 0.0
    cash_total: float = 0.0
    positions: dict[str, float] = field(default_factory=dict)   # ticker -> кол-во штук
    fetched_at: Optional[datetime] = None


def _iso_msk(dt: datetime) -> str:
    """Формат, который ждёт BCS в candles-chart: 2024-10-30T09:00:00.000+03:00."""
    return dt.astimezone(MSK).strftime("%Y-%m-%dT%H:%M:%S.000+03:00")


def parse_dt(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class BcsClient:
    """Тонкий синхронный клиент BCS Trade API с автообновлением access-токена."""

    def __init__(self, refresh_token: str = "", client_id: str = config.BCS_CLIENT_ID_WRITE,
                 timeout: float = 15.0):
        self._refresh_token = (refresh_token or "").strip()
        self._client_id = client_id
        self._timeout = timeout
        self._access_token: Optional[str] = None
        # диагностика: чем закончилась неудачная попытка /orders/sync (видно в логе UI)
        self._sync_order_fallback_error: Optional[str] = None
        self._access_expires_at: float = 0.0
        self._session = requests.Session()
        self._session.trust_env = True  # учитывать системные прокси (HTTPS_PROXY и т.п.)
        self._session.headers.update({"Accept": "application/json",
                                      "User-Agent": f"BirzhevoyRobot/{config.APP_VERSION}"})
        self._last_request_ts: float = 0.0
        self._min_interval = 0.11   # не чаще ~9 запросов/сек (лимит BCS — 10 RPS)
        # Запросы выполняются из разных рабочих потоков — сессия и токен под одной блокировкой
        self._lock = threading.RLock()

    # --- служебное -----------------------------------------------------------
    @property
    def has_token(self) -> bool:
        return bool(self._refresh_token)

    @property
    def client_id(self) -> str:
        return self._client_id

    def set_refresh_token(self, token: str, client_id: str) -> None:
        with self._lock:
            self._refresh_token = (token or "").strip()
            self._client_id = client_id
            self._access_token = None
            self._access_expires_at = 0.0

    def _throttle(self) -> None:
        delta = time.monotonic() - self._last_request_ts
        if delta < self._min_interval:
            time.sleep(self._min_interval - delta)
        self._last_request_ts = time.monotonic()

    def _auth_header(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.access_token()}"}

    # --- авторизация ---------------------------------------------------------
    def access_token(self, force: bool = False) -> str:
        with self._lock:
            return self._access_token_locked(force)

    def _access_token_locked(self, force: bool) -> str:
        if not self._refresh_token:
            raise BcsError("Не задан refresh-токен БКС. Подключитесь к счёту.")
        if not force and self._access_token and time.time() < self._access_expires_at - 90:
            return self._access_token
        self._throttle()
        try:
            resp = self._session.post(
                config.BCS_TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "client_id": self._client_id,
                    "refresh_token": self._refresh_token,
                },
                timeout=self._timeout,
            )
        except requests.RequestException as exc:
            raise BcsError(_network_error_text(exc, "сервером авторизации БКС")) from exc
        if resp.status_code != 200:
            raise BcsError(describe_auth_error(resp, self._client_id), status=resp.status_code,
                           payload=_safe_json(resp))
        try:
            data = resp.json()
        except ValueError as exc:
            raise BcsError("Сервер авторизации вернул неожиданный ответ") from exc
        token = data.get("access_token")
        if not token:
            raise BcsError("В ответе авторизации нет access_token")
        self._access_token = token
        self._access_expires_at = time.time() + float(data.get("expires_in") or 86400)
        return token

    def check_connection(self, probe_portfolio: bool = True) -> dict[str, Any]:
        """Проверка токена: возвращает сведения о доступе (read/write) и счёте.

        probe_portfolio=False — только авторизация (быстрая проверка в диалоге).
        """
        self.access_token(force=True)
        info: dict[str, Any] = {"scope": self._client_id}
        if not probe_portfolio:
            return info
        try:
            portfolio = self.raw_portfolio()
            info["positions"] = sum(1 for p in portfolio if p.get("type") == "depoLimit")
            info["accounts"] = sorted({str(p.get("account")) for p in portfolio if p.get("account")})
        except BcsError as exc:
            info["portfolio_error"] = str(exc)
        return info

    # --- общий вызов ---------------------------------------------------------
    def _request(self, method: str, url: str, *, params: Optional[dict] = None,
                 body: Optional[dict] = None, retries: int = 2) -> Any:
        with self._lock:
            return self._request_locked(method, url, params=params, body=body, retries=retries)

    def _request_locked(self, method: str, url: str, *, params: Optional[dict] = None,
                        body: Optional[dict] = None, retries: int = 2) -> Any:
        last_error: Optional[BcsError] = None
        for attempt in range(retries + 1):
            self._throttle()
            try:
                resp = self._session.request(
                    method, url, params=params, json=body,
                    headers=self._auth_header(), timeout=self._timeout,
                )
            except requests.RequestException as exc:
                # без адреса не понять, куда шёл запрос; печатаем в отладочном режиме
                if os.environ.get("BIRZHEVOY_DEBUG"):
                    print(f"[BIRZHEVOY_DEBUG] {method} {url} -> {type(exc).__name__}: {exc}")
                last_error = BcsError(_network_error_text(exc, "BCS Trade API"))
                time.sleep(0.4 * (attempt + 1))
                continue

            if resp.status_code == 401 and attempt == 0:
                self._access_token_locked(True)
                continue
            if resp.status_code == 429:
                time.sleep(1.0 * (attempt + 1))
                last_error = BcsError("Слишком много запросов к API БКС (429), попробуйте ещё раз",
                                      status=429)
                continue
            if resp.status_code >= 400:
                raise BcsError(_describe_http_error(resp), status=resp.status_code,
                               payload=_safe_json(resp))
            if not resp.content:
                return {}
            return _safe_json(resp) or {}
        raise last_error or BcsError("Запрос к API БКС не удался")

    # --- рыночные данные: свечи ---------------------------------------------
    def candles(self, ticker: str, class_code: str, time_frame: str = "M5",
                bars: int = 300) -> list[Candle]:
        minutes = config.TIMEFRAMES.get(time_frame.upper(), 5)
        end = datetime.now(MSK)
        # с запасом на ночные/выходные паузы, но не более лимита 1440 баров
        span_minutes = min(minutes * (bars + 5) * 1.9 + 1440, 1440 * minutes - 1)
        start = end - timedelta(minutes=max(span_minutes, minutes * bars))
        payload = self._request(
            "GET", f"{config.BCS_MARKET_DATA_URL}/candles-chart",
            params={
                "classCode": class_code,
                "ticker": ticker,
                "startDate": _iso_msk(start),
                "endDate": _iso_msk(end),
                "timeFrame": time_frame.upper(),
            },
        )
        return _parse_candles(payload)[-bars:]

    @staticmethod
    def candles_multi(ticker: str, class_code: str, frames: list[str], bars: int,
                      client: "BcsClient") -> dict[str, list[Candle]]:
        return {tf: client.candles(ticker, class_code, tf, bars) for tf in frames}

    # --- рыночные данные: стакан, котировки, лента ---------------------------
    def order_book(self, ticker: str, class_code: str, depth: int = 20) -> OrderBook:
        payload = self._request(
            "GET", f"{config.BCS_MARKET_DATA_URL}/order-book",
            params={"classCode": class_code, "ticker": ticker, "depth": depth},
        )
        return parse_order_book(payload, ticker, class_code)

    def quotes(self, instruments: list[tuple[str, str]]) -> dict[str, Quote]:
        body = {"instruments": [{"ticker": t, "classCode": c} for t, c in instruments]}
        payload = self._request("POST", f"{config.BCS_MARKET_DATA_URL}/quotes", body=body)
        return parse_quotes(payload)

    def last_trades(self, ticker: str, class_code: str) -> list[TapeTrade]:
        payload = self._request(
            "POST", f"{config.BCS_MARKET_DATA_URL}/last-trades",
            body={"ticker": ticker, "classCode": class_code},
        )
        return parse_trades(payload)

    # --- справочник (лотность и т.п.) ---------------------------------------
    def instruments(self, tickers: list[str], size: int = 100) -> list[dict[str, Any]]:
        """Справочник сразу по списку тикеров — один запрос вместо десяти.

        Ответ бывает вида {instruments: [...]}, {"data": [...]} или просто списком,
        поэтому разбираем все варианты.
        """
        wanted = [t.strip().upper() for t in tickers if t and t.strip()]
        if not wanted:
            return []
        payload = self._request(
            "POST", f"{config.BCS_INFORMATION_URL}/instruments/by-tickers",
            params={"size": max(size, len(wanted))},
            body={"tickers": wanted},
        )
        return _as_list(payload, ("instruments", "data", "items"))

    def instrument(self, ticker: str, class_code: str) -> dict[str, Any]:
        items = self.instruments([ticker])
        for item in items:
            if str(item.get("ticker", "")).upper() == ticker.upper():
                if not item.get("classCode") or item.get("classCode") == class_code:
                    return item
        if items:
            return items[0]
        raise BcsError(f"Инструмент {ticker} не найден в справочнике")

    # --- счёт ----------------------------------------------------------------
    def raw_portfolio(self) -> list[dict[str, Any]]:
        payload = self._request("GET", config.BCS_PORTFOLIO_URL)
        if isinstance(payload, list):
            return payload
        for key in ("data", "portfolio", "positions", "items"):
            if isinstance(payload, dict) and isinstance(payload.get(key), list):
                return payload[key]
        return []

    def portfolio(self) -> Portfolio:
        """Портфель: деньги, бумаги, средняя цена, текущая стоимость и P&L.

        Схема БКС (https://cdn.bcs.ru/static/bcs/files/trade-api-docs.pdf):
        · GET /portfolio — список позиций; type moneyLimit / moneyLimitAcquisition /
          depoLimit / depoLimitAcquisition / futuresHolding; у денег quantity — объект
          {type: "T1", value: 1234.5}, у бумаг — число (штуки) и ratioQuantity (лот);
        · GET /limits — moneyLimits с свободным остатком и locked.

        Деньги НЕ складываются по всем строкам: одна и та же сумма приходит в
        moneyLimit и moneyLimitAcquisition (T0/T1/T2), иначе получается двойной счёт.
        """
        rows = self.raw_portfolio()
        result = Portfolio(fetched_at=datetime.now(MSK))
        accounts: set[str] = set()
        money: dict[tuple[str, str], float] = {}
        securities: dict[str, Position] = {}
        for item in rows:
            if not isinstance(item, dict):
                continue
            account = str(item.get("account") or "")
            if account:
                accounts.add(account)
            itype = str(item.get("type", "")).lower()
            if itype.startswith("money"):
                # разные сроки расчётов — берём максимум по валюте/бирже, а не сумму
                key = (str(item.get("exchange") or ""), str(item.get("currencyCode")
                                                             or item.get("currency") or "RUB"))
                value = (_money_value(item.get("currentValueRub")) or _money_value(item.get("currentValue"))
                         or _money_value(item.get("quantity")) or _money_value(item.get("balanceValueRub")))
                if value:
                    money[key] = max(money.get(key, 0.0), value)
            elif itype.startswith(("depolimit", "futuresholding")):
                row = _parse_position(item)
                if not row or not row.quantity:
                    continue
                previous = securities.get(row.ticker)
                # depoLimit и depoLimitAcquisition описывают одну и ту же позицию
                if previous is None or row.value_rub > previous.value_rub:
                    securities[row.ticker] = row
        result.positions = sorted(securities.values(), key=lambda p: p.value_rub, reverse=True)
        result.accounts = sorted(accounts)
        result.cash_total = sum(money.values())
        result.cash_free = result.cash_total
        try:
            limits_free, limits_blocked, limits_total = self.cash_limits()
        except BcsError:
            limits_free = limits_blocked = limits_total = 0.0
        if limits_total:
            result.cash_total = limits_total
        if limits_free:
            result.cash_free = limits_free
        result.cash_blocked = limits_blocked or max(result.cash_total - result.cash_free, 0.0)
        return result

    def cash_limits(self) -> tuple[float, float, float]:
        """(свободные деньги, заблокировано, всего) по сервису «Лимиты»."""
        payload = self._request("GET", config.BCS_LIMITS_URL)
        data = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(data, dict):
            return 0.0, 0.0, 0.0
        free = blocked = total = 0.0
        rows = data.get("moneyLimits") or data.get("moneyLimit") or []
        for row in rows:
            if not isinstance(row, dict):
                continue
            # в разных версиях API: free / openBalance / quantity{type,value}
            row_free = (_f(row.get("free")) or _f(row.get("openBalance"))
                        or _money_value(row.get("quantity")))
            row_blocked = _f(row.get("locked")) or _f(row.get("blocked"))
            row_total = _f(row.get("currentBalance")) or (row_free + row_blocked)
            free = max(free, row_free)
            blocked = max(blocked, row_blocked)
            total = max(total, row_total)
        return free, blocked, total

    def account_snapshot(self) -> AccountSnapshot:
        portfolio = self.portfolio()
        snapshot = AccountSnapshot(
            cash_free=portfolio.cash_free,
            cash_total=portfolio.cash_total,
            fetched_at=portfolio.fetched_at,
        )
        for row in portfolio.positions:
            snapshot.positions[row.ticker] = snapshot.positions.get(row.ticker, 0.0) + row.quantity
        return snapshot

    def free_cash(self) -> float:
        try:
            payload = self._request("GET", config.BCS_LIMITS_URL)
        except BcsError:
            return 0.0
        data = payload.get("data") if isinstance(payload, dict) else payload
        if isinstance(data, dict):
            for row in data.get("moneyLimits", []) or []:
                return _f(row.get("free")) + _f(row.get("currentBalance")) * 0
        return 0.0

    # --- заявки --------------------------------------------------------------
    def place_order(self, *, ticker: str, class_code: str, side: int, order_type: int,
                    quantity: int, price: Optional[float] = None,
                    client_order_id: Optional[str] = None, sync: bool = True) -> OrderReport:
        """Выставить заявку.

        side: 1 = покупка, 2 = продажа. order_type: 1 = рыночная, 2 = лимитная.
        quantity — в штуках (лоты * лотность), как требует BCS.
        """
        body: dict[str, Any] = {
            "clientOrderId": client_order_id or str(uuid.uuid4()),
            "side": str(side),
            "orderType": str(order_type),
            "orderQuantity": int(quantity),
            "ticker": ticker,
            "classCode": class_code,
        }
        if order_type == 2:
            if price is None or price <= 0:
                raise BcsError("Для лимитной заявки нужна цена")
            body["price"] = round(float(price), 6)
        client_order_id = body["clientOrderId"]
        sync_url = f"{config.BCS_OPERATIONS_URL}/orders/sync"
        if sync:
            try:
                payload = self._request("POST", sync_url, body=body)
                return parse_order(payload, client_order_id=client_order_id,
                                   ticker=ticker, class_code=class_code, side=str(side))
            except BcsError as exc:
                # 400/404/405/422 — у сервиса своя валидация; уходим на асинхронный
                # /orders с тем же телом. 401/403/429/5xx пробрасываем как есть.
                if exc.status not in (400, 404, 405, 422):
                    raise
                self._sync_order_fallback_error = str(exc)
        # Асинхронное создание: тело без orderId, статус добираем опросом.
        payload = self._request("POST", f"{config.BCS_OPERATIONS_URL}/orders", body=body)
        report = parse_order(payload, client_order_id=client_order_id,
                             ticker=ticker, class_code=class_code, side=str(side))
        return self.order_status(client_order_id, fallback=report)

    def order_failed(self, report: OrderReport) -> bool:
        """БКС вернул заявку со статусом, отличным от активного/исполненного?"""
        return str(report.status) not in {"", "2", "3", "0", "1", "5", "10"}

    def order_status(self, client_order_id: str, fallback: Optional[OrderReport] = None,
                     attempts: int = 3) -> OrderReport:
        """Дождаться статуса заявки по clientOrderId (для асинхронного создания)."""
        import time as _time
        last = fallback
        for _ in range(max(attempts, 1)):
            try:
                payload = self._request(
                    "GET", f"{config.BCS_OPERATIONS_URL}/orders",
                    # orderIdType: 1 — clientOrderId, 2 — биржевой номер (официальный SDK)
                    params={"orderIdType": "1", "orderId": client_order_id},
                )
            except BcsError:
                break
            # По ?orderId= сервис отвечает одним объектом, без него — списком.
            items = _as_list(payload, ("orders", "data", "items"))
            if not items and isinstance(payload, dict) and payload.get("clientOrderId"):
                items = [payload]
            for item in items:
                if str(item.get("clientOrderId")) == client_order_id:
                    return parse_order(item, client_order_id=client_order_id,
                                       ticker=fallback.ticker if fallback else "",
                                       class_code=fallback.class_code if fallback else "")
            _time.sleep(0.35)
        return last or OrderReport(client_order_id=client_order_id)

    def cancel_order(self, client_order_id: str) -> OrderReport:
        """Отмена заявки. Пробуем новый метод /orders/cancel, затем устаревший путь."""
        errors: list[str] = []
        try:
            payload = self._request(
                "POST", f"{config.BCS_OPERATIONS_URL}/orders/cancel",
                body={"clientOrderId": client_order_id},
            )
            return parse_order(payload, client_order_id=client_order_id)
        except BcsError as exc:
            errors.append(str(exc))
        try:
            payload = self._request(
                "POST", f"{config.BCS_OPERATIONS_URL}/orders/{client_order_id}/cancel"
            )
            return parse_order(payload, client_order_id=client_order_id)
        except BcsError as exc:
            errors.append(str(exc))
        raise BcsError("Не удалось отменить заявку: " + "; ".join(errors))

    def orders(self) -> list[OrderReport]:
        payload = self._request("GET", f"{config.BCS_OPERATIONS_URL}/orders")
        items = _as_list(payload, ("orders", "data", "items"))
        return [parse_order(item) for item in items]


# --- парсеры ответов ---------------------------------------------------------

def _network_error_text(exc: Exception, target: str) -> str:
    """Понятный текст вместо длинного стектрейса requests."""
    text = str(exc)
    if "SSL" in text or "CERTIFICATE" in text.upper():
        return (f"Не удалось установить защищённое соединение с {target}. "
                "Проверьте интернет, VPN/прокси, системное время и сертификаты.")
    if "Name or service not known" in text or "getaddrinfo" in text or "NameResolution" in text:
        return f"Нет доступа к {target}: не удалось разрешить имя хоста (проверьте интернет/DNS)."
    if "timed out" in text.lower():
        return f"{target} не ответил вовремя (таймаут). Проверьте соединение."
    if "Connection refused" in text:
        return f"Соединение с {target} отклонено (проверьте адрес сервера)."
    return f"Сетевая ошибка при обращении к {target}: {text[:160]}"


def _safe_json(resp: requests.Response) -> Any:
    try:
        return resp.json()
    except ValueError:
        return None


def _as_list(payload: Any, keys: tuple[str, ...]) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for key in keys:
            value = payload.get(key)
            if isinstance(value, list):
                return [x for x in value if isinstance(x, dict)]
        if "items" in payload and isinstance(payload["items"], list):
            return [x for x in payload["items"] if isinstance(x, dict)]
    return []


def _money_value(value: Any) -> float:
    """Деньги в ответе БКС: число или объект {type: "T1", value: 1234.5}."""
    if isinstance(value, dict):
        return _f(value.get("value"))
    return _f(value)


def _f(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


AUTH_ERROR_HINTS = {
    "invalid_grant": ("БКС не принял refresh-токен. Причины по частоте: вставлена "
                      "маска с сайта вместо токена (в ЛК токен показан как eyJ••••, "
                      "копируйте кнопкой «Скопировать»), токен удалён или просрочен "
                      "(90 дней), либо он выпущен с другими правами."),
    "invalid_client": ("БКС не принял client_id (trade-api-write / trade-api-read) — "
                       "это проблема ключа на стороне БКС, напишите в tradeapi@bcs.ru."),
    "unauthorized_client": ("Клиенту запрещён этот тип запроса токена — напишите "
                            "в tradeapi@bcs.ru и укажите тип выпущенного токена."),
    "invalid_request": "Запрос авторизации собран неверно (БКС ждёт 3 поля формы ровно по одному разу).",
    "unsupported_grant_type": "БКС не поддерживает grant_type=refresh_token для этого клиента.",
}


def describe_auth_error(resp: requests.Response, client_id: str = "") -> str:
    """Понятный текст ошибки авторизации + точный код от БКС (error/error_description)."""
    payload = _safe_json(resp)
    code = ""
    detail = ""
    if isinstance(payload, dict):
        code = str(payload.get("error") or payload.get("type") or payload.get("code") or "")
        detail = str(payload.get("error_description") or payload.get("message") or "")
    base = AUTH_ERROR_HINTS.get(code, "")
    if not base:
        if resp.status_code in (400, 401):
            base = "Токен не принят БКС"
        elif resp.status_code == 403:
            base = "Нет доступа: у токена нет нужных прав"
        else:
            base = "Ошибка авторизации БКС"
    parts = [base]
    if client_id and code in ("invalid_grant", "unauthorized_client"):
        parts.append(f"Запрашивались права {client_id}.")
    if code:
        parts.append(f"Ответ сервера: {code}" + (f" ({detail})" if detail else "")
                     + f", HTTP {resp.status_code}.")
    elif resp.status_code >= 400:
        parts.append(f"HTTP {resp.status_code}.")
    return " ".join(parts)


# обратная совместимость
def _describe_auth_error(resp: requests.Response) -> str:
    return describe_auth_error(resp)


def looks_like_token_mask(token: str) -> bool:
    """Токен с сайта БКС показывается замаскированным (eyJ••••Dl3w) — это не токен."""
    if not token:
        return False
    markers = ("•", "\u2022", "*", "…", "\u2026")
    if any(marker in token for marker in markers):
        return True
    # настоящий refresh-токен — JWT: три сегмента через точку, длиной обычно 600+
    return token.count(".") < 2 and len(token) < 400


def _describe_http_error(resp: requests.Response) -> str:
    payload = _safe_json(resp)
    detail = ""
    if isinstance(payload, dict):
        if payload.get("message"):
            detail = str(payload["message"])
        elif isinstance(payload.get("errors"), list) and payload["errors"]:
            first = payload["errors"][0]
            if isinstance(first, dict):
                detail = " ".join(str(first.get(k, "")) for k in ("field", "message", "type")).strip()
    hint = {
        400: "Некорректный запрос",
        403: "Нет прав (нужен токен с правом торговли)",
        404: "Не найдено",
        422: "Заявка отклонена биржей/брокером",
        429: "Превышен лимит запросов",
        500: "Внутренняя ошибка БКС",
    }.get(resp.status_code, "Ошибка API БКС")
    return f"{hint}: HTTP {resp.status_code}" + (f" — {detail}" if detail else "")


def _parse_position(item: dict[str, Any]) -> Optional[Position]:
    """Строка портфеля (depoLimit / futuresHolding) -> Position.

    quantity бывает числом (штуки) или объектом {type, value}; лотность — ratioQuantity.
    Поля могут отсутствовать — считаем из того, что есть.
    """
    ticker = str(item.get("ticker") or item.get("baseAssetTicker") or "").strip().upper()
    if not ticker or ticker == "RUB":
        return None
    quantity = abs(_money_value(item.get("quantity")))
    lot_size = int(_f(item.get("ratioQuantity")) or _f(item.get("lotSize")) or 1) or 1
    current_price = _f(item.get("currentPrice"))
    average_price = _f(item.get("balancePrice") or item.get("averagePrice") or item.get("openPrice"))
    value = _f(item.get("currentValueRub")) or _f(item.get("currentValue"))
    cost = _f(item.get("balanceValueRub")) or _f(item.get("balanceValue"))
    if not value and current_price:
        value = current_price * quantity
    if not cost and average_price:
        cost = average_price * quantity
    pnl = _f(item.get("unrealizedPL"))
    if not pnl and cost:
        pnl = value - cost
    pnl_pct = _f(item.get("unrealizedPercentPL"))
    if not pnl_pct and cost:
        pnl_pct = pnl / cost * 100
    return Position(
        ticker=ticker,
        name=str(item.get("displayName") or item.get("shortName") or ""),
        class_code=str(item.get("board") or item.get("classCode") or ""),
        quantity=quantity,
        lot_size=lot_size,
        average_price=average_price,
        current_price=current_price or (value / quantity if quantity else 0.0),
        value_rub=value,
        cost_rub=cost,
        pnl_rub=pnl,
        pnl_percent=pnl_pct,
    )


def _parse_candles(payload: Any) -> list[Candle]:
    bars = _as_list(payload, ("bars", "candles", "data", "items"))
    result: list[Candle] = []
    for bar in bars:
        dt = parse_dt(bar.get("time") or bar.get("dateTime") or bar.get("date"))
        if dt is None:
            continue
        result.append(Candle(
            time=dt.astimezone(MSK),
            open=_f(bar.get("open")),
            high=_f(bar.get("high")),
            low=_f(bar.get("low")),
            close=_f(bar.get("close")),
            volume=_f(bar.get("volume")),
        ))
    result.sort(key=lambda c: c.time)
    return result


def parse_order_book(payload: Any, ticker: str, class_code: str) -> OrderBook:
    data = payload
    if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
        data = payload["data"]
    if not isinstance(data, dict):
        return OrderBook(ticker=ticker, class_code=class_code)
    book = OrderBook(
        ticker=str(data.get("ticker", ticker)),
        class_code=str(data.get("classCode", class_code)),
        bid_volume=_f(data.get("bidVolume")),
        ask_volume=_f(data.get("askVolume")),
        updated_at=parse_dt(data.get("dateTime")),
    )
    for level in data.get("bids") or []:
        if isinstance(level, dict):
            book.bids.append(OrderBookLevel(_f(level.get("price")), _f(level.get("quantity"))))
    for level in data.get("asks") or []:
        if isinstance(level, dict):
            book.asks.append(OrderBookLevel(_f(level.get("price")), _f(level.get("quantity"))))
    book.bids.sort(key=lambda l: l.price, reverse=True)
    book.asks.sort(key=lambda l: l.price)
    return book


def parse_quotes(payload: Any) -> dict[str, Quote]:
    items = _as_list(payload, ("quotes", "instruments", "data", "items"))
    result: dict[str, Quote] = {}
    for item in items:
        ticker = str(item.get("ticker", ""))
        if not ticker:
            continue
        result[ticker.upper()] = Quote(
            ticker=ticker,
            class_code=str(item.get("classCode", "")),
            bid=_f(item.get("bid")),
            ask=_f(item.get("offer") or item.get("ask")),
            last=_f(item.get("last")),
            open=_f(item.get("open")),
            close=_f(item.get("close")),
            high=_f(item.get("high")),
            low=_f(item.get("low")),
            change=_f(item.get("change")),
            change_rate=_f(item.get("changeRate")),
            trading_status=item.get("securityTradingStatus"),
            tick_time=str(item.get("dateTime", "")),
        )
    if not result and isinstance(payload, dict) and payload.get("ticker"):
        ticker = str(payload["ticker"]).upper()
        result[ticker] = Quote(
            ticker=payload["ticker"],
            class_code=str(payload.get("classCode", "")),
            bid=_f(payload.get("bid")),
            ask=_f(payload.get("offer")),
            last=_f(payload.get("last")),
            change=_f(payload.get("change")),
            change_rate=_f(payload.get("changeRate")),
            trading_status=payload.get("securityTradingStatus"),
        )
    return result


def parse_trades(payload: Any) -> list[TapeTrade]:
    items = _as_list(payload, ("trades", "lastTrades", "data", "items"))
    if not items and isinstance(payload, dict) and payload.get("price") is not None:
        items = [payload]
    trades: list[TapeTrade] = []
    for item in items:
        dt = parse_dt(item.get("dateTime") or item.get("time"))
        if dt is None:
            continue
        trades.append(TapeTrade(
            price=_f(item.get("price")),
            quantity=_f(item.get("quantity")),
            side=str(item.get("side", "")).upper(),
            time=dt.astimezone(MSK),
            volume=_f(item.get("volume")),
        ))
    trades.sort(key=lambda t: t.time, reverse=True)
    return trades


def parse_order(item: Any, *, client_order_id: Optional[str] = None, ticker: str = "",
                class_code: str = "", side: str = "") -> OrderReport:
    data = item
    if isinstance(item, dict) and isinstance(item.get("data"), list) and item["data"]:
        data = item["data"][0]
    elif isinstance(item, dict) and isinstance(item.get("data"), dict):
        data = item["data"]
    if not isinstance(data, dict):
        data = {}
    return OrderReport(
        client_order_id=str(data.get("clientOrderId") or client_order_id or ""),
        status=str(data.get("status", "")),
        order_quantity=int(_f(data.get("orderQuantity"))),
        filled_quantity=int(_f(data.get("filledQuantity") or data.get("executedQuantity"))),
        price=_f(data.get("price")),
        average_price=_f(data.get("averagePrice")),
        ticker=str(data.get("ticker") or ticker),
        class_code=str(data.get("classCode") or class_code),
        side=str(data.get("side") or side),
        raw=data,
    )
