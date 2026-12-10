"""Поток рыночных данных: WebSocket BCS, с REST-опросом как резервом."""

from __future__ import annotations

import json
import threading
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from . import config
from .bcs_api import BcsClient, OrderBook, TapeTrade, parse_book, parse_quote
from .domain import Instrument

try:
    import websocket  # websocket-client
except Exception:  # pragma: no cover - optional fallback
    websocket = None


@dataclass
class FeedSnapshot:
    quote: dict[str, Any] | None = None
    book: OrderBook | None = None
    trades: list[TapeTrade] | None = None
    connected: bool = False
    status: str = "Не подключено"
    quote_version: int = 0
    book_version: int = 0
    trades_version: int = 0
    last_update: datetime | None = None


class MarketFeed:
    """Один поток на выбранный инструмент. UI читает неизменяемый снимок."""

    def __init__(self, client: BcsClient) -> None:
        self._client = client
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._ws: Any = None
        self._instrument: Instrument | None = None
        self._quote: dict[str, Any] | None = None
        self._book: OrderBook | None = None
        self._trades: deque[TapeTrade] = deque(maxlen=150)
        self._connected = False
        self._status = "Не подключено"
        self._quote_version = self._book_version = self._trades_version = 0
        self._last_update: datetime | None = None

    @property
    def websocket_available(self) -> bool:
        return websocket is not None and not config.DISABLE_WS

    def start(self, instrument: Instrument) -> None:
        self.stop()
        with self._lock:
            self._instrument = instrument
            self._quote = None
            self._book = None
            self._trades.clear()
            self._connected = False
            self._status = "Подключение…"
            self._quote_version += 1
            self._book_version += 1
            self._trades_version += 1
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name="bcs-market-feed", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        ws = self._ws
        self._ws = None
        if ws:
            try:
                ws.close()
            except Exception:
                pass
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._thread = None
        with self._lock:
            self._connected = False
            if self._status != "Не подключено":
                self._status = "Остановлено"

    def snapshot(self) -> FeedSnapshot:
        with self._lock:
            return FeedSnapshot(
                quote=dict(self._quote) if self._quote else None,
                book=self._book,
                trades=list(self._trades),
                connected=self._connected,
                status=self._status,
                quote_version=self._quote_version,
                book_version=self._book_version,
                trades_version=self._trades_version,
                last_update=self._last_update,
            )

    def _run(self) -> None:
        if self.websocket_available:
            self._run_websocket()
        else:
            self._run_polling()

    def _run_websocket(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            instrument = self._instrument
            if instrument is None:
                return
            try:
                token = self._client.access_token()
                self._set_status("Подключение к потоку БКС…")
                ws = websocket.WebSocketApp(
                    config.WS_URL,
                    header=[f"Authorization: Bearer {token}"],
                    on_open=self._on_open,
                    on_message=self._on_message,
                    on_error=self._on_error,
                    on_close=self._on_close,
                )
                self._ws = ws
                ws.run_forever(ping_interval=25, ping_timeout=10)
            except Exception as exc:
                self._set_status(f"Поток недоступен: {exc}")
            finally:
                self._ws = None
            if self._stop.is_set():
                break
            with self._lock:
                connected = self._connected
            if not connected:
                self._poll_once()
            self._set_status(f"Переподключение через {int(backoff)} с…")
            self._stop.wait(backoff)
            backoff = min(backoff * 2, 20.0)

    def _on_open(self, ws: Any) -> None:
        instrument = self._instrument
        if instrument is None:
            return
        pairs = ((3, "Quotes"), (0, "OrderBook"), (2, "LastTrades"))
        for data_type, _name in pairs:
            payload: dict[str, Any] = {
                "subscribeType": 0,
                "dataType": data_type,
                "instruments": [
                    {"ticker": instrument.ticker, "classCode": instrument.class_code}
                ],
            }
            if data_type == 0:
                payload["depth"] = 20
            ws.send(json.dumps(payload, ensure_ascii=False))
        with self._lock:
            self._connected = True
            self._status = f"Поток БКС · {instrument.ticker}"

    def _on_message(self, _ws: Any, message: str) -> None:
        try:
            payload = json.loads(message)
        except (TypeError, ValueError):
            return
        if not isinstance(payload, dict):
            return
        if payload.get("errors"):
            error = payload["errors"]
            text = (
                error[0].get("message", "ошибка подписки")
                if isinstance(error, list) and error and isinstance(error[0], dict)
                else str(error)
            )
            self._set_status(f"Ошибка потока: {text}")
            return
        kind = str(payload.get("responseType") or "").lower()
        instrument = self._instrument
        ticker = instrument.ticker if instrument else ""
        with self._lock:
            self._last_update = datetime.now()
            if kind == "quotes":
                raw = payload.get("quotes") or payload.get("data") or payload
                row = raw[0] if isinstance(raw, list) and raw else raw
                if isinstance(row, dict):
                    self._quote = parse_quote(row)
                    self._quote_version += 1
            elif kind == "orderbook":
                self._book = parse_book(payload, ticker)
                self._book_version += 1
            elif kind == "lasttrades":
                raw = payload.get("data") or payload.get("trades") or payload
                rows = raw if isinstance(raw, list) else [raw]
                for row in rows:
                    if isinstance(row, dict):
                        trade = _parse_trade(row)
                        if trade:
                            self._trades.appendleft(trade)
                if rows:
                    self._trades_version += 1

    def _on_error(self, _ws: Any, error: Any) -> None:
        self._set_status(f"Проблема потока: {error}")

    def _on_close(self, _ws: Any, *_args: Any) -> None:
        with self._lock:
            self._connected = False
            if not self._stop.is_set():
                self._status = "Поток закрыт; переподключение…"

    def _poll_once(self) -> None:
        instrument = self._instrument
        if instrument is None or self._stop.is_set():
            return
        try:
            quotes = self._client.quote([instrument])
            book = self._client.order_book(instrument)
            trades = self._client.last_trades(instrument)
            with self._lock:
                self._quote = quotes.get(instrument.ticker)
                self._book = book
                self._trades.clear()
                self._trades.extend(trades[:100])
                self._connected = bool(self._quote or book.bids or book.asks)
                self._status = (
                    "REST-резерв · БКС" if self._connected else "Нет данных от БКС"
                )
                self._last_update = datetime.now()
                self._quote_version += 1
                self._book_version += 1
                self._trades_version += 1
        except Exception as exc:
            self._set_status(f"REST-резерв: {exc}")

    def _run_polling(self) -> None:
        self._set_status("REST-опрос · WebSocket недоступен")
        while not self._stop.is_set():
            instrument = self._instrument
            if instrument is None:
                return
            try:
                quotes = self._client.quote([instrument])
                book = self._client.order_book(instrument)
                trades = self._client.last_trades(instrument)
                with self._lock:
                    self._quote = quotes.get(instrument.ticker)
                    self._book = book
                    self._trades.clear()
                    self._trades.extend(trades[:100])
                    self._connected = bool(
                        self._quote or self._book.bids or self._book.asks
                    )
                    self._status = (
                        "REST-опрос · БКС" if self._connected else "Нет данных от БКС"
                    )
                    self._last_update = datetime.now()
                    self._quote_version += 1
                    self._book_version += 1
                    self._trades_version += 1
            except Exception as exc:
                self._set_status(f"REST-опрос: {exc}")
            self._stop.wait(1.5)

    def _set_status(self, value: str) -> None:
        with self._lock:
            self._status = value
            if "Проблема" in value or "Ошибка" in value or "недоступен" in value:
                self._connected = False


def _parse_trade(row: dict[str, Any]) -> TapeTrade | None:
    value = row.get("dateTime") or row.get("time")
    if not value:
        return None
    text = str(value)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        stamp = datetime.fromisoformat(text)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    from .domain import dec

    return TapeTrade(
        stamp,
        dec(row.get("price")),
        dec(row.get("quantity")),
        str(row.get("side") or "").upper(),
    )
