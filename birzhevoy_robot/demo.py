"""Детерминированный симулятор для UI и безопасного обучения без счёта БКС."""

from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from .bcs_api import (
    BookLevel,
    Candle,
    Holding,
    OrderBook,
    OrderReport,
    Portfolio,
    TapeTrade,
)
from .catalog import DEMO_PRICES
from .domain import Instrument, OrderDraft, OrderState, OrderType, Side


@dataclass
class SimOrder:
    client_order_id: str
    ticker: str
    side: Side
    order_type: OrderType
    quantity: int
    price: Decimal
    state: OrderState
    created_at: datetime
    filled_quantity: int = 0


class DemoMarket:
    """Локальные котировки, свечи и бумажный портфель; сеть не используется."""

    def __init__(self, instruments: list[Instrument], seed: int = 17) -> None:
        self._random = random.Random(seed)
        self.instruments = {item.ticker: item for item in instruments}
        self._prices = {
            ticker: DEMO_PRICES.get(ticker, Decimal("100"))
            for ticker in self.instruments
        }
        self._opens = dict(self._prices)
        self._quotes: dict[str, dict] = {}
        self._candles: dict[str, deque[Candle]] = {}
        self._trades: dict[str, deque[TapeTrade]] = {}
        self._cash = Decimal("1000000")
        self._positions: dict[str, dict] = {}
        self._orders: list[SimOrder] = []
        self._counter = 0
        now = datetime.now().replace(second=0, microsecond=0)
        for instrument in instruments:
            ticker = instrument.ticker
            start = self._prices[ticker]
            bars: deque[Candle] = deque(maxlen=300)
            cursor = start * Decimal("0.985")
            for index in range(85):
                drift = Decimal(str(self._random.uniform(-0.0018, 0.0021)))
                close = cursor * (Decimal("1") + drift)
                high = max(cursor, close) * Decimal(
                    str(self._random.uniform(1.0002, 1.0015))
                )
                low = min(cursor, close) * Decimal(
                    str(self._random.uniform(0.9985, 0.9998))
                )
                bars.append(
                    Candle(
                        now - timedelta(minutes=84 - index),
                        cursor,
                        high,
                        low,
                        close,
                        Decimal(str(self._random.randint(40, 950))),
                    )
                )
                cursor = close
            bars[-1] = Candle(now, cursor, cursor, cursor, start, Decimal("120"))
            self._candles[ticker] = bars
            self._trades[ticker] = deque(maxlen=100)
            self._quotes[ticker] = self._make_quote(instrument, start)

    def tick(self) -> None:
        self._counter += 1
        now = datetime.now()
        for ticker, instrument in self.instruments.items():
            old = self._prices[ticker]
            volatility = max(float(old) * 0.00018, float(instrument.tick_size))
            delta = Decimal(str(self._random.gauss(0, volatility)))
            next_price = max(instrument.tick_size, old + delta)
            next_price = (next_price / instrument.tick_size).quantize(
                Decimal("1")
            ) * instrument.tick_size
            self._prices[ticker] = next_price
            self._quotes[ticker] = self._make_quote(instrument, next_price)
            tape = self._trades[ticker]
            aggressor = "BUY" if next_price >= old else "SELL"
            tape.appendleft(
                TapeTrade(
                    now,
                    next_price,
                    Decimal(str(self._random.randint(1, 120))),
                    aggressor,
                )
            )
            candles = self._candles[ticker]
            current = candles[-1]
            candles[-1] = Candle(
                current.time,
                current.open,
                max(current.high, next_price),
                min(current.low, next_price),
                next_price,
                current.volume + Decimal(str(self._random.randint(1, 40))),
            )
            if self._counter % 8 == 0:
                candles.append(
                    Candle(
                        now,
                        next_price,
                        next_price,
                        next_price,
                        next_price,
                        Decimal("0"),
                    )
                )
        self._match_limits()

    def quote(self, ticker: str) -> dict:
        return dict(self._quotes[ticker.upper()])

    def quotes(self) -> dict[str, dict]:
        return {ticker: dict(quote) for ticker, quote in self._quotes.items()}

    def candles(self, ticker: str) -> list[Candle]:
        return list(self._candles[ticker.upper()])

    def order_book(self, ticker: str) -> OrderBook:
        ticker = ticker.upper()
        instrument = self.instruments[ticker]
        quote = self._quotes[ticker]
        bid, ask = quote["bid"], quote["ask"]
        bids, asks = [], []
        for row in range(8):
            amount = Decimal(str(self._random.randint(35, 2400)))
            bids.append(BookLevel(bid - instrument.tick_size * row, amount))
            asks.append(
                BookLevel(
                    ask + instrument.tick_size * row,
                    Decimal(str(self._random.randint(35, 2400))),
                )
            )
        return OrderBook(
            ticker, bids, asks, datetime.now().isoformat(timespec="seconds")
        )

    def trades(self, ticker: str) -> list[TapeTrade]:
        return list(self._trades[ticker.upper()])

    def portfolio(self) -> Portfolio:
        holdings = []
        for ticker, position in self._positions.items():
            instrument = self.instruments[ticker]
            last = self._prices[ticker]
            quantity = int(position["quantity"])
            average = position["average"]
            value = last * quantity
            holdings.append(
                Holding(
                    ticker,
                    instrument.name,
                    quantity,
                    instrument.lot_size,
                    average,
                    last,
                    value,
                    (last - average) * quantity,
                )
            )
        return Portfolio(
            cash_free=self._cash,
            cash_total=self._cash,
            cash_blocked=Decimal("0"),
            holdings=sorted(holdings, key=lambda row: row.market_value, reverse=True),
            accounts=["ДЕМО-001"],
            received_at=datetime.now().isoformat(timespec="seconds"),
        )

    def orders(self) -> list[SimOrder]:
        return list(reversed(self._orders))

    def add_instrument(self, instrument: Instrument) -> None:
        if instrument.ticker in self.instruments:
            return
        self.instruments[instrument.ticker] = instrument
        price = DEMO_PRICES.get(instrument.ticker, Decimal("100"))
        self._prices[instrument.ticker] = price
        self._opens[instrument.ticker] = price
        self._quotes[instrument.ticker] = self._make_quote(instrument, price)
        self._trades[instrument.ticker] = deque(maxlen=100)
        now = datetime.now().replace(second=0, microsecond=0)
        bars: deque[Candle] = deque(maxlen=300)
        cursor = price * Decimal("0.99")
        for index in range(50):
            close = cursor * (
                Decimal("1") + Decimal(str(self._random.uniform(-0.001, 0.001)))
            )
            bars.append(
                Candle(
                    now - timedelta(minutes=49 - index),
                    cursor,
                    max(cursor, close),
                    min(cursor, close),
                    close,
                    Decimal(str(self._random.randint(30, 400))),
                )
            )
            cursor = close
        bars[-1] = Candle(now, price, price, price, price, Decimal("80"))
        self._candles[instrument.ticker] = bars

    def cancel_order(self, client_order_id: str) -> bool:
        for order in self._orders:
            if order.client_order_id == client_order_id and order.state in (
                OrderState.ACTIVE,
                OrderState.NEW,
            ):
                order.state = OrderState.CANCELLED
                return True
        return False

    def place_order(self, draft: OrderDraft, instrument: Instrument) -> OrderReport:
        quantity = draft.shares(instrument)
        quote = self._quotes[instrument.ticker]
        if draft.order_type is OrderType.MARKET:
            fill_price = quote["ask"] if draft.side is Side.BUY else quote["bid"]
            order = SimOrder(
                draft.client_order_id,
                instrument.ticker,
                draft.side,
                draft.order_type,
                quantity,
                fill_price,
                OrderState.FILLED,
                datetime.now(),
                quantity,
            )
            self._apply_fill(order)
        else:
            order = SimOrder(
                draft.client_order_id,
                instrument.ticker,
                draft.side,
                draft.order_type,
                quantity,
                draft.price,
                OrderState.ACTIVE,
                datetime.now(),
            )
        self._orders.append(order)
        return self._to_report(order)

    def _make_quote(self, instrument: Instrument, last: Decimal) -> dict:
        half_spread = max(instrument.tick_size, last * Decimal("0.00012"))
        bid = (last - half_spread).quantize(instrument.tick_size)
        ask = (last + half_spread).quantize(instrument.tick_size)
        open_price = self._opens[instrument.ticker]
        change = (
            ((last - open_price) / open_price * 100) if open_price else Decimal("0")
        )
        return {
            "ticker": instrument.ticker,
            "last": last,
            "bid": bid,
            "ask": ask,
            "change_pct": change,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }

    def _match_limits(self) -> None:
        for order in self._orders:
            if order.state is not OrderState.ACTIVE:
                continue
            quote = self._quotes[order.ticker]
            crossed = (
                quote["ask"] <= order.price
                if order.side is Side.BUY
                else quote["bid"] >= order.price
            )
            if crossed:
                order.state = OrderState.FILLED
                order.filled_quantity = order.quantity
                self._apply_fill(order)

    def _apply_fill(self, order: SimOrder) -> None:
        notional = order.price * order.quantity
        if order.side is Side.BUY:
            self._cash -= notional
            current = self._positions.get(
                order.ticker, {"quantity": 0, "average": Decimal("0")}
            )
            total_quantity = int(current["quantity"]) + order.quantity
            total_cost = current["average"] * int(current["quantity"]) + notional
            self._positions[order.ticker] = {
                "quantity": total_quantity,
                "average": total_cost / total_quantity,
            }
        else:
            self._cash += notional
            current = self._positions.get(order.ticker)
            if current:
                remaining = max(int(current["quantity"]) - order.quantity, 0)
                if remaining:
                    self._positions[order.ticker] = {
                        "quantity": remaining,
                        "average": current["average"],
                    }
                else:
                    self._positions.pop(order.ticker, None)

    @staticmethod
    def _to_report(order: SimOrder) -> OrderReport:
        return OrderReport(
            order.client_order_id,
            order.ticker,
            order.side.title,
            order.quantity,
            order.filled_quantity,
            order.price,
            order.price if order.state is OrderState.FILLED else Decimal("0"),
            order.state,
            message="Симуляция — заявка не отправлялась в БКС",
        )
