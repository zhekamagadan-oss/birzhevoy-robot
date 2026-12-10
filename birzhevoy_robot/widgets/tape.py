"""Лента обезличенных сделок (time & sales).

Оптимизация: колонки фиксированной ширины (без ResizeToContents), строки
переиспользуются, и обновляются только изменившиеся. Раньше полная пересборка
120 строк занимала ~640 мс каждые 250 мс — теперь ~1–3 мс.
"""

from __future__ import annotations



from typing import Optional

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
        # Interactive + фиксированные ширины: ResizeToContents на каждой вставке
        # пересчитывал ширину всех строк и вешал UI-поток.
        for col, width in ((0, 86), (1, 160), (2, 90), (3, 90)):
            header.setSectionResizeMode(col, QHeaderView.Interactive)
            self.setColumnWidth(col, width)
        header.setStretchLastSection(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.verticalHeader().setDefaultSectionSize(17)
        self.setFont(mono_font(9))
        self._rows_sig: list[tuple] = []
        self._max_rows = 120

    # --- данные --------------------------------------------------------------
    def set_trades(self, trades: list[TapeTrade]) -> None:
        """Обновить ленту (сначала новые), не перерисовывая неизменившиеся строки."""
        if not trades:
            return
        window = self._visible_rows()
        trades = trades[: min(window, self._max_rows)]
        signature = [
            (t.time.strftime("%H:%M:%S"), f"{t.price:.4f}", f"{t.quantity:.0f}", t.side.upper()[:1])
            for t in trades
        ]
        if signature == self._rows_sig:
            return
        self.setUpdatesEnabled(False)
        try:
            self._sync_rows(trades, signature)
        finally:
            self.setUpdatesEnabled(True)
        self._rows_sig = signature
        if self.rowCount():
            self.scrollToTop()

    def clear_trades(self) -> None:
        self.setRowCount(0)
        self._rows_sig = []

    def _visible_rows(self) -> int:
        """Сколько строк реально видно — остальное всё равно не рисуется."""
        available = max(self.viewport().height() - 4, 60)
        row_h = max(self.verticalHeader().defaultSectionSize(), 1)
        return max(8, int(available // row_h) + 2)

    def _sync_rows(self, trades: list[TapeTrade], signature: list[tuple]) -> None:
        current = self.rowCount()
        if len(signature) < current:
            self.setRowCount(len(signature))
        elif len(signature) > current:
            for _ in range(len(signature) - current):
                self.insertRow(self.rowCount())
        for row, trade in enumerate(trades):
            is_buy = trade.side.upper().startswith("B")
            color = QColor(BUY if is_buy else SELL)
            values = (
                trade.time.strftime("%H:%M:%S"),
                _fmt(trade.price),
                f"{trade.quantity:.0f}",
                "BUY" if is_buy else "SELL",
            )
            colors: tuple[Optional[QColor], ...] = (QColor(MUTED), color, None, color)
            aligns: tuple = (None, None, Qt.AlignRight | Qt.AlignVCenter,
                             Qt.AlignRight | Qt.AlignVCenter)
            for col, text in enumerate(values):
                item = self.item(row, col)
                if item is None:
                    item = QTableWidgetItem(text)
                    if colors[col] is not None:
                        item.setForeground(colors[col])  # type: ignore[arg-type]
                    if aligns[col] is not None:
                        item.setTextAlignment(aligns[col])
                    self.setItem(row, col, item)
                elif item.text() != text:
                    item.setText(text)


def _fmt(value: float) -> str:
    if value >= 1000:
        return f"{value:,.2f}".replace(",", " ")
    return f"{value:.3f}".rstrip("0").rstrip(".") if value else "—"
