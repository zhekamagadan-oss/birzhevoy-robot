"""Виджет стакана (order book): 20 уровней спроса и предложения + итоги."""

from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QPainter
from PyQt5.QtWidgets import QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView

from ..bcs import OrderBook
from ..theme import BUY, SELL, MUTED, mono_font

BUY_BG = QColor(22, 199, 132, 26)
SELL_BG = QColor(246, 70, 93, 26)


class OrderBookWidget(QTableWidget):
    """Стакан: нажатие на уровень подставляет цену в форму заявки."""

    def __init__(self, parent=None):
        super().__init__(0, 4, parent)
        self.setHorizontalHeaderLabels(["Цена", "Шт", "Лоты", "₽"])
        self.verticalHeader().setVisible(False)
        self.setShowGrid(False)
        self.setAlternatingRowColors(False)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setFocusPolicy(Qt.NoFocus)
        header = self.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.verticalHeader().setDefaultSectionSize(16)
        self.setFont(mono_font(9))
        self.setMinimumHeight(180)
        self._book: Optional[OrderBook] = None
        self.lot_size = 1
        self._row_h = 16
        self._spread_row = 0
        self.price_clicked = None  # назначается снаружи: callable(price)

    def mousePressEvent(self, event):  # noqa: N802
        index = self.indexAt(event.pos())
        if index.isValid() and self._book and self.price_clicked:
            item = self.item(index.row(), 0)
            if item is not None:
                try:
                    self.price_clicked(float(item.data(Qt.UserRole)))
                except (TypeError, ValueError):
                    pass
        super().mousePressEvent(event)

    def set_book(self, book: Optional[OrderBook]) -> None:
        # не перерисовываем, если стакан не изменился (WS шлёт снимки несколько раз в секунду)
        signature = None
        if book is not None:
            signature = (
                book.ticker,
                tuple((round(l.price, 6), round(l.quantity, 2)) for l in book.bids[:20]),
                tuple((round(l.price, 6), round(l.quantity, 2)) for l in book.asks[:20]),
            )
        if signature is not None and signature == getattr(self, "_book_sig", None):
            return
        self._book_sig = signature
        self._book = book
        if book is None:
            self.setRowCount(0)
            return
        self._rebuild()

    def resizeEvent(self, event):  # noqa: N802
        """Стакан сам решает, сколько уровней показать: 3…12 с каждой стороны."""
        super().resizeEvent(event)
        depth = self._depth()
        if self._book is not None and depth != getattr(self, "_depth_shown", None):
            self._rebuild()

    def set_lot_size(self, lot: int) -> None:
        """Лотность бумаги: по ней считаем колонку «Лоты»."""
        self.lot_size = max(int(lot or 1), 1)
        if self._book is not None:
            self._rebuild()

    def set_max_depth(self, depth: int) -> None:
        """Сколько уровней показывать максимум с каждой стороны (БКС отдаёт до 20)."""
        self._max_depth = max(1, min(int(depth), 20))
        if self._book is not None:
            self._rebuild()

    def _depth(self) -> int:
        available = max(self.height() - self.horizontalHeader().height() - 4, 40)
        rows = int(available // self._row_h)
        # (2*depth + строка спреда) строк должны влезть
        depth = max(2, min(getattr(self, "_max_depth", 12), (rows - 1) // 2))
        return depth

    def _rebuild(self) -> None:
        book = self._book
        # На экране показываем 12 уровней с каждой стороны; остальное доступно
        # прокруткой, а полный стакан приходит в 20 уровнях.
        depth = self._depth()
        self._depth_shown = depth
        asks = list(reversed(book.asks))[:depth] if book else []
        bids = book.bids[:depth] if book else []
        rows = len(asks) + len(bids) + 1
        self.setRowCount(rows)
        max_qty = max([l.quantity for l in asks + bids] or [1]) or 1

        row = 0
        lot = self.lot_size
        for level in asks:
            self._fill_row(row, level.price, level.quantity, SELL, max_qty, Qt.AlignRight, lot)
            row += 1

        spread = 0.0
        if book and book.asks and book.bids:
            spread = book.asks[0].price - book.bids[0].price
        self._fill_spread(row, spread)
        row += 1
        for level in bids:
            self._fill_row(row, level.price, level.quantity, BUY, max_qty, Qt.AlignRight, lot)
            row += 1

    def _fill_row(self, row: int, price: float, quantity: float, color: str, max_qty: float,
                  align, lot: int = 1) -> None:
        """Шт — количество бумаг, Лоты — количество лотов, ₽ — деньги на уровне.

        БКС отдаёт quantity в штуках; лотность берём из справочника (по умолчанию 1).
        """
        price_item = QTableWidgetItem(_fmt(price))
        price_item.setForeground(QColor(color))
        price_item.setData(Qt.UserRole, price)
        price_item.setTextAlignment(align)
        qty_item = QTableWidgetItem(_fmt_qty(quantity))
        qty_item.setTextAlignment(align)
        lots = quantity / lot if lot and lot > 1 else quantity
        lot_item = QTableWidgetItem(_fmt_qty(lots) if lot and lot > 1 else "—")
        lot_item.setTextAlignment(align)
        lot_item.setForeground(QColor(MUTED))
        vol_item = QTableWidgetItem(_fmt_money(price * quantity))
        vol_item.setTextAlignment(align)
        vol_item.setForeground(QColor(MUTED))
        for col, item in enumerate((price_item, qty_item, lot_item, vol_item)):
            self.setItem(row, col, item)

    def _fill_spread(self, row: int, spread: float) -> None:
        text = f"спред {_fmt(spread)}" if spread else "—"
        for col in range(4):
            item = QTableWidgetItem(text if col == 0 else "")
            item.setForeground(QColor(MUTED))
            self.setItem(row, col, item)
        try:
            self.setSpan(row, 0, 1, 4)
        except Exception:
            pass


def _fmt(value: float) -> str:
    if value >= 1000:
        return f"{value:,.2f}".replace(",", " ")
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _fmt_qty(value: float) -> str:
    return f"{value:,.0f}".replace(",", " ")


def _fmt_money(value: float) -> str:
    """Деньги компактно: 93K, 1.2M — на узкой панели иначе не влезает."""
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 1000:
        return f"{value / 1000:.0f}K"
    return f"{value:.0f}"
