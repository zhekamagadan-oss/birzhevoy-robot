"""График свечей со свежим уровнем входа, стопа и тейка.

Рисование без промежуточных объектов: данные приходят снимком, при той же версии
данных перерисовки нет. Уровни рисуются с подписями и всегда той стороны, что
выбрана в форме — «Покупка ↑» или «Продажа ↓».
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QBrush, QColor, QFontMetrics, QPainter, QPen
from PyQt5.QtWidgets import QSizePolicy, QWidget

from .. import theme
from ..bcs import Candle
from ..core import Direction


@dataclass
class ChartLevels:
    """Уровни, которые показывает график: направление, вход, стоп, тейк."""

    direction: Direction
    entry: float = 0.0
    stop: Optional[float] = None
    take: Optional[float] = None
    ticker: str = ""

    @property
    def caption(self) -> str:
        return f"{self.direction.title} {self.direction.arrow}"


class CandleChart(QWidget):
    """Свечной график. Данные — только снимком, версия защищает от лишних перерисовок."""

    MIN_BARS = 20

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._candles: Sequence[Candle] = ()
        self._levels: Optional[ChartLevels] = None
        self._version = 0
        self._drawn_version = -1
        self._last_price = 0.0
        self.setMinimumHeight(180)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setAutoFillBackground(False)

    # --- данные ------------------------------------------------------------
    def set_candles(self, candles: Sequence[Candle], *, force: bool = False) -> None:
        if not force and candles is self._candles:
            return
        # пустой список сохраняем как есть: сравнение по идентичности должно работать
        self._candles = candles if candles is not None else ()
        self._last_price = self._candles[-1].close if self._candles else 0.0
        self._invalidate()

    def set_levels(self, levels: Optional[ChartLevels]) -> None:
        self._levels = levels
        self._invalidate()

    def set_last_price(self, price: float) -> None:
        if abs(price - self._last_price) < 1e-9:
            return
        self._last_price = price
        self._invalidate()

    def _invalidate(self) -> None:
        self._version += 1
        self.update()

    @property
    def version(self) -> int:
        return self._version

    # --- рисование ---------------------------------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802 — имя задаёт Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = self.rect().adjusted(0, 0, -1, -1)
        painter.fillRect(rect, QColor(theme.PANEL))

        pad_left, pad_right, pad_top, pad_bottom = 8, 62, 10, 22
        plot = QRectF(rect.left() + pad_left, rect.top() + pad_top,
                      max(rect.width() - pad_left - pad_right, 10),
                      max(rect.height() - pad_top - pad_bottom, 10))
        levels = self._levels

        low, high = self._range()
        if low is None or high is None or high <= low:
            painter.setPen(QPen(QColor(theme.TEXT_DIM)))
            painter.drawText(rect, Qt.AlignCenter,
                             "Ждём данные: свечи появятся после подключения")
            self._draw_levels_only(painter, plot, levels)
            return

        painter.setPen(QPen(QColor(theme.BORDER), 1))
        painter.drawRect(plot)

        self._draw_grid(painter, plot, low, high)
        self._draw_candles(painter, plot, low, high)
        self._draw_levels(painter, plot, low, high, levels)
        self._draw_price_tag(painter, plot, low, high)

    def _range(self) -> tuple[Optional[float], Optional[float]]:
        prices: list[float] = []
        for candle in self._candles:
            prices.extend((candle.high, candle.low))
        if self._last_price:
            prices.append(self._last_price)
        levels = self._levels
        if levels:
            for value in (levels.entry, levels.stop, levels.take):
                if value:
                    prices.append(value)
        if not prices:
            return None, None
        low, high = min(prices), max(prices)
        pad = (high - low) * 0.08 or max(high * 0.01, 0.01)
        return low - pad, high + pad

    def _y(self, plot: QRectF, low: float, high: float, price: float) -> float:
        span = high - low or 1.0
        return plot.bottom() - (price - low) / span * plot.height()

    def _draw_grid(self, painter: QPainter, plot: QRectF, low: float, high: float) -> None:
        pen = QPen(QColor("#232c37"))
        pen.setStyle(Qt.DotLine)
        painter.setPen(pen)
        for step in range(1, 5):
            y = plot.top() + plot.height() * step / 5
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            price = low + (high - low) * (1 - step / 5)
            painter.setPen(QPen(QColor(theme.TEXT_DIM)))
            painter.setFont(theme.mono(8))
            painter.drawText(QRectF(plot.right() + 3, y - 8, 56, 16),
                             Qt.AlignLeft | Qt.AlignVCenter, f"{price:.2f}")
            painter.setPen(pen)

    def _draw_candles(self, painter: QPainter, plot: QRectF, low: float, high: float) -> None:
        candles = self._candles
        if not candles:
            return
        count = len(candles)
        step = plot.width() / max(count, 1)
        width = max(min(step * 0.68, 14.0), 1.5)
        for index, candle in enumerate(candles):
            x = plot.left() + step * (index + 0.5)
            up = candle.close >= candle.open
            color = QColor(theme.UP if up else theme.DOWN)
            painter.setPen(QPen(color, 1))
            painter.drawLine(QPointF(x, self._y(plot, low, high, candle.high)),
                             QPointF(x, self._y(plot, low, high, candle.low)))
            top = self._y(plot, low, high, max(candle.open, candle.close))
            bottom = self._y(plot, low, high, min(candle.open, candle.close))
            body = QRectF(x - width / 2, top, width, max(bottom - top, 1.0))
            painter.setBrush(QBrush(color) if up else QBrush(color))
            painter.drawRect(body)
        painter.setBrush(Qt.NoBrush)

    def _draw_levels(self, painter: QPainter, plot: QRectF, low: float, high: float,
                     levels: Optional[ChartLevels]) -> None:
        if not levels:
            return
        painter.setFont(theme.mono(8))
        rows = []
        if levels.entry:
            rows.append((levels.entry, theme.ACCENT, "вход"))
        if levels.stop:
            rows.append((levels.stop, theme.DOWN, "стоп"))
        if levels.take:
            rows.append((levels.take, theme.UP, "тейк"))
        for price, color, label in rows:
            if not (low < price < high):
                continue
            y = self._y(plot, low, high, price)
            pen = QPen(QColor(color), 1, Qt.DashLine)
            painter.setPen(pen)
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            text = f"{label} {price:g}"
            metrics = QFontMetrics(painter.font())
            box = QRectF(plot.left() + 4, y - 14, metrics.width(text) + 10, 13)
            painter.fillRect(box, QColor(theme.BG))
            painter.setPen(QPen(QColor(color)))
            painter.drawText(box, Qt.AlignLeft | Qt.AlignVCenter, text)

        # направление сделки — прямо на графике, крупно и однозначно
        caption = levels.caption
        color = theme.UP if levels.direction is Direction.BUY else theme.DOWN
        font = theme.app_font(11, bold=True)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        box = QRectF(plot.left() + 8, plot.top() + 8, metrics.width(caption) + 16, 24)
        painter.fillRect(box, QColor(theme.CHIP_BUY_BG if levels.direction is Direction.BUY
                                     else theme.CHIP_SELL_BG))
        painter.setPen(QPen(QColor(color)))
        painter.drawText(box, Qt.AlignCenter, caption)

    def _draw_levels_only(self, painter: QPainter, plot: QRectF,
                          levels: Optional[ChartLevels]) -> None:
        if not levels:
            return
        painter.setFont(theme.app_font(10, bold=True))
        color = theme.UP if levels.direction is Direction.BUY else theme.DOWN
        painter.setPen(QPen(QColor(color)))
        painter.drawText(plot, Qt.AlignBottom | Qt.AlignLeft,
                         f"{levels.caption}  вход {levels.entry:g}"
                         + (f"  стоп {levels.stop:g}" if levels.stop else "")
                         + (f"  тейк {levels.take:g}" if levels.take else ""))

    def _draw_price_tag(self, painter: QPainter, plot: QRectF, low: float, high: float) -> None:
        if not self._last_price:
            return
        y = self._y(plot, low, high, self._last_price)
        painter.setPen(QPen(QColor(theme.TEXT_DIM), 1, Qt.DotLine))
        painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
        text = f"{self._last_price:.2f}"
        painter.setFont(theme.mono(8))
        metrics = QFontMetrics(painter.font())
        box = QRectF(plot.right() + 2, y - 8, metrics.width(text) + 6, 15)
        painter.fillRect(box, QColor(theme.PANEL_ALT))
        painter.setPen(QPen(QColor(theme.TEXT)))
        painter.drawText(box, Qt.AlignLeft | Qt.AlignVCenter, text)


class TapeWidget(QWidget):
    """Лента сделок: одна строка на сделку, сверху свежие."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._rows: list[tuple[str, str, str]] = []
        self._version = 0
        self.setMinimumWidth(160)

    def set_trades(self, trades, max_rows: int = 18) -> None:
        rows = []
        for trade in list(trades)[:max_rows]:
            time_text = trade.time.strftime("%H:%M:%S") if trade.time else ""
            rows.append((f"{trade.price:.2f}", f"{trade.quantity:g}", time_text))
        if rows == self._rows:
            return
        self._rows = rows
        self._version += 1
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        rect = self.rect()
        painter.fillRect(rect, QColor(theme.PANEL))
        painter.setFont(theme.mono(9))
        painter.setPen(QPen(QColor(theme.TEXT_DIM)))
        painter.drawText(QRectF(6, 2, rect.width() - 12, 16), Qt.AlignLeft, "Цена / шт / время")
        y = 20
        for price, quantity, time_text in self._rows:
            if y > rect.height() - 4:
                break
            painter.setPen(QPen(QColor(theme.TEXT)))
            painter.drawText(QRectF(6, y, 60, 15), Qt.AlignLeft, price)
            painter.setPen(QPen(QColor(theme.TEXT_DIM)))
            painter.drawText(QRectF(66, y, 32, 15), Qt.AlignRight, quantity)
            if self.width() >= 190:
                painter.drawText(QRectF(102, y, 74, 15), Qt.AlignLeft, time_text)
            y += 15
