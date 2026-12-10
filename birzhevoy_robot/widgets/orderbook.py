"""Стакан: 20 уровней предложения и спроса с полосами объёма.

Полосы считаются от максимального объёма в текущем снимке; ничего не пересчитывается
в цикле отрисовки, кроме самих прямоугольников.
"""

from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import QRectF, Qt
from PyQt5.QtGui import QColor, QPainter, QPen
from PyQt5.QtWidgets import QSizePolicy, QWidget

from .. import theme
from ..bcs import OrderBook


class OrderBookWidget(QWidget):
    """Стакан. Пустой снимок показывает честный текст, а не нули."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._book: Optional[OrderBook] = None
        self._version = 0
        self.setMinimumWidth(150)
        self.setMinimumHeight(160)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)

    def set_book(self, book: Optional[OrderBook]) -> None:
        self._book = book
        self._version += 1
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = self.rect()
        painter.fillRect(rect, QColor(theme.PANEL))

        book = self._book
        if not book or (not book.bids and not book.asks):
            painter.setPen(QPen(QColor(theme.TEXT_DIM)))
            painter.drawText(rect, Qt.AlignCenter, "Стакан пуст")
            return

        asks = list(book.asks)[:10]
        bids = list(book.bids)[:10]
        volumes = [level.quantity for level in asks + bids] or [1.0]
        top_volume = max(volumes) or 1.0
        row_height = 15
        header = 18

        painter.setFont(theme.mono(9))
        painter.setPen(QPen(QColor(theme.TEXT_DIM)))
        painter.drawText(QRectF(6, 2, rect.width() - 12, 14), Qt.AlignLeft, "Стакан 20×20")

        y = header
        # предложение сверху, от дальнего к ближнему
        for level in reversed(asks):
            if y + row_height > rect.height() / 2 + header:
                break
            self._row(painter, rect, y, level.price, level.quantity, top_volume,
                      theme.DOWN, row_height)
            y += row_height

        spread = ""
        if asks and bids:
            spread = f"спред {asks[0].price - bids[0].price:+.2f}"
        elif asks:
            spread = f"продажа {asks[0].price:.2f}"
        mid = max(rect.height() / 2, y)
        painter.setPen(QPen(QColor(theme.BORDER)))
        painter.drawLine(QRectF(rect.left() + 4, mid, rect.width() - 8, 0).topLeft(),
                         QRectF(rect.right() - 4, mid, rect.width() - 8, 0).topLeft())
        painter.setPen(QPen(QColor(theme.TEXT_DIM)))
        painter.drawText(QRectF(6, mid - 8, rect.width() - 12, 14), Qt.AlignLeft, spread)

        y = mid + 8
        for level in bids:
            if y + row_height > rect.height():
                break
            self._row(painter, rect, y, level.price, level.quantity, top_volume,
                      theme.UP, row_height)
            y += row_height

    def _row(self, painter: QPainter, rect, y: float, price: float, quantity: float,
             top_volume: float, color: str, height: int) -> None:
        bar_width = (rect.width() - 12) * min(quantity / top_volume, 1.0)
        painter.setPen(Qt.NoPen)
        tint = QColor(color)
        tint.setAlpha(45)
        painter.fillRect(QRectF(6, y, bar_width, height - 2), tint)
        painter.setPen(QPen(QColor(color)))
        text = f"{price:.2f}"
        painter.drawText(QRectF(8, y, 70, height - 2), Qt.AlignLeft | Qt.AlignVCenter, text)
        painter.setPen(QPen(QColor(theme.TEXT_DIM)))
        painter.drawText(QRectF(rect.width() - 60, y, 54, height - 2),
                         Qt.AlignRight | Qt.AlignVCenter, f"{quantity:g}")
