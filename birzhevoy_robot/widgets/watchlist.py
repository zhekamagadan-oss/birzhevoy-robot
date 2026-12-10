"""Список бумаг: тикер, название, цена, изменение.

Модель обновляется по котировкам; строки не пересоздаются целиком, если ничего
не поменялось — иначе список «дёргается» на каждом тике.
"""

from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (QAbstractItemView, QHeaderView, QTableWidget,
                             QTableWidgetItem, QWidget)

from .. import theme
from ..bcs import Quote


class Watchlist(QTableWidget):
    """Таблица бумаг. Клик по строке — смена выбранной бумаги."""

    ticker_chosen = pyqtSignal(str, str)     # тикер, класс

    HEADERS = ("Тикер", "Цена", "Δ")

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(0, len(self.HEADERS), parent)
        self.setHorizontalHeaderLabels(self.HEADERS)
        self.verticalHeader().setVisible(False)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.setMinimumWidth(160)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        header = self.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Fixed)
        header.setSectionResizeMode(2, QHeaderView.Fixed)
        self.setColumnWidth(1, 74)
        self.setColumnWidth(2, 62)
        self.horizontalHeader().setFont(theme.app_font(9))
        self._classes: dict[str, str] = {}
        self._quotes: dict[str, Quote] = {}
        self.itemSelectionChanged.connect(self._emit_choice)

    def set_instruments(self, items: list[tuple[str, str, str]]) -> None:
        """Список бумаг: (тикер, название, класс)."""
        self.blockSignals(True)
        self.setRowCount(len(items))
        for row, (ticker, name, class_code) in enumerate(items):
            self._classes[ticker] = class_code
            cell = QTableWidgetItem(ticker)
            cell.setData(Qt.UserRole, ticker)
            cell.setToolTip(f"{name} ({class_code})")
            cell.setFont(theme.mono(9, bold=True))
            self.setItem(row, 0, cell)
            self.setItem(row, 1, QTableWidgetItem("—"))
            self.setItem(row, 2, QTableWidgetItem(""))
        self.blockSignals(False)
        if items and self.currentRow() < 0:
            self.selectRow(0)

    def update_quotes(self, quotes: dict[str, Quote]) -> None:
        self._quotes.update(quotes)
        for row in range(self.rowCount()):
            ticker = self.item(row, 0).text()
            quote = self._quotes.get(ticker)
            if quote is None:
                continue
            price_item = self.item(row, 1)
            price_item.setText(f"{quote.price:.2f}")
            price_item.setForeground(QColor(theme.TEXT))
            change_item = self.item(row, 2)
            change_item.setText(f"{quote.change:+.2f}")
            change_item.setForeground(QColor(theme.UP if quote.change >= 0 else theme.DOWN))

    def _emit_choice(self) -> None:
        row = self.currentRow()
        if row < 0:
            return
        ticker = self.item(row, 0).text()
        self.ticker_chosen.emit(ticker, self._classes.get(ticker, "TQBR"))

    def current_ticker(self) -> str:
        row = self.currentRow()
        return self.item(row, 0).text() if row >= 0 else ""

    def select_ticker(self, ticker: str) -> bool:
        for row in range(self.rowCount()):
            if self.item(row, 0).text() == ticker.upper():
                self.selectRow(row)
                return True
        return False
