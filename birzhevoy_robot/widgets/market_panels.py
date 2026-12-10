"""Компактные виджеты стакана и ленты сделок."""

from __future__ import annotations

from decimal import Decimal

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ..bcs_api import OrderBook, TapeTrade

GREEN = QColor("#25c795")
RED = QColor("#f15d75")
MUTED = QColor("#8995a7")


class OrderBookPanel(QFrame):
    price_clicked = pyqtSignal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 9, 10, 8)
        layout.setSpacing(4)
        title_row = QVBoxLayout()
        title = QLabel("СТАКАН")
        title.setProperty("class", "eyebrow")
        self.spread = QLabel("Ожидание данных")
        self.spread.setProperty("class", "muted")
        title_row.addWidget(title)
        title_row.addWidget(self.spread)
        layout.addLayout(title_row)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Цена", "Шт.", "Лоты", "Сумма, ₽"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setDefaultAlignment(
            Qt.AlignRight | Qt.AlignVCenter
        )
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(False)
        self.table.cellClicked.connect(self._on_click)
        layout.addWidget(self.table, 1)

    def set_book(self, book: OrderBook | None, lot_size: int = 1) -> None:
        self.table.setRowCount(0)
        if book is None:
            self.spread.setText("Нет потока стакана")
            return
        asks = sorted(book.asks, key=lambda row: row.price, reverse=True)[:6]
        asks.reverse()
        bids = sorted(book.bids, key=lambda row: row.price, reverse=True)[:6]
        if book.asks and book.bids:
            best_ask = min(row.price for row in book.asks)
            best_bid = max(row.price for row in book.bids)
            spread = best_ask - best_bid
            mid = (best_ask + best_bid) / 2
            spread_pct = spread / mid * 100 if mid else Decimal("0")
            self.spread.setText(
                f"Спред  {float(spread):.4f}  ·  {float(spread_pct):.3f}%"
            )
        else:
            self.spread.setText("Спред недоступен")
        for level in asks:
            self._append_level(level.price, level.quantity, lot_size, RED)
        if asks and bids:
            row = self.table.rowCount()
            self.table.insertRow(row)
            item = QTableWidgetItem("—  СРЕДНЯЯ ЛИНИЯ  —")
            item.setTextAlignment(Qt.AlignCenter)
            item.setForeground(MUTED)
            self.table.setSpan(row, 0, 1, 4)
            self.table.setItem(row, 0, item)
            self.table.setRowHeight(row, 17)
        for level in bids:
            self._append_level(level.price, level.quantity, lot_size, GREEN)

    def _append_level(
        self, price: Decimal, quantity: Decimal, lot_size: int, color: QColor
    ) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        values = (
            _fmt(price),
            _fmt_int(quantity),
            _fmt_int(quantity / max(lot_size, 1)),
            _fmt_int(price * quantity),
        )
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            item.setForeground(color if column == 0 else QColor("#c7d0dc"))
            self.table.setItem(row, column, item)
        self.table.setRowHeight(row, 21)

    def _on_click(self, row: int, column: int) -> None:
        item = self.table.item(row, 0)
        if not item:
            return
        text = item.text().replace(" ", "")
        try:
            value = Decimal(text.replace(",", "."))
        except Exception:
            return
        self.price_clicked.emit(str(value))


class TradeTapePanel(QFrame):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(5)
        title = QLabel("ЛЕНТА СДЕЛОК")
        title.setProperty("class", "eyebrow")
        layout.addWidget(title)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Время", "Цена", "Кол-во", "Сторона"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setDefaultAlignment(
            Qt.AlignLeft | Qt.AlignVCenter
        )
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        layout.addWidget(self.table, 1)

    def set_trades(self, trades: list[TapeTrade] | None) -> None:
        self.table.setRowCount(0)
        for trade in (trades or [])[:120]:
            row = self.table.rowCount()
            self.table.insertRow(row)
            stamp = (
                trade.time.strftime("%H:%M:%S")
                if hasattr(trade.time, "strftime")
                else str(trade.time)
            )
            side = trade.side.upper()
            color = (
                GREEN
                if side in ("BUY", "B", "1")
                else RED
                if side in ("SELL", "S", "2")
                else MUTED
            )
            values = [
                stamp,
                _fmt(trade.price),
                _fmt_int(trade.quantity),
                "BUY" if color == GREEN else "SELL" if color == RED else side or "—",
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                if column == 1 or column == 3:
                    item.setForeground(color)
                self.table.setItem(row, column, item)
            self.table.setRowHeight(row, 21)


def _fmt(value: Decimal) -> str:
    value = Decimal(value)
    precision = 4 if abs(value) < 1 else 2 if abs(value) < 10000 else 0
    return f"{value:,.{precision}f}".replace(",", " ")


def _fmt_int(value: Decimal) -> str:
    try:
        number = int(Decimal(value))
    except Exception:
        number = 0
    return f"{number:,}".replace(",", " ")
