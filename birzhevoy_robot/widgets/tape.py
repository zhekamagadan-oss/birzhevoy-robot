"""Лента обезличенных сделок (time & sales)."""

from __future__ import annotations


from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem

from ..bcs import TapeTrade
from ..theme import BUY, MUTED, SELL, mono_font


class TapeWidget(QTableWidget):
    def __init__(self, parent=None):
        super().__init__(0, 4, parent)
        self.setHorizontalHeaderLabels(["Время", "Цена", "Кол-во", "Сторона"])
        self.verticalHeader().setVisible(False)
        self.setShowGrid(False)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setFocusPolicy(Qt.NoFocus)
        header = self.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.verticalHeader().setDefaultSectionSize(19)
        self.setFont(mono_font(9))
        self._known: set[str] = set()

    def set_trades(self, trades: list[TapeTrade]) -> None:
        """Перерисовать ленту; сохраняем порядок «сначала новые»."""
        trades = trades[:120]
        self.setRowCount(len(trades))
        for row, trade in enumerate(trades):
            is_buy = trade.side.upper().startswith("B")
            color = QColor(BUY if is_buy else SELL)
            time_item = QTableWidgetItem(trade.time.strftime("%H:%M:%S"))
            time_item.setForeground(QColor(MUTED))
            price_item = QTableWidgetItem(_fmt(trade.price))
            price_item.setForeground(color)
            qty_item = QTableWidgetItem(f"{trade.quantity:.0f}")
            qty_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            side_item = QTableWidgetItem("BUY" if is_buy else "SELL")
            side_item.setForeground(color)
            side_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            for col, item in enumerate((time_item, price_item, qty_item, side_item)):
                self.setItem(row, col, item)
        if self.rowCount():
            self.scrollToTop()


def _fmt(value: float) -> str:
    if value >= 1000:
        return f"{value:,.2f}".replace(",", " ")
    return f"{value:.3f}".rstrip("0").rstrip(".") if value else "—"
