"""WebSocket-поток рыночных данных BCS (котировки, стакан, лента обезличенных сделок).

Протокол (https://trade-api.bcs.ru/websocket/market-data/):
    wss://ws.broker.ru/trade-api-market-data-connector/api/v1/market-data/ws
    Заголовок: Authorization: Bearer <access_token>

    Подписка:    {"subscribeType":0, "dataType":D, "instruments":[{"ticker","classCode"}]}
    Отписка:     {"subscribeType":1, "dataType":D, ...}
    dataType:    0 — стакан (depth 1..20), 2 — обезличенные сделки, 3 — котировки

Поток живёт в фоновом потоке и складывает последние данные в потокобезопасные
буферы. UI читает их по таймеру через снимок (snapshot).
"""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from . import config
from .bcs import BcsClient, OrderBook, Quote, TapeTrade, parse_dt, parse_order_book, parse_quotes

try:  # websocket-client необязателен: без него приложение работает на REST-опросе
    import websocket  # type: ignore
except Exception:  # pragma: no cover
    websocket = None  # type: ignore


DATA_ORDER_BOOK = 0
DATA_TRADES = 2
DATA_QUOTES = 3


@dataclass
class FeedSnapshot:
    quote: Optional[Quote] = None
    book: Optional[OrderBook] = None
    trades: list[TapeTrade] = field(default_factory=list)
    connected: bool = False
    status: str = "не подключено"
    last_message_at: Optional[datetime] = None
    # версии данных: UI перерисовывает виджет только когда версия изменилась
    quote_version: int = 0
    book_version: int = 0
    trades_version: int = 0
    messages: int = 0


class MarketFeed:
    """Фоновый WS-поток по одному инструменту + авто-переподключение."""

    def __init__(self, client: BcsClient):
        self._client = client
        self._ws_enabled = websocket is not None and not config.DISABLE_WS
        self._lock = threading.Lock()
        self._ticker = ""
        self._class_code = config.DEFAULT_CLASS_CODE
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._ws = None
        self._quote: Optional[Quote] = None
        self._book: Optional[OrderBook] = None
        self._trades: deque[TapeTrade] = deque(maxlen=200)
        self._connected = False
        self._status = "не подключено"
        self._last_message: Optional[datetime] = None
        self._generation = 0
        self._v_quote = 0
        self._v_book = 0
        self._v_trades = 0
        self._messages = 0
        self._last_trades_v = 0

    # --- управление ----------------------------------------------------------
    def start(self, ticker: str, class_code: str) -> None:
        with self._lock:
            self._generation += 1
            generation = self._generation
            self._ticker = ticker
            self._class_code = class_code
            self._quote = None
            self._book = None
            self._trades.clear()
            self._v_quote += 1
            self._v_book += 1
            self._v_trades += 1
            self._status = "подключение…"
            self._connected = False
        self._close_ws()
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, args=(generation,), name="bcs-market-feed", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._generation += 1
            self._status = "остановлено"
            self._connected = False
        self._stop.set()
        self._close_ws()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None

    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    @property
    def websocket_available(self) -> bool:
        return self._ws_enabled

    def _close_ws(self) -> None:
        ws = self._ws
        self._ws = None
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass

    # --- снимок для UI -------------------------------------------------------
    def snapshot(self) -> FeedSnapshot:
        with self._lock:
            # лента отдаётся только при изменении — UI не перерисовывает её зря
            trades_changed = self._v_trades != self._last_trades_v
            self._last_trades_v = self._v_trades
            return FeedSnapshot(
                quote=self._quote,
                book=self._book,
                trades=list(self._trades) if trades_changed else [],
                connected=self._connected,
                status=self._status,
                last_message_at=self._last_message,
                quote_version=self._v_quote,
                book_version=self._v_book,
                trades_version=self._v_trades,
                messages=self._messages,
            )

    def snapshot_trades(self) -> list[TapeTrade]:
        """Полный список сделок (для принудительной перерисовки)."""
        with self._lock:
            return list(self._trades)

    def _set_status(self, text: str) -> None:
        with self._lock:
            self._status = text

    # --- рабочий поток -------------------------------------------------------
    def _run(self, generation: int) -> None:
        backoff = 1.0
        while not self._stop.is_set() and generation == self._generation:
            if not self._ws_enabled:
                self._run_rest_polling(generation)
                return
            try:
                token = self._client.access_token()
                ws = websocket.WebSocketApp(
                    config.BCS_WS_MARKET_DATA_URL,
                    header=[f"Authorization: Bearer {token}"],
                    on_open=lambda w: self._on_open(w, generation),
                    on_message=lambda w, m: self._on_message(w, m, generation),
                    on_error=lambda w, e: self._on_error(e, generation),
                    on_close=lambda w, *a: self._on_close(generation),
                )
                self._ws = ws
                ws.run_forever(ping_interval=25, ping_timeout=10, skip_utf8_validation=True)
            except Exception as exc:  # токен/сеть/библиотека
                self._on_error(exc, generation)
            finally:
                self._close_ws()
                with self._lock:
                    self._connected = False
            if self._stop.is_set() or generation != self._generation:
                break
            self._set_status(f"переподключение через {int(backoff)} с…")
            self._stop.wait(backoff)
            backoff = min(backoff * 2, 30.0)

    def _run_rest_polling(self, generation: int) -> None:
        """Резерв без websocket-client: опрос стакана/котировок/ленты по REST."""
        self._set_status("опрос по REST (WebSocket отключён)")
        while not self._stop.is_set() and generation == self._generation:
            try:
                quote = self._client.quotes([(self._ticker, self._class_code)])
                book = self._client.order_book(self._ticker, self._class_code)
                trades = self._client.last_trades(self._ticker, self._class_code)
                with self._lock:
                    if generation != self._generation:
                        return
                    self._quote = quote.get(self._ticker.upper())
                    self._book = book
                    self._trades.clear()
                    self._trades.extend(trades[:100])
                    self._connected = True
                    self._status = "REST-опрос"
                    self._last_message = datetime.now()
                    self._v_quote += 1
                    self._v_book += 1
                    self._v_trades += 1
                    self._messages += 1
            except Exception as exc:
                with self._lock:
                    self._connected = False
                    self._status = f"ошибка данных: {exc}"
            self._stop.wait(0.5)

    # --- обработчики WS ------------------------------------------------------
    def _on_open(self, ws, generation: int) -> None:
        if generation != self._generation:
            return
        instruments = [{"ticker": self._ticker, "classCode": self._class_code}]
        for data_type in (DATA_QUOTES, DATA_ORDER_BOOK, DATA_TRADES):
            message = {"subscribeType": 0, "dataType": data_type, "instruments": instruments}
            if data_type == DATA_ORDER_BOOK:
                message["depth"] = 20
            try:
                ws.send(json.dumps(message))
            except Exception:
                return
        with self._lock:
            self._connected = True
            self._status = f"онлайн: {self._ticker} ({self._class_code})"

    def _on_message(self, ws, message: str, generation: int) -> None:
        if generation != self._generation:
            return
        try:
            data = json.loads(message)
        except ValueError:
            return
        if not isinstance(data, dict):
            return
        response_type = str(data.get("responseType", ""))
        if data.get("errors"):
            error = data["errors"][0] if isinstance(data["errors"], list) else data["errors"]
            text = error.get("message") if isinstance(error, dict) else str(error)
            self._set_status(f"ошибка потока: {text}")
            return

        with self._lock:
            if generation != self._generation:
                return
            self._last_message = datetime.now()
            self._messages += 1
            if response_type == "Quotes":
                quote = parse_quotes(data).get(self._ticker.upper())
                if quote:
                    self._quote = quote
                    self._v_quote += 1
            elif response_type == "OrderBook":
                self._book = parse_order_book(data, self._ticker, self._class_code)
                self._v_book += 1
            elif response_type == "LastTrades":
                trade = self._parse_trade(data)
                if trade:
                    self._trades.appendleft(trade)
                    self._v_trades += 1

    @staticmethod
    def _parse_trade(data: dict) -> Optional[TapeTrade]:
        dt = parse_dt(data.get("dateTime"))
        if dt is None:
            return None
        try:
            return TapeTrade(
                price=float(data.get("price") or 0),
                quantity=float(data.get("quantity") or 0),
                side=str(data.get("side", "")).upper(),
                time=dt,
                volume=float(data.get("volume") or 0),
            )
        except (TypeError, ValueError):
            return None

    def _on_error(self, error, generation: int) -> None:
        if generation != self._generation:
            return
        with self._lock:
            self._connected = False
            self._status = f"ошибка потока: {error}"

    def _on_close(self, generation: int) -> None:
        if generation != self._generation:
            return
        with self._lock:
            self._connected = False
            self._status = "поток закрыт, переподключение…"
