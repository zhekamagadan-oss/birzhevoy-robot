"""HTTP-клиент BCS Trade API.

Единственное место, где выполняется сетевой запрос. Всё, что пришло, сразу
превращается во внутренние модели парсерами — наружу JSON не отдаётся.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import requests

from .. import config
from ..core import Account, Direction
from ..tradelog import TradeLog
from . import parsers
from .models import Candle, Instrument, OrderBook, OrderReport, Quote, TapeTrade
from .orders import build_order_body, validate_body


class BcsError(Exception):
    """Ошибка обращения к BCS с понятным пользователю текстом."""

    def __init__(self, message: str, *, status: int = 0, payload: Any = None):
        super().__init__(message)
        self.status = status
        self.payload = payload

    @property
    def is_auth(self) -> bool:
        return self.status in (401, 403)


@dataclass
class ConnectionInfo:
    accounts: list[str] = field(default_factory=list)
    has_portfolio: bool = False


def _describe_http_error(response: requests.Response) -> BcsError:
    try:
        payload = response.json()
    except ValueError:
        payload = None
    detail = ""
    if isinstance(payload, dict):
        if payload.get("message"):
            detail = str(payload["message"])
        elif isinstance(payload.get("errors"), list) and payload["errors"]:
            first = payload["errors"][0]
            if isinstance(first, dict):
                detail = " ".join(str(first.get(key, "")) for key in ("field", "message")).strip()
    hint = {
        400: "Некорректный запрос",
        401: "Требуется авторизация",
        403: "Нет прав (нужен токен с правом торговли)",
        404: "Не найдено",
        422: "Брокер отклонил заявку",
        429: "Слишком много запросов",
        500: "Внутренняя ошибка БКС",
    }.get(response.status_code, "Ошибка БКС")
    text = f"{hint}: HTTP {response.status_code}"
    if detail:
        text += f" — {detail}"
    return BcsError(text, status=response.status_code, payload=payload)


def _looks_like_endpoint_problem(exc: "BcsError") -> bool:
    """Отказ из-за эндпоинта или полей, а не из-за самой заявки.

    Важно не спутать: 422 на неизвестный маршрут — повод идти на асинхронный путь,
    а 422 «недостаточно средств» — это отказ брокера, его нельзя ретраить.
    """
    if exc.status in (404, 405):
        return True
    payload = exc.payload if isinstance(exc.payload, dict) else {}
    if payload.get("errors"):
        return True
    text = str(exc).upper()
    return any(marker in text for marker in ("REQUIRED_FIELD", "НЕ ДОКУМЕНТИРОВАН",
                                             "НЕ ХВАТАЕТ ПОЛЕЙ", "ЛИШНИЕ ПОЛЯ"))


def _safe_json(response: requests.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return (response.text or "")[:2000]


def _network_error(exc: Exception) -> BcsError:
    text = str(exc)
    if "SSL" in text.upper() or "CERTIFICATE" in text.upper():
        return BcsError("Не удалось установить защищённое соединение с БКС. "
                        "Проверьте интернет, VPN и системное время.")
    if "Name or service not known" in text or "getaddrinfo" in text:
        return BcsError("Нет доступа к БКС: не удалось разрешить имя хоста (проверьте интернет).")
    if "timed out" in text.lower():
        return BcsError("БКС не ответил вовремя. Проверьте соединение.")
    if "Connection refused" in text:
        return BcsError("Соединение с сервером отклонено.")
    return BcsError(f"Сетевая ошибка: {text[:160]}")


class BcsClient:
    """Клиент торгового API. Потокобезопасен для фоновых задач."""

    def __init__(self, client_id: str = config.CLIENT_WRITE, *, session: Optional[requests.Session] = None,
                 trade_log: Optional[TradeLog] = None):
        self.client_id = client_id
        self.trade_log = trade_log if trade_log is not None else TradeLog(config.TRADE_LOG_FILE)
        self._session = session or requests.Session()
        self._lock = threading.Lock()
        self._refresh_token = ""
        self._access_token = ""
        self._expires_at = 0.0
        self._last_request = 0.0
        # диагностика последней неудачной попытки /orders/sync
        self.last_sync_error = ""

    # --- токен ---------------------------------------------------------------
    @property
    def has_token(self) -> bool:
        return bool(self._refresh_token)

    @property
    def is_tradable(self) -> bool:
        return self.client_id == config.CLIENT_WRITE

    def set_refresh_token(self, token: str) -> None:
        with self._lock:
            self._refresh_token = token.strip()
            self._access_token = ""
            self._expires_at = 0.0

    def access_token(self, force: bool = False) -> str:
        with self._lock:
            if not force and self._access_token and time.time() < self._expires_at - 90:
                return self._access_token
            if not self._refresh_token:
                raise BcsError("Нет токена — подключитесь к счёту БКС.")
            return self._refresh_locked()

    def _refresh_locked(self) -> str:
        try:
            response = self._session.post(
                config.TOKEN_URL,
                data={"client_id": self.client_id, "refresh_token": self._refresh_token,
                      "grant_type": "refresh_token"},
                timeout=config.REQUEST_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise _network_error(exc) from exc
        if response.status_code >= 400:
            raise _describe_http_error(response)
        payload = response.json()
        self._access_token = str(payload.get("access_token") or "")
        self._expires_at = time.time() + float(payload.get("expires_in") or 86400)
        if not self._access_token:
            raise BcsError("БКС не вернул access-токен.")
        return self._access_token

    # --- запросы -------------------------------------------------------------
    def _throttle(self) -> None:
        interval = 1.0 / max(config.HTTP_RPS, 1.0)
        wait = interval - (time.time() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.time()

    def request(self, method: str, url: str, *, params: Optional[dict] = None,
                body: Optional[dict] = None, retries: int = 1, auth: bool = True) -> Any:
        last: Optional[BcsError] = None
        for attempt in range(retries + 1):
            self._throttle()
            headers = {}
            if auth:
                headers["Authorization"] = f"Bearer {self.access_token(force=attempt > 0)}"
            self.trade_log.request(method, url, body=body or ({"params": params} if params else None))
            try:
                response = self._session.request(method, url, params=params, json=body,
                                                 headers=headers, timeout=config.REQUEST_TIMEOUT)
            except requests.RequestException as exc:
                last = _network_error(exc)
                self.trade_log.problem(f"{method} {url}: {last}")
                time.sleep(0.3 * (attempt + 1))
                continue
            self.trade_log.response(method, url, response.status_code, _safe_json(response))
            if response.status_code == 429:
                last = _describe_http_error(response)
                time.sleep(0.5 * (attempt + 1))
                continue
            if response.status_code >= 400:
                raise _describe_http_error(response)
            if not response.content:
                return {}
            try:
                return response.json()
            except ValueError:
                return {}
        raise last or BcsError("Запрос к БКС не удался")

    # --- подключение ---------------------------------------------------------
    def check_connection(self) -> ConnectionInfo:
        self.access_token(force=True)
        info = ConnectionInfo()
        try:
            account = self.account()
            info.accounts = account.accounts
            info.has_portfolio = True
        except BcsError:
            info.has_portfolio = False
        return info

    def diagnose(self) -> list[tuple[str, bool, str]]:
        """Самодиагностика без выставления заявки (ТЗ Р-11).

        Возвращает список (что проверяли, успех, пояснение). Ничего не отправляет
        на биржу: только чтение и проверка прав.
        """
        checks: list[tuple[str, bool, str]] = []
        checks.append(("Токен задан", bool(self._refresh_token),
                       "refresh-токен есть" if self._refresh_token else
                       "токен не введён — нажмите «Ввести токен БКС»"))
        if not self._refresh_token:
            return checks
        try:
            token = self.access_token(force=True)
            checks.append(("Access-токен получен", bool(token), "токен обновлён"))
        except BcsError as exc:
            checks.append(("Access-токен получен", False, str(exc)))
            return checks
        checks.append(("Право торговли", self.is_tradable,
                       "токен trade-api-write" if self.is_tradable else
                       "токен только для чтения — торговля будет заблокирована"))
        try:
            rows = self.raw_portfolio()
            checks.append(("Портфель читается", bool(rows), f"строк в портфеле: {len(rows)}"))
        except BcsError as exc:
            checks.append(("Портфель читается", False, str(exc)))
        try:
            quotes = self.quotes([(config.DEFAULT_TICKER, config.DEFAULT_CLASS)])
            price = quotes.get(config.DEFAULT_TICKER)
            checks.append(("Котировки идут", bool(price and price.price),
                           f"{config.DEFAULT_TICKER} {price.price:g}" if price else
                           "котировки не пришли"))
        except BcsError as exc:
            checks.append(("Котировки идут", False, str(exc)))
        try:
            self.request("GET", f"{config.ORDERS_URL}/orders",
                         params={"orderIdType": "1", "orderId": "diagnose-" + str(int(time.time()))})
            checks.append(("Метод статуса заявок отвечает", True,
                           "доступен; заявки не отправлялись"))
        except BcsError as exc:
            checks.append(("Метод статуса заявок отвечает", exc.status in (404,), str(exc)))
        return checks

    # --- счёт ----------------------------------------------------------------
    def raw_portfolio(self) -> list[dict]:
        payload = self.request("GET", config.PORTFOLIO_URL)
        return payload if isinstance(payload, list) else []

    def limits(self) -> tuple[float, float, float]:
        try:
            payload = self.request("GET", config.LIMITS_URL)
        except BcsError:
            return 0.0, 0.0, 0.0
        return parsers.parse_limits(payload)

    def account(self) -> Account:
        rows = self.raw_portfolio()
        free, blocked, total = self.limits()
        return parsers.parse_account(rows, cash_free=free, cash_blocked=blocked,
                                     cash_total=total,
                                     fetched_at=time.strftime("%H:%M:%S"))

    # --- справочник ----------------------------------------------------------
    def instruments(self, tickers: list[str]) -> dict[str, Instrument]:
        wanted = [ticker.strip().upper() for ticker in tickers if ticker and ticker.strip()]
        if not wanted:
            return {}
        payload = self.request(
            "POST", f"{config.INFO_URL}/instruments/by-tickers",
            params={"size": max(len(wanted), 10)}, body={"tickers": wanted},
        )
        return parsers.parse_instruments(payload)

    # --- рыночные данные -----------------------------------------------------
    def quotes(self, instruments: list[tuple[str, str]]) -> dict[str, Quote]:
        if not instruments:
            return {}
        body = {"instruments": [{"ticker": t, "classCode": c} for t, c in instruments]}
        payload = self.request("POST", f"{config.MARKET_URL}/quotes", body=body)
        return parsers.parse_quotes(payload)

    def order_book(self, ticker: str, class_code: str, depth: int = 20) -> OrderBook:
        payload = self.request("GET", f"{config.MARKET_URL}/order-book",
                               params={"ticker": ticker, "classCode": class_code, "depth": depth})
        return parsers.parse_order_book(payload, ticker, class_code)

    def last_trades(self, ticker: str, class_code: str) -> list[TapeTrade]:
        payload = self.request("POST", f"{config.MARKET_URL}/last-trades",
                               body={"ticker": ticker, "classCode": class_code})
        return parsers.parse_tape(payload)

    def candles(self, ticker: str, class_code: str, timeframe: str, bars: int = 300) -> list[Candle]:
        payload = self.request(
            "GET", f"{config.MARKET_URL}/candles-chart",
            params={"ticker": ticker, "classCode": class_code, "timeFrame": timeframe,
                    "count": bars},
        )
        return parsers.parse_candles(payload)

    # --- заявки --------------------------------------------------------------
    def place_order(self, *, direction: Direction, ticker: str, class_code: str,
                    quantity: int, limit: bool, price: Optional[float] = None,
                    client_order_id: Optional[str] = None) -> OrderReport:
        """Выставить заявку. Сначала /orders/sync, при отказе — асинхронный /orders."""
        body = build_order_body(direction=direction, ticker=ticker, class_code=class_code,
                                quantity=quantity, limit=limit, price=price,
                                client_order_id=client_order_id)
        validate_body(body)
        self.trade_log.order(body)
        sync_url = f"{config.ORDERS_URL}/orders/sync"
        self.last_sync_error = ""
        try:
            payload = self.request("POST", sync_url, body=body, retries=0)
            return parsers.parse_order(payload, client_order_id=body["clientOrderId"])
        except BcsError as exc:
            if exc.status not in (400, 404, 405, 422) or not _looks_like_endpoint_problem(exc):
                raise
            self.last_sync_error = str(exc)
        payload = self.request("POST", f"{config.ORDERS_URL}/orders", body=body, retries=0)
        report = parsers.parse_order(payload, client_order_id=body["clientOrderId"])
        if report.status:
            return report
        return self.order_status(body["clientOrderId"], fallback=report)

    def order_status(self, client_order_id: str, *, attempts: int = 3,
                     fallback: Optional[OrderReport] = None) -> OrderReport:
        for _ in range(max(attempts, 1)):
            try:
                payload = self.request("GET", f"{config.ORDERS_URL}/orders",
                                       params={"orderIdType": "1", "orderId": client_order_id})
            except BcsError:
                # статус необязателен: заявка уже ушла, показать её без деталей — не беда
                break
            items = parsers.first_list(payload, ("orders",))
            if not items and isinstance(payload, dict) and payload.get("clientOrderId"):
                items = [payload]
            for item in items:
                if str(item.get("clientOrderId")) == client_order_id:
                    return parsers.parse_order(item, client_order_id=client_order_id)
            time.sleep(0.3)
        return fallback or OrderReport(client_order_id=client_order_id)

    def orders(self) -> list[OrderReport]:
        payload = self.request("GET", f"{config.ORDERS_URL}/orders")
        return parsers.parse_orders(payload)

    def cancel_order(self, client_order_id: str) -> OrderReport:
        payload = self.request("POST", f"{config.ORDERS_URL}/orders/cancel",
                               body={"clientOrderId": client_order_id}, retries=0)
        return parsers.parse_order(payload, client_order_id=client_order_id)
