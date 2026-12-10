"""Кастомный свечной график на QPainter: OHLC, объём, уровни и crosshair."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from PyQt5.QtCore import QPoint, QRectF, Qt
from PyQt5.QtGui import QColor, QFont, QPainter, QPen
from PyQt5.QtWidgets import QToolTip, QWidget

from ..bcs_api import Candle


BG = QColor("#151b27")
GRID = QColor("#273142")
TEXT = QColor("#8794a8")
UP = QColor("#20c997")
DOWN = QColor("#f05a73")
BLUE = QColor("#6ea4ff")


class CandlestickChart(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(360, 250)
        self.setMouseTracking(True)
        self.candles: list[Candle] = []
        self.last_price = Decimal("0")
        self.stop_price: Decimal | None = None
        self.take_price: Decimal | None = None
        self.ticker = ""
        self.timeframe = "M5"
        self._hover = QPoint(-1, -1)
        self._plot = QRectF()
        self._visible_count = 88

    def set_data(
        self,
        candles: list[Candle],
        *,
        last_price: Decimal | None = None,
        ticker: str = "",
        timeframe: str = "M5",
        stop_price: Decimal | None = None,
        take_price: Decimal | None = None,
    ) -> None:
        self.candles = list(candles[-180:])
        self.last_price = last_price or Decimal("0")
        self.ticker = ticker
        self.timeframe = timeframe
        self.stop_price = stop_price
        self.take_price = take_price
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), BG)
        if not self.candles:
            painter.setPen(TEXT)
            painter.drawText(self.rect(), Qt.AlignCenter, "Ожидание свечей…")
            return

        bars = self.candles[-self._visible_count :]
        width, height = self.width(), self.height()
        left, top, right, bottom = 10.0, 12.0, 66.0, 30.0
        plot = QRectF(
            left, top, max(1, width - left - right), max(1, height - top - bottom)
        )
        volume_height = max(42.0, plot.height() * 0.20)
        price_bottom = plot.bottom() - volume_height
        self._plot = QRectF(
            plot.left(), plot.top(), plot.width(), price_bottom - plot.top()
        )

        values = [float(bar.low) for bar in bars] + [float(bar.high) for bar in bars]
        if self.last_price > 0:
            values.append(float(self.last_price))
        if self.stop_price:
            values.append(float(self.stop_price))
        if self.take_price:
            values.append(float(self.take_price))
        low, high = min(values), max(values)
        spread = high - low
        padding = spread * 0.11 if spread else max(high * 0.002, 0.01)
        low -= padding
        high += padding
        if high == low:
            high += 1
        price_rect = QRectF(
            self._plot.left(), self._plot.top(), self._plot.width(), self._plot.height()
        )

        painter.setFont(QFont("Noto Sans", 8))
        for line in range(6):
            y = price_rect.top() + price_rect.height() * line / 5
            value = high - (high - low) * line / 5
            painter.setPen(QPen(GRID, 1, Qt.DotLine))
            painter.drawLine(
                int(price_rect.left()), int(y), int(price_rect.right()), int(y)
            )
            painter.setPen(TEXT)
            painter.drawText(
                QRectF(price_rect.right() + 5, y - 8, right - 8, 16),
                Qt.AlignLeft | Qt.AlignVCenter,
                _price(value),
            )

        max_volume = max((float(bar.volume) for bar in bars), default=1.0) or 1.0
        slot = price_rect.width() / max(1, len(bars))
        body_width = max(2.0, min(11.0, slot * 0.64))
        x_positions: list[float] = []
        for index, bar in enumerate(bars):
            x = price_rect.left() + (index + 0.5) * slot
            x_positions.append(x)
            open_y = _map(float(bar.open), low, high, price_rect)
            close_y = _map(float(bar.close), low, high, price_rect)
            high_y = _map(float(bar.high), low, high, price_rect)
            low_y = _map(float(bar.low), low, high, price_rect)
            rising = bar.close >= bar.open
            color = UP if rising else DOWN
            painter.setPen(QPen(color, 1.0))
            painter.drawLine(QPoint(int(x), int(high_y)), QPoint(int(x), int(low_y)))
            body_top = min(open_y, close_y)
            body_height = max(1.5, abs(close_y - open_y))
            painter.fillRect(
                QRectF(x - body_width / 2, body_top, body_width, body_height), color
            )
            volume_bar_height = float(bar.volume) / max_volume * (volume_height - 8)
            painter.fillRect(
                QRectF(
                    x - body_width / 2,
                    price_bottom + volume_height - volume_bar_height,
                    body_width,
                    volume_bar_height,
                ),
                QColor(color.red(), color.green(), color.blue(), 105),
            )

        # Разделитель цены и гистограммы объёма.
        painter.setPen(QPen(GRID, 1))
        painter.drawLine(
            int(price_rect.left()),
            int(price_bottom),
            int(price_rect.right()),
            int(price_bottom),
        )

        # Линии последней цены и черновых защитных уровней.
        if self.last_price > 0:
            y = _map(float(self.last_price), low, high, price_rect)
            painter.setPen(QPen(BLUE, 1, Qt.DashLine))
            painter.drawLine(
                int(price_rect.left()), int(y), int(price_rect.right()), int(y)
            )
            tag = QRectF(price_rect.right() + 2, y - 9, right - 3, 18)
            painter.fillRect(tag, BLUE)
            painter.setPen(QColor("#101725"))
            painter.setFont(QFont("Noto Sans", 8, QFont.Bold))
            painter.drawText(tag, Qt.AlignCenter, _price(float(self.last_price)))

        self._draw_level(painter, self.stop_price, "СТОП", DOWN, low, high, price_rect)
        self._draw_level(painter, self.take_price, "ТЕЙК", UP, low, high, price_rect)

        # Временные подписи по оси X.
        labels = 4
        painter.setFont(QFont("Noto Sans", 8))
        painter.setPen(TEXT)
        for i in range(labels + 1):
            index = round((len(bars) - 1) * i / labels)
            stamp = bars[index].time
            text = (
                stamp.strftime("%H:%M")
                if isinstance(stamp, datetime)
                else str(stamp)[-5:]
            )
            x = x_positions[index]
            painter.drawText(
                QRectF(x - 27, price_bottom + volume_height + 4, 54, 14),
                Qt.AlignCenter,
                text,
            )

        if (
            self._hover.x() >= price_rect.left()
            and self._hover.x() <= price_rect.right()
            and self._hover.y() >= price_rect.top()
            and self._hover.y() <= price_rect.bottom()
        ):
            index = max(
                0, min(len(bars) - 1, int((self._hover.x() - price_rect.left()) / slot))
            )
            self._draw_crosshair(
                painter, bars[index], x_positions[index], self._hover.y(), price_rect
            )

    def _draw_level(
        self,
        painter: QPainter,
        value: Decimal | None,
        title: str,
        color: QColor,
        low: float,
        high: float,
        rect: QRectF,
    ) -> None:
        if value is None or value <= 0:
            return
        y = _map(float(value), low, high, rect)
        painter.setPen(QPen(color, 1, Qt.DashLine))
        painter.drawLine(int(rect.left()), int(y), int(rect.right()), int(y))
        painter.setPen(color)
        painter.setFont(QFont("Noto Sans", 8, QFont.Bold))
        painter.drawText(
            QRectF(rect.left() + 6, y - 15, 86, 14),
            Qt.AlignLeft | Qt.AlignVCenter,
            f"{title}  {_price(float(value))}",
        )

    def _draw_crosshair(
        self, painter: QPainter, candle: Candle, x: float, y: float, rect: QRectF
    ) -> None:
        painter.setPen(QPen(QColor("#8390a4"), 1, Qt.DashLine))
        painter.drawLine(int(x), int(rect.top()), int(x), int(rect.bottom()))
        painter.drawLine(int(rect.left()), int(y), int(rect.right()), int(y))
        dt = (
            candle.time.strftime("%H:%M")
            if isinstance(candle.time, datetime)
            else str(candle.time)
        )
        tooltip = (
            f"{dt}  O {_price(float(candle.open))}  H {_price(float(candle.high))}  "
            f"L {_price(float(candle.low))}  C {_price(float(candle.close))}  "
            f"V {float(candle.volume):,.0f}"
        )
        QToolTip.showText(self.mapToGlobal(self._hover), tooltip, self)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._hover = event.pos()
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._hover = QPoint(-1, -1)
        QToolTip.hideText()
        self.update()
        super().leaveEvent(event)


def _map(value: float, low: float, high: float, rect: QRectF) -> float:
    return rect.bottom() - ((value - low) / (high - low)) * rect.height()


def _price(value: float) -> str:
    if abs(value) < 1:
        return f"{value:.4f}"
    if abs(value) < 100:
        return f"{value:.2f}"
    if abs(value) < 10000:
        return f"{value:.2f}"
    return f"{value:,.0f}".replace(",", " ")
