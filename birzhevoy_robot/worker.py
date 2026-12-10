"""Фоновый сборщик данных и робот.

Сеть живёт только здесь, в отдельном потоке. Интерфейс не делает запросов: он
читает снимок по таймеру и перерисовывается только когда номер версии изменился.

Бюджеты (SPEC §4): котировки — один запрос на весь список не чаще раза в 2 с,
свечи — раз в 5 с, портфель — раз в 15 с, проверка стоп/тейк — локально, без сети.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Optional

from PyQt5.QtCore import QThread, pyqtSignal

from . import config
from .bcs import BcsError, Candle, Instrument, OrderBook, Quote, TapeTrade
from .core import Account, ExitSignal
from .service import Service

QUOTE_INTERVAL = 2.0
CANDLE_INTERVAL = 5.0
PORTFOLIO_INTERVAL = 15.0
TAPE_INTERVAL = 3.0


@dataclass
class Snapshot:
    """Снимок данных для интерфейса. Меняется только потоком данных."""

    quotes: dict[str, Quote] = field(default_factory=dict)
    quotes_version: int = 0
    candles: list[Candle] = field(default_factory=list)
    candles_version: int = 0
    book: Optional[OrderBook] = None
    book_version: int = 0
    tape: list[TapeTrade] = field(default_factory=list)
    tape_version: int = 0
    account: Optional[Account] = None
    account_version: int = 0
    exits: list[ExitSignal] = field(default_factory=list)
    exits_version: int = 0
    ticker: str = ""
    class_code: str = ""
    timeframe: str = config.DEFAULT_TIMEFRAME
    stream: str = "не подключено"
    stream_degraded: bool = False
    connected: bool = False
    last_error: str = ""


class Feed:
    """Потокобезопасный снимок: поток данных пишет, интерфейс читает."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._snapshot = Snapshot()

    @property
    def snapshot(self) -> Snapshot:
        with self._lock:
            return self._snapshot

    def update(self, **fields) -> None:
        with self._lock:
            snapshot = self._snapshot
            for name, value in fields.items():
                if name.endswith("_version"):
                    setattr(snapshot, name, getattr(snapshot, name) + 1)
                else:
                    setattr(snapshot, name, value)

    def bump(self, *versions: str) -> None:
        with self._lock:
            for name in versions:
                setattr(self._snapshot, name, getattr(self._snapshot, name) + 1)


class DataWorker(QThread):
    """Опрос рынка и счёта. Останавливается флагом, а не terminate()."""

    error = pyqtSignal(str)
    connected = pyqtSignal(str)
    exit_signal = pyqtSignal(object)      # ExitSignal — обрабатывает интерфейс через сервис

    def __init__(self, service: Service, feed: Feed, parent=None):
        super().__init__(parent)
        self.service = service
        self.feed = feed
        self._stop = threading.Event()
        self._ticker = config.DEFAULT_TICKER
        self._class_code = config.DEFAULT_CLASS
        self._timeframe = config.DEFAULT_TIMEFRAME
        self._lot_sizes: dict[str, int] = {}
        self._watch: list[tuple[str, str]] = [(t, c) for t, _, c in config.DEFAULT_WATCHLIST]
        self._requested_ticker: Optional[tuple[str, str]] = None

    # --- управление --------------------------------------------------------
    def stop(self) -> None:
        self._stop.set()

    def set_instrument(self, ticker: str, class_code: str) -> None:
        self._requested_ticker = (ticker.upper(), class_code)

    def set_timeframe(self, timeframe: str) -> None:
        self._timeframe = timeframe

    def lot_size(self, ticker: str) -> int:
        return self._lot_sizes.get(ticker.upper(), 10)

    # --- цикл --------------------------------------------------------------
    def run(self) -> None:
        self._connect()
        next_quotes = next_candles = next_portfolio = next_tape = 0.0
        while not self._stop.is_set():
            now = time.time()
            self._apply_requested_ticker()
            if now >= next_quotes:
                self._poll_quotes()
                next_quotes = now + QUOTE_INTERVAL
            if now >= next_candles:
                self._poll_candles()
                next_candles = now + CANDLE_INTERVAL
            if now >= next_portfolio:
                self._poll_portfolio()
                next_portfolio = now + PORTFOLIO_INTERVAL
            if now >= next_tape:
                self._poll_tape()
                next_tape = now + TAPE_INTERVAL
            self.feed.update(ticker=self._ticker, class_code=self._class_code,
                             timeframe=self._timeframe)
            self._stop.wait(0.2)

    def _apply_requested_ticker(self) -> None:
        requested = self._requested_ticker
        if requested is None or requested == (self._ticker, self._class_code):
            return
        self._ticker, self._class_code = requested
        self._requested_ticker = None
        self.feed.update(ticker=self._ticker, class_code=self._class_code,
                         candles=[], candles_version=0, book=None, book_version=0,
                         tape=[], tape_version=0)

    def _connect(self) -> None:
        result = self.service.connect()
        self.feed.update(connected=self.service.status.connected, stream=self._stream_text())
        if result.ok:
            self.connected.emit(result.text)
        else:
            self.error.emit(result.text)
        self.service.set_stream(self._stream_text())
        self._load_instruments()

    @staticmethod
    def _stream_text() -> str:
        """Что на самом деле происходит с данными.

        Поток WebSocket в этой версии не поднят, поэтому обещать «поток» нельзя:
        в шапке честно написано, что котировки идут опросом раз в 2 секунды.
        """
        return f"опрос котировок раз в {QUOTE_INTERVAL:g} с"

    def _load_instruments(self) -> None:
        tickers = [ticker for ticker, _ in self._watch]
        try:
            instruments = self.service.client.instruments(tickers)
        except BcsError as exc:
            self.error.emit(f"Справочник бумаг не загружен: {exc}")
            return
        for ticker, instrument in instruments.items():
            if isinstance(instrument, Instrument):
                self._lot_sizes[ticker.upper()] = max(instrument.lot_size, 1)

    # --- опрос -------------------------------------------------------------
    def _poll_quotes(self) -> None:
        if not self.service.status.connected:
            return
        try:
            quotes = self.service.quotes(self._watch)
        except BcsError as exc:
            self._degrade(str(exc))
            return
        self.feed.update(quotes=quotes, quotes_version=0,
                         stream=self._stream_text(), stream_degraded=False)
        prices = {ticker: quote.price for ticker, quote in quotes.items()}
        signals = self.service.check_exits(prices)
        if signals:
            self.feed.update(exits=signals, exits_version=0)
            for signal in signals:
                self.exit_signal.emit(signal)

    def _poll_candles(self) -> None:
        if not self.service.status.connected:
            return
        try:
            candles = self.service.client.candles(self._ticker, self._class_code,
                                                  self._timeframe, bars=120)
        except BcsError as exc:
            self._degrade(str(exc))
            return
        self.feed.update(candles=candles, candles_version=0)

    def _poll_portfolio(self) -> None:
        if not self.service.status.connected:
            return
        try:
            account = self.service.refresh_account()
        except BcsError as exc:
            self._degrade(str(exc))
            return
        for message in self.service.reconcile(account):
            if not message.ok:
                self.error.emit(message.text)
        self.feed.update(account=account, account_version=0)

    def _poll_tape(self) -> None:
        if not self.service.status.connected:
            return
        try:
            tape = self.service.client.last_trades(self._ticker, self._class_code)
            book = self.service.client.order_book(self._ticker, self._class_code)
        except BcsError as exc:
            self._degrade(str(exc))
            return
        self.feed.update(tape=tape, tape_version=0, book=book, book_version=0)

    def _degrade(self, message: str) -> None:
        """Любая ошибка сети: честно пишем, что данные идут опросом, а не потоком."""
        self.feed.update(stream="опрос (поток недоступен)", stream_degraded=True,
                         last_error=message)
        self.error.emit(message)
