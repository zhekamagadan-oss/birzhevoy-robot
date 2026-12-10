"""Таблицы журнала и портфеля.

Журнал показывает сторону, статус, стоп и тейк — то, что нужно, чтобы сверить
сделку глазами. Портфель — то, что реально на счёте, без дублей.
"""

from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (QAbstractItemView, QHeaderView, QTableWidget,
                             QTableWidgetItem, QWidget)

from .. import theme
from ..core import Account, Direction, Trade, TradeStatus


def _item(text: str, *, color: Optional[str] = None, bold: bool = False,
          align_right: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    if color:
        item.setForeground(QColor(color))
    if bold:
        font = item.font()
        font.setBold(True)
        item.setFont(font)
    if align_right:
        item.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
    return item


def _signed(value: float, digits: int) -> str:
    """Знак только когда он есть: «0.00», а не «-0.00»."""
    threshold = 10 ** -digits / 2
    text = f"{value:+,.{digits}f}" if abs(value) >= threshold else f"{value:,.{digits}f}"
    return text.replace(",", " ")


STATUS_COLORS = {
    TradeStatus.PENDING: theme.ACCENT,
    TradeStatus.ACTIVE: theme.UP,
    TradeStatus.CLOSING: theme.WARN,
    TradeStatus.CLOSED: theme.TEXT_DIM,
    TradeStatus.REJECTED: theme.DOWN,
    TradeStatus.CANCELLED: theme.TEXT_DIM,
}


class JournalTable(QTableWidget):
    """Журнал сделок: каждая строка — сделка со своим результатом."""

    HEADERS = ("Время", "Бумага", "Сторона", "Кол-во", "Вход", "Стоп", "Тейк",
               "Статус", "Результат", "Комментарий")

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(0, len(self.HEADERS), parent)
        self.setHorizontalHeaderLabels(self.HEADERS)
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(True)
        for index, width in enumerate((66, 60, 98, 56, 66, 66, 66, 92, 136)):
            self.setColumnWidth(index, width)
        self.setMinimumHeight(120)

    def render_trades(self, trades: list[Trade], last_price: dict[str, float]) -> None:
        self.setRowCount(len(trades))
        for row, trade in enumerate(trades):
            sell = trade.direction is Direction.SELL
            side_color = theme.DOWN if sell else theme.UP
            self.setItem(row, 0, _item(trade.created_at.strftime("%H:%M:%S")))
            self.setItem(row, 1, _item(trade.ticker, bold=True))
            self.setItem(row, 2, _item(("Продажа" if sell else "Покупка") + " " + trade.direction.arrow,
                                       color=side_color, bold=True))
            self.setItem(row, 3, _item(str(trade.quantity), align_right=True))
            self.setItem(row, 4, _item(f"{trade.entry_actual:.2f}", align_right=True))
            self.setItem(row, 5, _item(f"{trade.stop:.2f}" if trade.stop else "—",
                                       color=theme.DOWN if trade.stop else None, align_right=True))
            self.setItem(row, 6, _item(f"{trade.take:.2f}" if trade.take else "—",
                                       color=theme.UP if trade.take else None, align_right=True))
            status_text = trade.status.value
            if trade.drifted:
                status_text = "⚠ " + status_text
            self.setItem(row, 7, _item(status_text, color=STATUS_COLORS.get(trade.status, theme.TEXT)))
            self.setItem(row, 8, self._result_item(trade, last_price.get(trade.ticker, 0.0)))
            comment = trade.warning or trade.message or trade.exit_reason
            self.setItem(row, 9, _item(comment, color=theme.WARN if trade.warning else theme.TEXT_DIM))
            self.setRowHeight(row, 22)

    def _result_item(self, trade: Trade, price: float) -> QTableWidgetItem:
        """Результат всегда в пунктах и рублях — так требует пользователь."""
        if trade.status is TradeStatus.CLOSED and trade.pnl_points is not None:
            points, money = trade.pnl_points, trade.pnl or 0.0
        elif trade.status is TradeStatus.ACTIVE and price:
            points, money = trade.points_at(price), trade.pnl_at(price)
        else:
            return _item("—", color=theme.TEXT_DIM, align_right=True)
        color = theme.UP if points > 0 else theme.DOWN if points < 0 else theme.TEXT_DIM
        text = f"{_signed(points, 2)} п. / {_signed(money, 0)} ₽"
        return _item(text, color=color, align_right=True)


class PortfolioTable(QTableWidget):
    """Портфель: бумаги и деньги. Одна строка на тикер."""

    HEADERS = ("Бумага", "Кол-во", "Лотов", "Средняя", "Текущая", "Стоимость", "P&L")

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(0, len(self.HEADERS), parent)
        self.setHorizontalHeaderLabels(self.HEADERS)
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setAlternatingRowColors(True)
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(True)
        for index, width in enumerate((70, 66, 62, 78, 78, 96)):
            self.setColumnWidth(index, width)

    def render_account(self, account: Optional[Account]) -> None:
        if account is None or not account.loaded:
            self.setRowCount(1)
            self.setItem(0, 0, _item("Данные счёта не загружены", color=theme.WARN))
            for column in range(1, len(self.HEADERS)):
                self.setItem(0, column, _item(""))
            return
        holdings = account.positions
        self.setRowCount(len(holdings) + 1)
        for row, holding in enumerate(holdings):
            self.setItem(row, 0, _item(holding.ticker, bold=True))
            self.setItem(row, 1, _item(f"{holding.quantity:,.0f}".replace(",", " "), align_right=True))
            self.setItem(row, 2, _item(f"{holding.lots:,.0f}".replace(",", " "), align_right=True))
            self.setItem(row, 3, _item(f"{holding.average_price:.2f}", align_right=True))
            self.setItem(row, 4, _item(f"{holding.current_price:.2f}", align_right=True))
            self.setItem(row, 5, _item(f"{holding.value_rub:,.0f} ₽".replace(",", " "), align_right=True))
            pnl = holding.pnl_rub
            self.setItem(row, 6, _item(f"{_signed(pnl, 0)} ₽ ({holding.pnl_percent:+.1f}%)",
                                       color=theme.UP if pnl > 0 else theme.DOWN if pnl < 0
                                       else theme.TEXT_DIM, align_right=True))
        row = len(holdings)
        self.setItem(row, 0, _item("Деньги", color=theme.TEXT_DIM))
        self.setItem(row, 1, _item(""))
        self.setItem(row, 2, _item(""))
        self.setItem(row, 3, _item(""))
        self.setItem(row, 4, _item("свободно"))
        self.setItem(row, 5, _item(f"{account.cash_free:,.0f} ₽".replace(",", " "),
                                   bold=True, align_right=True))
        self.setItem(row, 6, _item(f"всего {account.total_value:,.0f} ₽".replace(",", " "),
                                   color=theme.TEXT_DIM, align_right=True))
