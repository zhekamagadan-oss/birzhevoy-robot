"""Главное окно биржевого терминала.

Представление и взаимодействие находятся здесь; расчёты — в domain.py, HTTP —
в bcs_api.py, а демо-рынок никак не смешивается с реальным счётом.
"""

from __future__ import annotations

import csv
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QColor, QFont
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..bcs_api import BcsClient, Candle, OrderBook, OrderReport, Portfolio
from ..catalog import WATCHLIST
from ..demo import DemoMarket
from ..domain import (
    Instrument,
    OrderDraft,
    OrderState,
    OrderType,
    Quote,
    Side,
    dec,
    validate_order,
)
from ..market_feed import MarketFeed
from ..storage import LocalStore
from ..tasks import AsyncRunner
from ..widgets.candlestick_chart import CandlestickChart
from ..widgets.market_panels import OrderBookPanel, TradeTapePanel
from .connect_dialog import ConnectDialog


class MetricCard(QFrame):
    def __init__(self, caption: str, value: str = "—", parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(3)
        self.caption = QLabel(caption.upper())
        self.caption.setProperty("class", "eyebrow")
        self.value = QLabel(value)
        self.value.setProperty("class", "metric")
        self.value.setWordWrap(False)
        layout.addWidget(self.caption)
        layout.addWidget(self.value)

    def set_value(self, value: str, color: str | None = None) -> None:
        self.value.setText(value)
        self.value.setStyleSheet(f"color:{color};" if color else "")


class HeaderMetric(QWidget):
    def __init__(self, caption: str, value: str, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(118)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        caption_label = QLabel(caption)
        caption_label.setStyleSheet(
            "font-size:9px; color:#7d899b; font-weight:700; letter-spacing:1px"
        )
        self.value_label = QLabel(value)
        self.value_label.setStyleSheet("font-size:13px; color:#e9eff7; font-weight:700")
        layout.addWidget(caption_label)
        layout.addWidget(self.value_label)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Биржевой робот — MOEX / BCS")
        self.setMinimumSize(1180, 740)
        self.resize(1560, 950)

        self.store = LocalStore()
        self.runner = AsyncRunner(self)
        self.runner.completed.connect(self._task_completed)
        self.runner.failed.connect(self._task_failed)
        self._callbacks: dict[str, tuple] = {}
        self._jobs: set[str] = set()

        self.instruments: list[Instrument] = list(WATCHLIST)
        saved_details = self.store.load_instruments()
        if saved_details:
            restored = []
            for item in saved_details:
                try:
                    restored.append(
                        Instrument(
                            str(item.get("ticker") or ""),
                            str(item.get("name") or item.get("ticker") or ""),
                            int(item.get("lot_size") or 1),
                            str(item.get("class_code") or "TQBR"),
                            Decimal(str(item.get("tick_size") or "0.01")),
                        )
                    )
                except (TypeError, ValueError):
                    continue
            self.instruments = restored or list(WATCHLIST)
        else:
            saved = self.store.load_watchlist()
            if saved:
                known = {item.ticker: item for item in WATCHLIST}
                self.instruments = [
                    known.get(ticker, Instrument(ticker, ticker, 1))
                    for ticker in saved
                    if ticker.isalnum()
                ] or list(WATCHLIST)
        self.instrument_by_ticker = {item.ticker: item for item in self.instruments}
        self.demo = DemoMarket(self.instruments)
        self.live_client: BcsClient | None = None
        self.market_feed: MarketFeed | None = None
        self.live_mode = False
        self._connect_pending = False
        self._order_pending = False
        self._active_side = Side.BUY
        self._price_manual = False
        self.current_ticker = (
            "ROSN"
            if "ROSN" in self.instrument_by_ticker
            else self.instruments[0].ticker
        )
        self.timeframe = "M5"
        self.portfolio = self.demo.portfolio()
        self.current_quote: dict[str, Any] = self.demo.quote(self.current_ticker)
        self.current_book: OrderBook | None = self.demo.order_book(self.current_ticker)
        self.current_trades = self.demo.trades(self.current_ticker)
        self.current_candles = self.demo.candles(self.current_ticker)
        self.live_quotes: dict[str, dict[str, Any]] = {}
        self.live_orders: list[OrderReport] = []
        self._verified_tickers: set[str] = set()
        self._feed_versions = (-1, -1, -1)
        self._chart_signature: tuple | None = None

        self._build_ui()
        self._set_price_precision(self.instrument_by_ticker[self.current_ticker])
        self._set_side(Side.BUY)
        self._set_price_from_market()
        self._select_nav(0)
        self._render_demo()
        self._refresh_journal()

        self.demo_timer = QTimer(self)
        self.demo_timer.setInterval(800)
        self.demo_timer.timeout.connect(self._demo_tick)
        self.demo_timer.start()

        self.feed_timer = QTimer(self)
        self.feed_timer.setInterval(250)
        self.feed_timer.timeout.connect(self._sync_live_feed)
        self.feed_timer.start()

        self.live_quote_timer = QTimer(self)
        self.live_quote_timer.setInterval(3000)
        self.live_quote_timer.timeout.connect(self._refresh_live_quotes)

        self.portfolio_timer = QTimer(self)
        self.portfolio_timer.setInterval(10000)
        self.portfolio_timer.timeout.connect(self._refresh_live_portfolio)

        self.orders_timer = QTimer(self)
        self.orders_timer.setInterval(5000)
        self.orders_timer.timeout.connect(self._refresh_live_orders)

        self.candles_timer = QTimer(self)
        self.candles_timer.setInterval(60000)
        self.candles_timer.timeout.connect(self._load_live_candles)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(10, 9, 10, 8)
        root_layout.setSpacing(8)

        root_layout.addWidget(self._build_header())
        root_layout.addWidget(self._build_navigation())

        self.pages = QStackedWidget()
        self.trade_page = self._build_trade_page()
        self.portfolio_page = self._build_portfolio_page()
        self.journal_page = self._build_journal_page()
        self.pages.addWidget(self.trade_page)
        self.pages.addWidget(self.portfolio_page)
        self.pages.addWidget(self.journal_page)
        root_layout.addWidget(self.pages, 1)
        self.setCentralWidget(root)
        self.statusBar().showMessage(
            "Демо-режим · синтетические котировки · реальные заявки не отправляются"
        )

    def _build_header(self) -> QFrame:
        header = QFrame()
        header.setObjectName("Card")
        header.setMinimumHeight(67)
        layout = QHBoxLayout(header)
        layout.setContentsMargins(15, 9, 14, 9)
        layout.setSpacing(13)

        brand_box = QVBoxLayout()
        brand_box.setSpacing(2)
        brand = QLabel("БИРЖЕВОЙ РОБОТ")
        brand.setStyleSheet(
            "font-size: 15px; font-weight: 800; letter-spacing: 1.6px; color: #ecf2f8"
        )
        sub = QLabel("MOEX  ·  BCS TRADE API")
        sub.setStyleSheet("font-size: 9px; color: #7e8a9c; letter-spacing: 1px")
        brand_box.addWidget(brand)
        brand_box.addWidget(sub)
        layout.addLayout(brand_box)

        self.mode_label = QLabel("ДЕМО  ·  СИМУЛЯЦИЯ")
        self.mode_label.setAlignment(Qt.AlignCenter)
        self.mode_label.setMinimumWidth(142)
        self.mode_label.setStyleSheet(
            "background:#3c3020; color:#f0bd68; border:1px solid #73572c; border-radius:12px; padding:5px 9px; font-size:10px; font-weight:800; letter-spacing:.5px"
        )
        layout.addWidget(self.mode_label)

        layout.addStretch(1)
        self.free_metric = self._header_metric("СВОБОДНО", "1 000 000 ₽")
        self.portfolio_metric = self._header_metric("ПОРТФЕЛЬ", "1 000 000 ₽")
        self.pnl_metric = self._header_metric("P&L", "0 ₽")
        layout.addWidget(self.free_metric)
        layout.addWidget(self._vertical_divider())
        layout.addWidget(self.portfolio_metric)
        layout.addWidget(self._vertical_divider())
        layout.addWidget(self.pnl_metric)
        layout.addWidget(self._vertical_divider())

        self.connection_label = QLabel("●  Локальная симуляция")
        self.connection_label.setStyleSheet("color:#e5b45e; font-weight:600")
        layout.addWidget(self.connection_label)
        self.connect_button = QPushButton("Подключить БКС")
        self.connect_button.setObjectName("PrimaryButton")
        self.connect_button.clicked.connect(self._toggle_connection)
        layout.addWidget(self.connect_button)
        return header

    def _header_metric(self, title: str, value: str) -> HeaderMetric:
        return HeaderMetric(title, value)

    def _vertical_divider(self) -> QFrame:
        line = QFrame()
        line.setFrameShape(QFrame.VLine)
        line.setStyleSheet("color:#2c3544; max-width:1px")
        return line

    def _build_navigation(self) -> QWidget:
        nav = QWidget()
        layout = QHBoxLayout(nav)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(0)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: list[QPushButton] = []
        for index, label in enumerate(("Торговля", "Портфель", "Журнал")):
            button = QPushButton(label)
            button.setObjectName("TabButton")
            button.setCheckable(True)
            self.nav_group.addButton(button, index)
            self.nav_buttons.append(button)
            layout.addWidget(button)
        self.nav_group.idClicked.connect(self._select_nav)
        layout.addStretch(1)
        self.market_mode_hint = QLabel("ДАННЫЕ · СИМУЛЯЦИЯ")
        self.market_mode_hint.setStyleSheet(
            "color:#8490a2; font-size:10px; font-weight:700; letter-spacing:.7px; padding-right:8px"
        )
        layout.addWidget(self.market_mode_hint)
        return nav

    def _build_trade_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Vertical)
        splitter.setChildrenCollapsible(False)

        upper = QSplitter(Qt.Horizontal)
        upper.setChildrenCollapsible(False)
        self.watchlist_panel = self._build_watchlist()
        self.chart_panel = self._build_chart_panel()
        self.right_splitter = QSplitter(Qt.Vertical)
        self.right_splitter.setChildrenCollapsible(False)
        self.orderbook_panel = OrderBookPanel()
        self.orderbook_panel.setMinimumHeight(175)
        self.orderbook_panel.price_clicked.connect(self._use_book_price)
        self.ticket_panel = self._build_ticket_panel()
        self.right_splitter.addWidget(self.orderbook_panel)
        self.right_splitter.addWidget(self.ticket_panel)
        self.right_splitter.setSizes([260, 385])
        upper.addWidget(self.watchlist_panel)
        upper.addWidget(self.chart_panel)
        upper.addWidget(self.right_splitter)
        upper.setSizes([310, 665, 430])
        upper.setStretchFactor(0, 0)
        upper.setStretchFactor(1, 1)
        upper.setStretchFactor(2, 0)

        self.bottom_tabs = QTabWidget()
        self.tape_panel = TradeTapePanel()
        self.bottom_tabs.addTab(self.tape_panel, "Лента сделок")
        self.orders_page = self._build_orders_page()
        self.bottom_tabs.addTab(self.orders_page, "Заявки")
        splitter.addWidget(upper)
        splitter.addWidget(self.bottom_tabs)
        splitter.setSizes([580, 240])
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter)
        return page

    def _build_watchlist(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        card.setMinimumWidth(250)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 9, 10, 8)
        layout.setSpacing(7)

        head = QHBoxLayout()
        title = QLabel("АКЦИИ MOEX")
        title.setProperty("class", "eyebrow")
        self.watchlist_count = QLabel("18 бумаг")
        self.watchlist_count.setStyleSheet("color:#7f8a9b; font-size:10px")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.watchlist_count)
        layout.addLayout(head)

        self.watch_search = QLineEdit()
        self.watch_search.setPlaceholderText("Поиск тикера или названия…")
        self.watch_search.textChanged.connect(self._filter_watchlist)
        layout.addWidget(self.watch_search)

        self.watchlist_table = QTableWidget(0, 4)
        self.watchlist_table.setHorizontalHeaderLabels(["Тикер", "Бумага", "Цена", "%"])
        self.watchlist_table.verticalHeader().setVisible(False)
        self.watchlist_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeToContents
        )
        self.watchlist_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.Stretch
        )
        self.watchlist_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeToContents
        )
        self.watchlist_table.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.ResizeToContents
        )
        self.watchlist_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.watchlist_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.watchlist_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.watchlist_table.setFocusPolicy(Qt.NoFocus)
        self.watchlist_table.setShowGrid(False)
        self.watchlist_table.setAlternatingRowColors(True)
        self.watchlist_table.cellClicked.connect(self._watchlist_clicked)
        layout.addWidget(self.watchlist_table, 1)

        add_row = QHBoxLayout()
        self.add_ticker_edit = QLineEdit()
        self.add_ticker_edit.setPlaceholderText("Тикер, например AFLT")
        self.add_ticker_edit.returnPressed.connect(self._add_ticker)
        add_button = QPushButton("+ Добавить")
        add_button.clicked.connect(self._add_ticker)
        add_row.addWidget(self.add_ticker_edit, 1)
        add_row.addWidget(add_button)
        layout.addLayout(add_row)
        hint = QLabel("Нажмите строку, чтобы открыть инструмент")
        hint.setProperty("class", "muted")
        hint.setStyleSheet("font-size:10px")
        layout.addWidget(hint)
        return card

    def _build_chart_panel(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 8)
        layout.setSpacing(7)

        header = QHBoxLayout()
        symbol_box = QVBoxLayout()
        symbol_box.setSpacing(0)
        self.chart_symbol = QLabel("ROSN")
        self.chart_symbol.setStyleSheet(
            "font-size:19px; font-weight:800; color:#edf3fa"
        )
        self.chart_name = QLabel("Роснефть · TQBR")
        self.chart_name.setProperty("class", "muted")
        symbol_box.addWidget(self.chart_symbol)
        symbol_box.addWidget(self.chart_name)
        header.addLayout(symbol_box)
        header.addSpacing(14)
        self.chart_price = QLabel("—")
        self.chart_price.setStyleSheet("font-size:21px; font-weight:800; color:#f1f5fa")
        header.addWidget(self.chart_price)
        self.chart_change = QLabel("—")
        self.chart_change.setProperty("class", "muted")
        header.addWidget(self.chart_change)
        header.addStretch(1)
        self.quote_details = QLabel("БИД —   ·   АСК —")
        self.quote_details.setStyleSheet("color:#8b98aa; font-size:11px")
        header.addWidget(self.quote_details)
        layout.addLayout(header)

        toolbar = QHBoxLayout()
        self.chart_status = QLabel("Демо-данные")
        self.chart_status.setStyleSheet("color:#8b98aa; font-size:10px")
        toolbar.addWidget(self.chart_status)
        toolbar.addStretch(1)
        self.timeframe_group = QButtonGroup(self)
        self.timeframe_group.setExclusive(True)
        for tf in ("M1", "M5", "M15", "M30", "H1", "D"):
            button = QPushButton(tf)
            button.setCheckable(True)
            button.setObjectName("TimeframeButton")
            self.timeframe_group.addButton(button)
            button.clicked.connect(
                lambda checked, tf=tf: checked and self._change_timeframe(tf)
            )
            toolbar.addWidget(button)
            if tf == self.timeframe:
                button.setChecked(True)
        layout.addLayout(toolbar)

        self.chart = CandlestickChart()
        layout.addWidget(self.chart, 1)
        footer = QHBoxLayout()
        footnote = QLabel(
            "OHLCV по наведению  ·  уровни стопа/тейка — только визуальные, не биржевые заявки"
        )
        footnote.setStyleSheet("color:#8490a2; font-size:10px")
        footer.addWidget(footnote)
        footer.addStretch(1)
        self.chart_time = QLabel("—")
        self.chart_time.setStyleSheet("color:#6f7b8e; font-size:10px")
        footer.addWidget(self.chart_time)
        layout.addLayout(footer)
        return card

    def _build_ticket_panel(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        card.setMinimumHeight(320)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(11, 9, 11, 9)
        layout.setSpacing(7)

        title_row = QHBoxLayout()
        title = QLabel("ЗАЯВКА")
        title.setProperty("class", "eyebrow")
        self.ticket_symbol = QLabel("ROSN")
        self.ticket_symbol.setStyleSheet("color:#dbe5f0; font-weight:700")
        title_row.addWidget(title)
        title_row.addStretch(1)
        title_row.addWidget(self.ticket_symbol)
        layout.addLayout(title_row)

        side_row = QHBoxLayout()
        side_caption = QLabel("Направление")
        side_caption.setStyleSheet("color:#9ca8b9")
        side_row.addWidget(side_caption)
        side_row.addStretch(1)
        self.buy_select = QPushButton("ПОКУПКА")
        self.buy_select.setCheckable(True)
        self.buy_select.clicked.connect(lambda: self._set_side(Side.BUY))
        self.sell_select = QPushButton("ПРОДАЖА")
        self.sell_select.setCheckable(True)
        self.sell_select.clicked.connect(lambda: self._set_side(Side.SELL))
        self.side_group = QButtonGroup(self)
        self.side_group.setExclusive(True)
        self.side_group.addButton(self.buy_select)
        self.side_group.addButton(self.sell_select)
        self.buy_select.setChecked(True)
        side_row.addWidget(self.buy_select)
        side_row.addWidget(self.sell_select)
        layout.addLayout(side_row)

        form = QGridLayout()
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(6)
        self.order_type = QComboBox()
        self.order_type.addItem("Лимитная", OrderType.LIMIT)
        self.order_type.addItem("Рыночная", OrderType.MARKET)
        self.lots_spin = QSpinBox()
        self.lots_spin.setRange(1, 100000)
        self.lots_spin.setValue(1)
        self.price_spin = self._price_spin()
        self.stop_spin = self._price_spin()
        self.take_spin = self._price_spin()
        self.stop_spin.setSpecialValueText("—")
        self.take_spin.setSpecialValueText("—")
        form.addWidget(self._field_label("Тип"), 0, 0)
        form.addWidget(self.order_type, 0, 1)
        form.addWidget(self._field_label("Лоты"), 0, 2)
        form.addWidget(self.lots_spin, 0, 3)
        form.addWidget(self._field_label("Цена"), 1, 0)
        form.addWidget(self.price_spin, 1, 1)
        form.addWidget(self._field_label("Стоп, ₽"), 1, 2)
        form.addWidget(self.stop_spin, 1, 3)
        form.addWidget(self._field_label("Тейк, ₽"), 2, 0)
        form.addWidget(self.take_spin, 2, 1)
        form.addWidget(self._field_label("Шаг"), 2, 2)
        self.tick_label = QLabel("0.01 ₽")
        self.tick_label.setStyleSheet("color:#b1bdcb")
        form.addWidget(self.tick_label, 2, 3)
        form.setColumnStretch(1, 1)
        form.setColumnStretch(3, 1)
        layout.addLayout(form)

        self.estimate_label = QLabel("1 лот  ·  оценка суммы —")
        self.estimate_label.setStyleSheet(
            "color:#d8e0eb; font-size:11px; font-weight:600"
        )
        layout.addWidget(self.estimate_label)
        self.risk_estimate_label = QLabel("Риск / цель: не заданы")
        self.risk_estimate_label.setStyleSheet("color:#93a0b1; font-size:10px")
        layout.addWidget(self.risk_estimate_label)
        protection_note = QLabel(
            "Стоп/тейк не отправляются как биржевые стоп-заявки и не закрывают позицию автоматически."
        )
        protection_note.setWordWrap(True)
        protection_note.setStyleSheet(
            "color:#d6b36f; font-size:10px; background:#28251e; padding:6px; border-radius:5px"
        )
        layout.addWidget(protection_note)
        self.order_guard_label = QLabel("DEMO · синтетические данные")
        self.order_guard_label.setStyleSheet(
            "color:#e5b45e; font-size:10px; font-weight:700"
        )
        layout.addWidget(self.order_guard_label)

        actions = QHBoxLayout()
        self.buy_button = QPushButton("КУПИТЬ")
        self.buy_button.setObjectName("BuyButton")
        self.sell_button = QPushButton("ПРОДАТЬ")
        self.sell_button.setObjectName("SellButton")
        self.buy_button.clicked.connect(lambda: self._submit_order(Side.BUY))
        self.sell_button.clicked.connect(lambda: self._submit_order(Side.SELL))
        actions.addWidget(self.buy_button, 1)
        actions.addWidget(self.sell_button, 1)
        layout.addLayout(actions)

        self.order_type.currentIndexChanged.connect(self._order_type_changed)
        self.lots_spin.valueChanged.connect(self._update_estimate)
        self.price_spin.valueChanged.connect(self._on_price_edited)
        self.stop_spin.valueChanged.connect(self._update_risk_lines)
        self.take_spin.valueChanged.connect(self._update_risk_lines)
        self.order_type.setCurrentIndex(0)
        return card

    def _build_orders_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 7, 8, 7)
        layout.setSpacing(6)
        top = QHBoxLayout()
        label = QLabel("История заявок и статусы брокера")
        label.setStyleSheet("color:#aab5c4; font-size:11px")
        top.addWidget(label)
        top.addStretch(1)
        self.cancel_button = QPushButton("Отменить выбранную")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self._cancel_selected_order)
        top.addWidget(self.cancel_button)
        refresh = QPushButton("Обновить")
        refresh.clicked.connect(self._refresh_live_orders)
        top.addWidget(refresh)
        layout.addLayout(top)
        self.orders_table = QTableWidget(0, 7)
        self.orders_table.setHorizontalHeaderLabels(
            ["Время", "Тикер", "Сторона", "Шт.", "Цена", "Исполнено", "Статус"]
        )
        self._configure_table(self.orders_table)
        self.orders_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeToContents
        )
        self.orders_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeToContents
        )
        self.orders_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeToContents
        )
        self.orders_table.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.ResizeToContents
        )
        self.orders_table.horizontalHeader().setSectionResizeMode(
            4, QHeaderView.ResizeToContents
        )
        self.orders_table.horizontalHeader().setSectionResizeMode(
            5, QHeaderView.ResizeToContents
        )
        self.orders_table.horizontalHeader().setSectionResizeMode(
            6, QHeaderView.Stretch
        )
        self.orders_table.itemSelectionChanged.connect(self._update_cancel_button)
        layout.addWidget(self.orders_table, 1)
        return page

    def _build_portfolio_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        title_row = QHBoxLayout()
        title = QLabel("Портфель")
        title.setStyleSheet("font-size:20px; font-weight:700")
        self.portfolio_source = QLabel("ДЕМО-ПОРТФЕЛЬ · СИМУЛЯЦИЯ")
        self.portfolio_source.setStyleSheet(
            "color:#e5b45e; font-weight:700; font-size:10px; letter-spacing:.8px"
        )
        title_row.addWidget(title)
        title_row.addSpacing(10)
        title_row.addWidget(self.portfolio_source)
        title_row.addStretch(1)
        refresh_button = QPushButton("Обновить портфель")
        refresh_button.clicked.connect(self._refresh_live_portfolio)
        title_row.addWidget(refresh_button)
        layout.addLayout(title_row)

        cards = QHBoxLayout()
        self.pf_free_card = MetricCard("Свободные средства")
        self.pf_total_card = MetricCard("Оценка портфеля")
        self.pf_securities_card = MetricCard("Стоимость бумаг")
        self.pf_pnl_card = MetricCard("Нереализованный P&L")
        for card in (
            self.pf_free_card,
            self.pf_total_card,
            self.pf_securities_card,
            self.pf_pnl_card,
        ):
            cards.addWidget(card, 1)
        layout.addLayout(cards)

        holdings_card = QFrame()
        holdings_card.setObjectName("Card")
        holding_layout = QVBoxLayout(holdings_card)
        holding_layout.setContentsMargins(12, 10, 12, 10)
        heading = QLabel("ПОЗИЦИИ")
        heading.setProperty("class", "eyebrow")
        holding_layout.addWidget(heading)
        self.portfolio_table = QTableWidget(0, 8)
        self.portfolio_table.setHorizontalHeaderLabels(
            ["Тикер", "Бумага", "Шт.", "Лоты", "Средняя", "Текущая", "Стоимость", "P&L"]
        )
        self._configure_table(self.portfolio_table)
        self.portfolio_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeToContents
        )
        self.portfolio_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.Stretch
        )
        for column in range(2, 8):
            self.portfolio_table.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeToContents
            )
        self.portfolio_table.cellDoubleClicked.connect(self._portfolio_row_clicked)
        holding_layout.addWidget(self.portfolio_table, 1)
        layout.addWidget(holdings_card, 1)
        return page

    def _build_journal_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)
        top = QHBoxLayout()
        title = QLabel("Журнал")
        title.setStyleSheet("font-size:20px; font-weight:700")
        hint = QLabel(
            "Локальная история действий и ответов брокера · токены не записываются"
        )
        hint.setStyleSheet("color:#8995a7")
        top.addWidget(title)
        top.addSpacing(8)
        top.addWidget(hint)
        top.addStretch(1)
        refresh = QPushButton("Обновить")
        refresh.clicked.connect(self._refresh_journal)
        export = QPushButton("Экспорт CSV")
        export.clicked.connect(self._export_journal)
        top.addWidget(refresh)
        top.addWidget(export)
        layout.addLayout(top)

        card = QFrame()
        card.setObjectName("Card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(10, 9, 10, 8)
        self.journal_table = QTableWidget(0, 8)
        self.journal_table.setHorizontalHeaderLabels(
            [
                "Время",
                "Событие",
                "Тикер",
                "Сторона",
                "Кол-во",
                "Цена",
                "Статус",
                "Детали",
            ]
        )
        self._configure_table(self.journal_table)
        for column in range(7):
            self.journal_table.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeToContents
            )
        self.journal_table.horizontalHeader().setSectionResizeMode(
            7, QHeaderView.Stretch
        )
        card_layout.addWidget(self.journal_table)
        layout.addWidget(card, 1)
        return page

    @staticmethod
    def _field_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setStyleSheet("color:#9aa6b7; font-size:10px")
        return label

    def _set_price_precision(self, instrument: Instrument) -> None:
        decimals = max(2, min(6, max(0, -instrument.tick_size.as_tuple().exponent)))
        for spin in (self.price_spin, self.stop_spin, self.take_spin):
            previous = spin.blockSignals(True)
            spin.setDecimals(decimals)
            spin.setSingleStep(float(instrument.tick_size))
            spin.blockSignals(previous)
        self.tick_label.setText(f"{instrument.tick_size} ₽")

    @staticmethod
    def _price_spin() -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setDecimals(4)
        spin.setRange(0, 10_000_000_000)
        spin.setSingleStep(0.01)
        spin.setKeyboardTracking(False)
        spin.setAlignment(Qt.AlignRight)
        return spin

    @staticmethod
    def _configure_table(table: QTableWidget) -> None:
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setFocusPolicy(Qt.NoFocus)
        table.setShowGrid(False)
        table.setAlternatingRowColors(True)

    # ------------------------------------------------------------ interaction
    def _select_nav(self, index: int) -> None:
        if index < 0 or index >= self.pages.count():
            return
        self.pages.setCurrentIndex(index)
        self.nav_buttons[index].setChecked(True)

    def _toggle_connection(self) -> None:
        if self.live_mode:
            self._disconnect_live()
            return
        dialog = ConnectDialog(self)
        if dialog.exec_() != ConnectDialog.Accepted:
            return
        client = BcsClient(dialog.refresh_token, write_access=dialog.write_access)
        self._connect_pending = True
        self.connect_button.setEnabled(False)
        self.connection_label.setText("●  Проверка БКС…")
        self.connection_label.setStyleSheet("color:#e5b45e; font-weight:600")
        self.statusBar().showMessage(
            "Проверяем токен и читаем счёт. Торговые действия не выполняются…"
        )

        def connected(portfolio: Portfolio) -> None:
            self._connect_pending = False
            self.live_mode = True
            self._price_manual = False
            self.live_client = client
            self.portfolio = portfolio
            self.market_feed = MarketFeed(client)
            self.market_feed.start(self.instrument_by_ticker[self.current_ticker])
            self._verified_tickers.clear()
            self._feed_versions = (-1, -1, -1)
            self.demo_timer.stop()
            self.live_quote_timer.start()
            self.portfolio_timer.start()
            self.orders_timer.start()
            self.candles_timer.start()
            self.connect_button.setEnabled(True)
            self.connect_button.setText("Отключить счёт")
            self.mode_label.setText("РЕАЛЬНЫЙ СЧЁТ  ·  БКС")
            self.mode_label.setStyleSheet(
                "background:#3a2028; color:#ff8190; border:1px solid #884254; border-radius:12px; padding:5px 9px; font-size:10px; font-weight:800"
            )
            self.connection_label.setText("●  Подключено")
            self.connection_label.setStyleSheet("color:#25c795; font-weight:700")
            self.market_mode_hint.setText("ДАННЫЕ · BCS TRADE API")
            self.portfolio_source.setText("РЕАЛЬНЫЙ СЧЁТ · BCS TRADE API")
            self.portfolio_source.setStyleSheet(
                "color:#ff8190; font-weight:700; font-size:10px; letter-spacing:.8px"
            )
            self.store.record(
                "CONNECT",
                details="Авторизация БКС успешна; токен оставлен только в памяти.",
            )
            self.statusBar().showMessage(
                "Счёт подключён. Перед каждой реальной заявкой будет показано подтверждение."
            )
            self._update_order_buttons()
            self._load_instrument_catalog()
            self._refresh_live_quotes()
            self._refresh_live_orders()
            self._load_live_candles()
            self._render_portfolio()
            self._refresh_journal()

        def failed(error: object) -> None:
            self._connect_pending = False
            self.connect_button.setEnabled(True)
            client.clear()
            message = str(error)
            self.connection_label.setText("●  Не подключено")
            self.connection_label.setStyleSheet("color:#f15d75; font-weight:600")
            self.statusBar().showMessage(f"Подключение не удалось: {message}", 12000)
            QMessageBox.warning(self, "Не удалось подключить БКС", message)

        self._run_job("connect", client.check_connection, connected, failed)

    def _disconnect_live(self) -> None:
        if self._order_pending:
            QMessageBox.information(
                self,
                "Заявка отправляется",
                "Дождитесь ответа БКС по текущей заявке, прежде чем отключать счёт.",
            )
            return
        answer = QMessageBox.question(
            self,
            "Отключить реальный счёт?",
            "Данные счёта перестанут обновляться. Открытые позиции и заявки останутся в БКС; приложение не будет за ними следить.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        if self.market_feed:
            self.market_feed.stop()
            self.market_feed = None
        if self.live_client:
            self.live_client.clear()
            self.live_client = None
        self.live_mode = False
        self._price_manual = False
        self.portfolio_timer.stop()
        self.orders_timer.stop()
        self.live_quote_timer.stop()
        self.candles_timer.stop()
        self.live_quotes.clear()
        self.live_orders.clear()
        self._verified_tickers.clear()
        self.portfolio = self.demo.portfolio()
        self.demo_timer.start()
        self.connect_button.setText("Подключить БКС")
        self.mode_label.setText("ДЕМО  ·  СИМУЛЯЦИЯ")
        self.mode_label.setStyleSheet(
            "background:#3c3020; color:#f0bd68; border:1px solid #73572c; border-radius:12px; padding:5px 9px; font-size:10px; font-weight:800"
        )
        self.connection_label.setText("●  Локальная симуляция")
        self.connection_label.setStyleSheet("color:#e5b45e; font-weight:600")
        self.market_mode_hint.setText("ДАННЫЕ · СИМУЛЯЦИЯ")
        self.portfolio_source.setText("ДЕМО-ПОРТФЕЛЬ · СИМУЛЯЦИЯ")
        self.portfolio_source.setStyleSheet(
            "color:#e5b45e; font-weight:700; font-size:10px; letter-spacing:.8px"
        )
        self.store.record(
            "DISCONNECT", details="Реальный счёт отключён; заявок не отправляли."
        )
        self.statusBar().showMessage(
            "Режим переключён на симуляцию. Реальные заявки больше не отправляются."
        )
        self._update_order_buttons()
        self._render_demo()
        self._refresh_journal()

    def _set_side(self, side: Side) -> None:
        self._active_side = side
        self.buy_select.setChecked(side is Side.BUY)
        self.sell_select.setChecked(side is Side.SELL)
        self.buy_select.setObjectName("ActiveBuy" if side is Side.BUY else "SideBuy")
        self.sell_select.setObjectName("SideSell" if side is Side.BUY else "ActiveSell")
        self.buy_select.style().unpolish(self.buy_select)
        self.buy_select.style().polish(self.buy_select)
        self.sell_select.style().unpolish(self.sell_select)
        self.sell_select.style().polish(self.sell_select)
        if not self._price_manual:
            self._set_price_from_market()
        self._update_risk_lines()
        self._update_estimate()

    def _order_type_changed(self, *_args) -> None:
        is_limit = self.order_type.currentData() is OrderType.LIMIT
        self.price_spin.setEnabled(is_limit)
        self._set_price_from_market(force=not is_limit)
        self._update_estimate()

    def _set_price_from_market(self, force: bool = False) -> None:
        if self._price_manual and not force:
            return
        quote = self._quote_model()
        if self.order_type.currentData() is OrderType.MARKET:
            price = quote.price_for(self._active_side)
        else:
            price = quote.last or quote.price_for(self._active_side)
        if price <= 0:
            return
        previous = self.price_spin.blockSignals(True)
        self.price_spin.setValue(float(price))
        self.price_spin.blockSignals(previous)
        self._update_estimate()

    def _on_price_edited(self, *_args) -> None:
        self._price_manual = True
        self._update_estimate()

    def _change_timeframe(self, timeframe: str) -> None:
        self.timeframe = timeframe
        for button in self.timeframe_group.buttons():
            button.setObjectName(
                "TimeframeActive" if button.text() == timeframe else "TimeframeButton"
            )
            button.style().unpolish(button)
            button.style().polish(button)
        if self.live_mode:
            self._load_live_candles()
        else:
            self.current_candles = _aggregate_demo_candles(
                self.demo.candles(self.current_ticker), timeframe
            )
            self._render_market()

    def _use_book_price(self, text: str) -> None:
        try:
            value = float(Decimal(text))
        except Exception:
            return
        self.order_type.setCurrentIndex(0)
        self.price_spin.setValue(value)
        self.statusBar().showMessage(
            f"Цена {text} ₽ перенесена в лимитную заявку", 3500
        )

    def _watchlist_clicked(self, row: int, _column: int) -> None:
        item = self.watchlist_table.item(row, 0)
        if item:
            ticker = str(item.data(Qt.UserRole) or item.text())
            if ticker in self.instrument_by_ticker:
                self._select_ticker(ticker)

    def _select_ticker(self, ticker: str) -> None:
        if ticker not in self.instrument_by_ticker:
            return
        self.current_ticker = ticker
        self._active_side = Side.BUY
        self._price_manual = False
        self.stop_spin.setValue(0)
        self.take_spin.setValue(0)
        instrument = self.instrument_by_ticker[ticker]
        self.ticket_symbol.setText(ticker)
        self.chart_symbol.setText(ticker)
        self.chart_name.setText(f"{instrument.name} · {instrument.class_code}")
        self._set_price_precision(instrument)
        self.current_quote = (
            self.demo.quote(ticker)
            if not self.live_mode
            else self.live_quotes.get(ticker, {})
        )
        self._set_side(Side.BUY)
        self._set_price_from_market()
        if self.live_mode and self.market_feed:
            self.market_feed.start(instrument)
            self._feed_versions = (-1, -1, -1)
            self.current_candles = []
            self.current_book = None
            self.current_trades = []
            self._load_live_candles()
        else:
            self.current_book = self.demo.order_book(ticker)
            self.current_trades = self.demo.trades(ticker)
            self.current_candles = _aggregate_demo_candles(
                self.demo.candles(ticker), self.timeframe
            )
        self._update_watchlist_table()
        self._render_market()
        self._update_order_buttons()

    def _filter_watchlist(self, text: str) -> None:
        query = text.strip().lower()
        for row in range(self.watchlist_table.rowCount()):
            ticker = str(
                self.watchlist_table.item(row, 0).data(Qt.UserRole) or ""
            ).lower()
            name = self.watchlist_table.item(row, 1).text().lower()
            self.watchlist_table.setRowHidden(
                row, bool(query and query not in ticker and query not in name)
            )

    def _add_ticker(self) -> None:
        ticker = self.add_ticker_edit.text().strip().upper()
        if not ticker or not ticker.isalnum() or len(ticker) > 12:
            QMessageBox.warning(
                self,
                "Некорректный тикер",
                "Введите тикер латинскими буквами и цифрами, например AFLT.",
            )
            return
        if ticker in self.instrument_by_ticker:
            self._select_ticker(ticker)
            self.add_ticker_edit.clear()
            return
        if self.live_mode and self.live_client:
            client = self.live_client
            self.add_ticker_edit.setEnabled(False)

            def found(rows: object) -> None:
                self.add_ticker_edit.setEnabled(True)
                items = rows if isinstance(rows, list) else []
                row = next(
                    (
                        item
                        for item in items
                        if str(item.get("ticker", "")).upper() == ticker
                    ),
                    None,
                )
                if not row:
                    QMessageBox.warning(
                        self, "Инструмент не найден", f"БКС не вернул бумагу {ticker}."
                    )
                    return
                try:
                    instrument = _instrument_from_bcs(row, ticker)
                except ValueError as exc:
                    QMessageBox.warning(self, "Неполный справочник", str(exc))
                    return
                self._register_instrument(instrument)

            def failed(error: object) -> None:
                self.add_ticker_edit.setEnabled(True)
                QMessageBox.warning(self, "Не удалось загрузить инструмент", str(error))

            self._run_job(
                f"instrument:{ticker}",
                lambda: client.instruments([ticker]),
                found,
                failed,
            )
        else:
            instrument = Instrument(ticker, ticker, 1, tick_size=Decimal("0.01"))
            self._register_instrument(instrument)

    def _register_instrument(self, instrument: Instrument) -> None:
        self.instrument_by_ticker[instrument.ticker] = instrument
        self.instruments.append(instrument)
        self.demo.add_instrument(instrument)
        self.store.save_watchlist([item.ticker for item in self.instruments])
        self.store.save_instruments(
            [
                {
                    "ticker": item.ticker,
                    "name": item.name,
                    "lot_size": item.lot_size,
                    "class_code": item.class_code,
                    "tick_size": str(item.tick_size),
                }
                for item in self.instruments
            ]
        )
        self.add_ticker_edit.clear()
        if self.live_mode:
            self._verified_tickers.add(instrument.ticker)
        self._update_watchlist_table()
        self._select_ticker(instrument.ticker)

    # ---------------------------------------------------------- data display
    def _demo_tick(self) -> None:
        if self.live_mode:
            return
        self.demo.tick()
        self.portfolio = self.demo.portfolio()
        self.current_quote = self.demo.quote(self.current_ticker)
        self.current_book = self.demo.order_book(self.current_ticker)
        self.current_trades = self.demo.trades(self.current_ticker)
        self.current_candles = _aggregate_demo_candles(
            self.demo.candles(self.current_ticker), self.timeframe
        )
        self._render_market()
        self._render_portfolio()
        self._render_orders()

    def _render_demo(self) -> None:
        self.portfolio = self.demo.portfolio()
        self.current_quote = self.demo.quote(self.current_ticker)
        self.current_book = self.demo.order_book(self.current_ticker)
        self.current_trades = self.demo.trades(self.current_ticker)
        self.current_candles = _aggregate_demo_candles(
            self.demo.candles(self.current_ticker), self.timeframe
        )
        self._set_price_from_market()
        self._update_watchlist_table()
        self._render_market()
        self._render_portfolio()
        self._render_orders()
        self._update_header_metrics()

    def _sync_live_feed(self) -> None:
        if not self.live_mode or not self.market_feed:
            return
        snapshot = self.market_feed.snapshot()
        versions = (
            snapshot.quote_version,
            snapshot.book_version,
            snapshot.trades_version,
        )
        if versions != self._feed_versions:
            self._feed_versions = versions
            if snapshot.quote:
                self.current_quote = snapshot.quote
                self.live_quotes[self.current_ticker] = snapshot.quote
                self._set_price_from_market()
            if snapshot.book:
                self.current_book = snapshot.book
            if snapshot.trades is not None:
                self.current_trades = snapshot.trades
            self._render_market()
        state = "●  Поток БКС" if snapshot.connected else "●  " + snapshot.status
        color = "#25c795" if snapshot.connected else "#e5b45e"
        self.connection_label.setText(state)
        self.connection_label.setStyleSheet(f"color:{color}; font-weight:600")
        self.chart_status.setText(snapshot.status)
        if snapshot.last_update:
            self.chart_time.setText(snapshot.last_update.strftime("%H:%M:%S"))

    def _render_market(self) -> None:
        quote = self.current_quote or {}
        last = _d(quote.get("last"))
        bid = _d(quote.get("bid"))
        ask = _d(quote.get("ask"))
        change = _d(quote.get("change_pct"))
        self.chart_symbol.setText(self.current_ticker)
        instrument = self.instrument_by_ticker[self.current_ticker]
        self.chart_name.setText(f"{instrument.name} · {instrument.class_code}")
        self.ticket_symbol.setText(self.current_ticker)
        self.chart_price.setText(_fmt_price(last))
        self.chart_change.setText(f"{change:+.2f}%")
        self.chart_change.setStyleSheet(
            f"color:{'#25c795' if change >= 0 else '#f15d75'}; font-weight:700"
        )
        self.quote_details.setText(
            f"БИД  {_fmt_price(bid)}   ·   АСК  {_fmt_price(ask)}"
        )
        if not self.live_mode:
            self.chart_status.setText("СИНТЕТИЧЕСКИЕ ДАННЫЕ · DEMO")
            self.chart_time.setText(datetime.now().strftime("%H:%M:%S"))
        stop = (
            _positive_decimal(self.stop_spin.value())
            if hasattr(self, "stop_spin")
            else None
        )
        take = (
            _positive_decimal(self.take_spin.value())
            if hasattr(self, "take_spin")
            else None
        )
        signature = (
            len(self.current_candles),
            str(last),
            str(stop),
            str(take),
            self.timeframe,
            self.current_ticker,
        )
        if signature != self._chart_signature:
            self.chart.set_data(
                self.current_candles,
                last_price=last,
                ticker=self.current_ticker,
                timeframe=self.timeframe,
                stop_price=stop,
                take_price=take,
            )
            self._chart_signature = signature
        self.orderbook_panel.set_book(self.current_book, instrument.lot_size)
        self.tape_panel.set_trades(self.current_trades)
        self._update_watchlist_table()
        self._update_estimate()
        self._update_header_metrics()

    def _update_watchlist_table(self) -> None:
        selected_ticker = self.current_ticker
        self.watchlist_table.setRowCount(len(self.instruments))
        self.watchlist_count.setText(f"{len(self.instruments)} бумаг")
        for row, instrument in enumerate(self.instruments):
            quote = self._quote_for_ticker(instrument.ticker)
            last = _d(quote.get("last"))
            change = _d(quote.get("change_pct"))
            values = (
                instrument.ticker,
                instrument.name,
                _fmt_price(last),
                f"{change:+.2f}%",
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.UserRole, instrument.ticker)
                item.setTextAlignment(
                    Qt.AlignLeft | Qt.AlignVCenter
                    if column < 2
                    else Qt.AlignRight | Qt.AlignVCenter
                )
                if column == 0:
                    item.setFont(QFont("Noto Sans", 9, QFont.Bold))
                    item.setForeground(QColor("#e4ebf4"))
                if column == 3:
                    item.setForeground(QColor("#25c795" if change >= 0 else "#f15d75"))
                self.watchlist_table.setItem(row, column, item)
            self.watchlist_table.setRowHeight(row, 27)
            if instrument.ticker == selected_ticker:
                self.watchlist_table.selectRow(row)
        self._filter_watchlist(self.watch_search.text())

    def _quote_for_ticker(self, ticker: str) -> dict[str, Any]:
        if self.live_mode:
            return self.live_quotes.get(
                ticker, self.current_quote if ticker == self.current_ticker else {}
            )
        try:
            return self.demo.quote(ticker)
        except KeyError:
            return {}

    def _quote_model(self) -> Quote:
        quote = self.current_quote or {}
        return Quote(
            ticker=self.current_ticker,
            last=_d(quote.get("last")),
            bid=_d(quote.get("bid")),
            ask=_d(quote.get("ask")),
            change_pct=_d(quote.get("change_pct")),
            updated_at=str(quote.get("updated_at") or ""),
        )

    def _update_estimate(self, *_args) -> None:
        if not hasattr(self, "estimate_label"):
            return
        instrument = self.instrument_by_ticker.get(self.current_ticker)
        if not instrument:
            return
        try:
            lots = self.lots_spin.value()
            shares = lots * instrument.lot_size
            quote = self._quote_model()
            order_type = self.order_type.currentData()
            price = (
                dec(self.price_spin.value())
                if order_type is OrderType.LIMIT
                else quote.price_for(self._active_side)
            )
            amount = price * shares
            self.estimate_label.setText(
                f"{lots} лот · {shares:,} шт.  ·  оценка {_fmt_money(amount)}".replace(
                    ",", " "
                )
            )
            parts = []
            stop = _positive_decimal(self.stop_spin.value())
            take = _positive_decimal(self.take_spin.value())
            if stop and price > 0:
                distance = abs(price - stop)
                pct = distance / price * 100
                parts.append(
                    f"до стопа {_fmt_price(distance)} ₽/шт · {_fmt_money(distance * shares)} ({pct:.2f}%)"
                )
            if take and price > 0:
                distance = abs(take - price)
                pct = distance / price * 100
                parts.append(
                    f"до цели {_fmt_price(distance)} ₽/шт · {_fmt_money(distance * shares)} ({pct:.2f}%)"
                )
            self.risk_estimate_label.setText(
                "   |   ".join(parts) if parts else "Риск / цель: не заданы"
            )
        except Exception:
            self.estimate_label.setText("Оценка суммы недоступна")
            self.risk_estimate_label.setText("Риск / цель: не рассчитаны")

    def _update_risk_lines(self, *_args) -> None:
        if not hasattr(self, "chart"):
            return
        stop = _positive_decimal(self.stop_spin.value())
        take = _positive_decimal(self.take_spin.value())
        self.chart.set_data(
            self.current_candles,
            last_price=_d((self.current_quote or {}).get("last")),
            ticker=self.current_ticker,
            timeframe=self.timeframe,
            stop_price=stop,
            take_price=take,
        )
        self._chart_signature = (
            len(self.current_candles),
            str(_d((self.current_quote or {}).get("last"))),
            str(stop),
            str(take),
            self.timeframe,
            self.current_ticker,
        )

    def _update_header_metrics(self) -> None:
        portfolio = self.portfolio
        free = portfolio.cash_free
        total = portfolio.total_value
        pnl = sum((holding.pnl for holding in portfolio.holdings), Decimal("0"))
        self.free_metric.value_label.setText(_fmt_money(free))
        self.portfolio_metric.value_label.setText(_fmt_money(total))
        self.pnl_metric.value_label.setText(_fmt_money(pnl))
        self.pnl_metric.value_label.setStyleSheet(
            f"font-size:13px; color:{'#25c795' if pnl >= 0 else '#f15d75'}; font-weight:700"
        )
        if self.live_mode:
            self.market_mode_hint.setText("ДАННЫЕ · BCS TRADE API")
        else:
            self.market_mode_hint.setText("ДАННЫЕ · СИМУЛЯЦИЯ")

    # -------------------------------------------------------------- portfolio
    def _render_portfolio(self) -> None:
        portfolio = self.portfolio
        holdings = portfolio.holdings
        pnl = sum((row.pnl for row in holdings), Decimal("0"))
        self.pf_free_card.set_value(_fmt_money(portfolio.cash_free))
        self.pf_total_card.set_value(_fmt_money(portfolio.total_value))
        self.pf_securities_card.set_value(_fmt_money(portfolio.securities_value))
        self.pf_pnl_card.set_value(
            _fmt_money(pnl), "#25c795" if pnl >= 0 else "#f15d75"
        )
        self.portfolio_table.setRowCount(len(holdings))
        for row_index, holding in enumerate(holdings):
            values = [
                holding.ticker,
                holding.name,
                f"{holding.quantity:,}".replace(",", " "),
                f"{Decimal(holding.quantity) / max(holding.lot_size, 1):,.2f}".replace(
                    ",", " "
                ),
                _fmt_price(holding.average_price),
                _fmt_price(holding.last_price),
                _fmt_money(holding.market_value),
                _fmt_money(holding.pnl),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setTextAlignment(
                    Qt.AlignLeft if column < 2 else Qt.AlignRight | Qt.AlignVCenter
                )
                if column == 7:
                    item.setForeground(
                        QColor("#25c795" if holding.pnl >= 0 else "#f15d75")
                    )
                self.portfolio_table.setItem(row_index, column, item)
            self.portfolio_table.setRowHeight(row_index, 32)
        self._update_header_metrics()

    def _portfolio_row_clicked(self, row: int, _column: int) -> None:
        item = self.portfolio_table.item(row, 0)
        if item and item.text() in self.instrument_by_ticker:
            self._select_nav(0)
            self._select_ticker(item.text())

    def _refresh_live_portfolio(self) -> None:
        if not self.live_mode or not self.live_client:
            self.portfolio = self.demo.portfolio()
            self._render_portfolio()
            return
        client = self.live_client
        self._run_job(
            "portfolio",
            client.portfolio,
            self._on_portfolio_loaded,
            self._network_error,
        )

    def _on_portfolio_loaded(self, portfolio: object) -> None:
        if not self.live_mode or not isinstance(portfolio, Portfolio):
            return
        self.portfolio = portfolio
        self._render_portfolio()
        self._update_watchlist_table()

    def _load_instrument_catalog(self) -> None:
        if not self.live_mode or not self.live_client:
            return
        client = self.live_client
        tickers = [item.ticker for item in self.instruments]
        self._run_job(
            "instrument-catalog",
            lambda: client.instruments(tickers),
            self._on_instrument_catalog,
            self._on_instrument_catalog_error,
        )

    def _on_instrument_catalog(self, result: object) -> None:
        if not self.live_mode or not isinstance(result, list):
            return
        by_ticker = {
            str(row.get("ticker") or "").upper(): row
            for row in result
            if isinstance(row, dict) and row.get("ticker")
        }
        updated = []
        verified = set(self._verified_tickers)
        for current in self.instruments:
            row = by_ticker.get(current.ticker)
            if row:
                try:
                    updated.append(_instrument_from_bcs(row, current.ticker))
                    verified.add(current.ticker)
                except ValueError:
                    updated.append(current)
            else:
                updated.append(current)
        self.instruments = updated
        self.instrument_by_ticker = {item.ticker: item for item in updated}
        self._verified_tickers = verified
        for item in updated:
            if item.ticker in self.demo.instruments:
                self.demo.instruments[item.ticker] = item
        current = self.instrument_by_ticker[self.current_ticker]
        self._set_price_precision(current)
        if self.market_feed:
            self.market_feed.start(current)
            self._feed_versions = (-1, -1, -1)
        self._load_live_candles()
        self._update_watchlist_table()
        self._update_order_buttons()
        if self.current_ticker in verified:
            self.statusBar().showMessage(
                "Справочник БКС загружен: лотность и шаг цены подтверждены.", 6000
            )
        else:
            self.statusBar().showMessage(
                "БКС не подтвердил выбранный инструмент; торговые кнопки заблокированы.",
                10000,
            )
        self._render_market()

    def _on_instrument_catalog_error(self, error: object) -> None:
        self._update_order_buttons()
        self.statusBar().showMessage(
            f"Не удалось проверить лотность и шаг цены в справочнике БКС: {error}",
            12000,
        )

    def _update_order_buttons(self) -> None:
        enabled = not self._order_pending
        if not self.live_mode:
            label, color = "DEMO · синтетические данные", "#e5b45e"
        elif not self.live_client:
            enabled = False
            label, color = "Нет подключения к счёту", "#f15d75"
        elif not self.live_client.write_access:
            enabled = False
            label, color = "Токен только для чтения · торговля выключена", "#e5b45e"
        elif self.current_ticker not in self._verified_tickers:
            enabled = False
            label, color = "Ожидание проверки лотности и шага цены БКС", "#e5b45e"
        else:
            label, color = "Инструмент подтверждён справочником БКС", "#25c795"
        self.buy_button.setEnabled(enabled)
        self.sell_button.setEnabled(enabled)
        self.order_guard_label.setText(label)
        self.order_guard_label.setStyleSheet(
            f"color:{color}; font-size:10px; font-weight:700"
        )

    # --------------------------------------------------------------- orders
    def _submit_order(self, side: Side) -> None:
        self._set_side(side)
        if self._order_pending:
            return
        if self.live_mode and self.current_ticker not in self._verified_tickers:
            QMessageBox.warning(
                self,
                "Инструмент не проверен",
                "Торговля заблокирована, пока БКС не подтвердит лотность и шаг цены выбранной бумаги.",
            )
            return
        instrument = self.instrument_by_ticker[self.current_ticker]
        quote = self._quote_model()
        order_type = self.order_type.currentData()
        price = (
            dec(self.price_spin.value())
            if order_type is OrderType.LIMIT
            else Decimal("0")
        )
        stop = _positive_decimal(self.stop_spin.value())
        take = _positive_decimal(self.take_spin.value())
        draft = OrderDraft(
            self.current_ticker,
            side,
            order_type,
            self.lots_spin.value(),
            price,
            stop,
            take,
        )
        holdings = {row.ticker.upper(): row.quantity for row in self.portfolio.holdings}
        available_shares = (
            holdings.get(self.current_ticker, 0) if side is Side.SELL else None
        )
        validation = validate_order(
            draft,
            instrument,
            quote,
            cash_available=self.portfolio.cash_free if side is Side.BUY else None,
            shares_available=available_shares,
            can_trade=(
                self.live_client.write_access
                if self.live_mode and self.live_client
                else not self.live_mode
            ),
        )
        if not validation.ok:
            QMessageBox.warning(self, "Заявка не прошла проверку", validation.message)
            self.store.record(
                "ORDER_CHECK",
                ticker=draft.ticker,
                side=side.title,
                quantity=validation.quantity,
                price=validation.estimated_price,
                status="Проверка",
                details=validation.message,
            )
            self._refresh_journal()
            return
        if self.live_mode and (
            not self.live_client or not self.live_client.write_access
        ):
            QMessageBox.warning(
                self,
                "Только чтение",
                "Подключённый токен не имеет права trade-api-write.",
            )
            return
        if not self._confirm_order(draft, instrument, validation):
            self.store.record(
                "ORDER_CANCELLED_BY_USER",
                ticker=draft.ticker,
                side=side.title,
                quantity=validation.quantity,
                price=validation.estimated_price,
                status="Не отправлена",
                client_order_id=draft.client_order_id,
                details="Пользователь отменил окно подтверждения.",
            )
            self._refresh_journal()
            return

        if not self.live_mode:
            report = self.demo.place_order(draft, instrument)
            self.store.record(
                "DEMO_ORDER",
                ticker=draft.ticker,
                side=side.title,
                quantity=report.quantity,
                price=report.average_price or report.price,
                amount=validation.notional,
                status=report.state.value,
                client_order_id=report.client_order_id,
                details="Локальная симуляция; заявка не отправлялась в БКС.",
            )
            self.portfolio = self.demo.portfolio()
            self.statusBar().showMessage(
                f"DEMO: {side.title.lower()} · {draft.ticker} · {report.state.value} · {report.client_order_id[:8]}",
                8000,
            )
            self._render_demo()
            self._refresh_journal()
            return

        client = self.live_client
        if client is None:
            QMessageBox.warning(self, "Счёт отключён", "Подключитесь к БКС заново.")
            return
        self._order_pending = True
        self._update_order_buttons()
        self.statusBar().showMessage(
            f"Отправляем заявку {draft.client_order_id} в БКС…"
        )

        def done(report: object) -> None:
            self._order_pending = False
            self._update_order_buttons()
            if isinstance(report, OrderReport):
                self.store.record(
                    "LIVE_ORDER",
                    ticker=report.ticker or draft.ticker,
                    side=side.title,
                    quantity=report.quantity or validation.quantity,
                    price=report.average_price
                    or report.price
                    or validation.estimated_price,
                    amount=validation.notional,
                    status=report.state.value,
                    client_order_id=report.client_order_id or draft.client_order_id,
                    details=f"BCS status={report.raw_status or 'unknown'}; orderType={draft.order_type.title}",
                )
                self.statusBar().showMessage(
                    f"Ответ БКС: {draft.ticker} · {report.state.value} · {report.client_order_id[:8]}",
                    10000,
                )
                if report.state in (OrderState.REJECTED, OrderState.UNKNOWN):
                    QMessageBox.warning(
                        self,
                        "Статус заявки БКС",
                        report.message
                        or f"Получен статус: {report.state.value}. Проверьте вкладку «Заявки».",
                    )
            else:
                self.statusBar().showMessage(
                    "БКС ответил; детали заявки смотрите во вкладке «Заявки».", 8000
                )
            self._refresh_live_portfolio()
            self._refresh_live_orders()
            self._refresh_journal()

        def failed(error: object) -> None:
            self._order_pending = False
            self._update_order_buttons()
            uncertain = bool(getattr(error, "uncertain", False))
            status = (
                "Неизвестен — проверьте заявки" if uncertain else "Отклонена / ошибка"
            )
            self.store.record(
                "LIVE_ORDER_RESULT_UNKNOWN" if uncertain else "LIVE_ORDER_ERROR",
                ticker=draft.ticker,
                side=side.title,
                quantity=validation.quantity,
                price=validation.estimated_price,
                amount=validation.notional,
                status=status,
                client_order_id=draft.client_order_id,
                details=str(error),
            )
            self.statusBar().showMessage(str(error), 15000)
            if uncertain:
                QMessageBox.warning(
                    self,
                    "Результат заявки не подтверждён",
                    f"{error}\n\nНе отправляйте заявку повторно, пока не проверите вкладку «Заявки» и счёт.",
                )
            else:
                QMessageBox.warning(self, "Заявка не принята", str(error))
            self._refresh_live_orders()
            self._refresh_journal()

        self._run_job(
            f"order:{draft.client_order_id}",
            lambda: client.place_order(draft, instrument),
            done,
            failed,
        )

    def _confirm_order(
        self, draft: OrderDraft, instrument: Instrument, validation
    ) -> bool:
        order_price = (
            f"Рыночная · оценка {_fmt_price(validation.estimated_price)} ₽"
            if draft.order_type is OrderType.MARKET
            else f"Лимитная · {_fmt_price(draft.price)} ₽"
        )
        level_values = []
        if draft.stop_price:
            level_values.append(f"стоп {_fmt_price(draft.stop_price)} ₽")
        if draft.take_price:
            level_values.append(f"тейк {_fmt_price(draft.take_price)} ₽")
        warning = (
            "\n\nВАЖНО: уровни на графике (" + " · ".join(level_values) + ") "
            "не отправляются в БКС и не закрывают позицию автоматически."
            if level_values
            else ""
        )
        if self.live_mode:
            text = (
                f"Будет отправлена РЕАЛЬНАЯ заявка на счёт БКС.\n\n"
                f"{draft.side.title}: {instrument.ticker} · {draft.lots} лот(а) / {validation.quantity} шт.\n"
                f"Тип: {order_price}\nОценка суммы: {_fmt_money(validation.notional)}\n"
                f"Свободно сейчас: {_fmt_money(self.portfolio.cash_free)}\n"
                f"Client order ID: {draft.client_order_id}"
                f"{warning}\n\nРыночная цена и исполнение могут отличаться от оценки."
            )
        else:
            text = (
                f"Демо-заявка · {draft.side.title}: {instrument.ticker}\n\n"
                f"{draft.lots} лот(а) / {validation.quantity} шт.\nТип: {order_price}\n"
                f"Оценка суммы: {_fmt_money(validation.notional)}\n"
                "Эта заявка останется внутри локальной симуляции и не попадёт в БКС."
            )
        box = QMessageBox(self)
        box.setWindowTitle("Подтверждение заявки")
        box.setIcon(QMessageBox.Warning if self.live_mode else QMessageBox.Information)
        box.setText(text)
        send = box.addButton(
            "Отправить реальную заявку" if self.live_mode else "Продолжить симуляцию",
            QMessageBox.AcceptRole,
        )
        cancel = box.addButton("Отмена", QMessageBox.RejectRole)
        box.setDefaultButton(cancel)
        box.exec_()
        return box.clickedButton() is send

    def _refresh_live_orders(self) -> None:
        if not self.live_mode or not self.live_client:
            self._render_orders()
            return
        client = self.live_client
        self._run_job(
            "orders", client.orders, self._on_live_orders, self._network_error
        )

    def _on_live_orders(self, result: object) -> None:
        if self.live_mode and isinstance(result, list):
            self.live_orders = result
            self._render_orders()

    def _render_orders(self) -> None:
        if not hasattr(self, "orders_table"):
            return
        if self.live_mode:
            orders = self.live_orders
            data = []
            for order in orders:
                stamp = "—"
                data.append(
                    (
                        stamp,
                        order.ticker,
                        _side_text(order.side),
                        order.quantity,
                        order.price,
                        order.filled_quantity,
                        order.state.value,
                        order.client_order_id,
                        order.state,
                    )
                )
        else:
            data = []
            for order in self.demo.orders():
                data.append(
                    (
                        order.created_at.strftime("%H:%M:%S"),
                        order.ticker,
                        order.side.title,
                        order.quantity,
                        order.price,
                        order.filled_quantity,
                        order.state.value,
                        order.client_order_id,
                        order.state,
                    )
                )
        self.orders_table.setRowCount(len(data))
        for row, values in enumerate(data):
            for column, value in enumerate(values[:7]):
                item = QTableWidgetItem(str(value) if value not in (None, "") else "—")
                if column in (3, 4, 5):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if column == 1:
                    item.setData(Qt.UserRole, values[7])
                if column == 6:
                    state = values[8]
                    if state is OrderState.ACTIVE or state is OrderState.NEW:
                        item.setForeground(QColor("#e8b45f"))
                    elif state is OrderState.FILLED:
                        item.setForeground(QColor("#25c795"))
                    elif state in (OrderState.REJECTED, OrderState.CANCELLED):
                        item.setForeground(QColor("#f15d75"))
                self.orders_table.setItem(row, column, item)
            self.orders_table.setRowHeight(row, 27)
        self._update_cancel_button()

    def _update_cancel_button(self) -> None:
        enabled = False
        if self.orders_table.selectionModel().hasSelection():
            row = self.orders_table.currentRow()
            if row >= 0:
                status_item = self.orders_table.item(row, 6)
                enabled = bool(
                    status_item
                    and status_item.text()
                    in (
                        OrderState.ACTIVE.value,
                        OrderState.NEW.value,
                        OrderState.PARTIAL.value,
                    )
                )
        if self.live_mode and (
            not self.live_client or not self.live_client.write_access
        ):
            enabled = False
        self.cancel_button.setEnabled(enabled)

    def _cancel_selected_order(self) -> None:
        row = self.orders_table.currentRow()
        id_item = self.orders_table.item(row, 1) if row >= 0 else None
        client_id = str(id_item.data(Qt.UserRole) or "") if id_item else ""
        if not client_id:
            return
        answer = QMessageBox.question(
            self,
            "Отменить заявку?",
            f"Запросить отмену заявки {client_id}?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        if self.live_mode and self.live_client:
            client = self.live_client
            self._run_job(
                f"cancel:{client_id}",
                lambda: client.cancel_order(client_id),
                lambda _result: (
                    self.statusBar().showMessage("Запрос отмены отправлен в БКС", 7000),
                    self._refresh_live_orders(),
                ),
                self._network_error,
            )
        else:
            if self.demo.cancel_order(client_id):
                self.store.record(
                    "DEMO_CANCEL",
                    client_order_id=client_id,
                    status="Отменена",
                    details="Отмена в симуляторе.",
                )
                self._render_orders()
                self._refresh_journal()

    # ------------------------------------------------------- live API methods
    def _load_live_candles(self) -> None:
        if not self.live_mode or not self.live_client:
            return
        client = self.live_client
        instrument = self.instrument_by_ticker[self.current_ticker]
        ticker, timeframe = self.current_ticker, self.timeframe
        key = f"candles:{ticker}:{timeframe}"
        self._run_job(
            key,
            lambda: client.candles(instrument, timeframe),
            lambda result: self._on_candles(ticker, timeframe, result),
            self._network_error,
        )

    def _on_candles(self, ticker: str, timeframe: str, result: object) -> None:
        if self.live_mode and (
            ticker == self.current_ticker
            and timeframe == self.timeframe
            and isinstance(result, list)
        ):
            self.current_candles = result
            self._chart_signature = None
            self._render_market()

    def _refresh_live_quotes(self) -> None:
        if not self.live_mode or not self.live_client:
            return
        client = self.live_client
        instruments = list(self.instruments)
        self._run_job(
            "quotes",
            lambda: client.quote(instruments),
            self._on_live_quotes,
            self._network_error,
        )

    def _on_live_quotes(self, result: object) -> None:
        if not self.live_mode or not isinstance(result, dict):
            return
        from ..bcs_api import parse_quote

        self.live_quotes = {ticker: parse_quote(row) for ticker, row in result.items()}
        if self.current_ticker in self.live_quotes and (
            not self.market_feed or not self.market_feed.snapshot().quote
        ):
            self.current_quote = self.live_quotes[self.current_ticker]
            self._set_price_from_market()
        self._update_watchlist_table()
        self._render_market()

    def _network_error(self, error: object) -> None:
        message = str(error)
        self.statusBar().showMessage(message, 10000)

    # --------------------------------------------------------------- journal
    def _journal_event(self, kind: str, ticker: str = "", details: str = "") -> None:
        self.store.record(kind, ticker=ticker, details=details)
        self._refresh_journal()

    def _refresh_journal(self) -> None:
        if not hasattr(self, "journal_table"):
            return
        rows = self.store.journal(500)
        self.journal_table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            values = [
                row["created_at"].replace("T", " ")[:19],
                _event_title(row["event_type"]),
                row["ticker"],
                row["side"],
                row["quantity"],
                row["price"],
                row["status"],
                row["details"],
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value or "—"))
                if column in (4, 5):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if (
                    column == 6
                    and "ошиб" in str(value).lower()
                    or column == 6
                    and "отклон" in str(value).lower()
                ):
                    item.setForeground(QColor("#f15d75"))
                self.journal_table.setItem(row_index, column, item)
            self.journal_table.setRowHeight(row_index, 27)

    def _export_journal(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Сохранить журнал",
            str(Path.home() / "birzhevoy-journal.csv"),
            "CSV (*.csv)",
        )
        if not path:
            return
        try:
            rows = self.store.journal(5000)
            with open(path, "w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=list(rows[0].keys())
                    if rows
                    else [
                        "created_at",
                        "event_type",
                        "ticker",
                        "side",
                        "quantity",
                        "price",
                        "amount",
                        "status",
                        "client_order_id",
                        "details",
                    ],
                )
                writer.writeheader()
                writer.writerows(rows)
            self.statusBar().showMessage(f"Журнал сохранён: {path}", 6000)
        except OSError as exc:
            QMessageBox.warning(self, "Не удалось сохранить CSV", str(exc))

    # ------------------------------------------------------------- async jobs
    def _run_job(self, key: str, function, on_success, on_error=None) -> bool:
        if key in self._jobs:
            return False
        self._jobs.add(key)
        self._callbacks[key] = (on_success, on_error)
        self.runner.run(key, function)
        return True

    def _task_completed(self, key: str, result: object) -> None:
        self._jobs.discard(key)
        callbacks = self._callbacks.pop(key, None)
        if callbacks:
            callback = callbacks[0]
            if callback:
                callback(result)

    def _task_failed(self, key: str, error: object) -> None:
        self._jobs.discard(key)
        callbacks = self._callbacks.pop(key, None)
        if callbacks and callbacks[1]:
            callbacks[1](error)
        else:
            self._network_error(error)

    # --------------------------------------------------------------- helpers
    def _field_changed(self, *_args) -> None:
        self._update_estimate()
        self._update_risk_lines()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self.live_mode:
            if self._order_pending:
                QMessageBox.warning(
                    self,
                    "Дождитесь ответа БКС",
                    "Заявка уже отправлена. Дождитесь её статуса и проверьте вкладку «Заявки» перед закрытием окна.",
                )
                event.ignore()
                return
            message = (
                "Закрытие окна не отменит заявки и позиции в БКС, но остановит обновление данных. "
                "Уровни стопа/тейка здесь не работают как биржевые защиты."
            )
            answer = QMessageBox.question(
                self,
                "Закрыть терминал?",
                message,
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                event.ignore()
                return
        self.demo_timer.stop()
        self.feed_timer.stop()
        self.live_quote_timer.stop()
        self.portfolio_timer.stop()
        self.orders_timer.stop()
        self.candles_timer.stop()
        if self.market_feed:
            self.market_feed.stop()
        self.runner.wait_all(14000)
        if self.live_client:
            self.live_client.clear()
        self.store.close()
        super().closeEvent(event)


def _aggregate_demo_candles(candles: list[Candle], timeframe: str) -> list[Candle]:
    factor = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "D": 240}.get(
        timeframe, 5
    )
    if factor <= 1:
        return candles[-120:]
    result: list[Candle] = []
    for offset in range(0, len(candles), factor):
        group = candles[offset : offset + factor]
        if not group:
            continue
        result.append(
            Candle(
                group[0].time,
                group[0].open,
                max(row.high for row in group),
                min(row.low for row in group),
                group[-1].close,
                sum((row.volume for row in group), Decimal("0")),
            )
        )
    return result[-120:]


def _instrument_from_bcs(row: dict[str, Any], fallback_ticker: str) -> Instrument:
    ticker = str(row.get("ticker") or fallback_ticker).upper()
    name = str(
        row.get("displayName") or row.get("shortName") or row.get("name") or ticker
    )
    raw_lot = (
        row.get("lotSize")
        or row.get("lot")
        or row.get("boardLot")
        or row.get("ratioQuantity")
    )
    if isinstance(raw_lot, dict):
        raw_lot = raw_lot.get("value")
    raw_tick = row.get("minPriceIncrement") or row.get("priceStep")
    if isinstance(raw_tick, dict):
        raw_tick = raw_tick.get("value")
    if raw_lot is None or raw_tick is None:
        raise ValueError("В ответе справочника БКС нет лотности или шага цены")
    try:
        lot_size = max(1, int(dec(raw_lot)))
    except (TypeError, ValueError) as exc:
        raise ValueError("БКС вернул некорректную лотность") from exc
    tick = dec(raw_tick)
    if tick <= 0:
        raise ValueError("БКС вернул некорректный шаг цены")
    return Instrument(
        ticker,
        name,
        lot_size,
        str(row.get("classCode") or row.get("board") or "TQBR"),
        tick,
    )


def _d(value: object) -> Decimal:
    return dec(value)


def _positive_decimal(value: object) -> Decimal | None:
    result = dec(value)
    return result if result > 0 else None


def _fmt_price(value: Decimal | object) -> str:
    price = dec(value)
    if price == 0:
        return "—"
    places = 4 if abs(price) < 1 else 2
    return f"{price:,.{places}f}".replace(",", " ")


def _fmt_money(value: Decimal | object) -> str:
    amount = dec(value)
    return f"{amount:,.2f} ₽".replace(",", " ")


def _side_text(value: str) -> str:
    return {"1": "Покупка", "2": "Продажа", "BUY": "Покупка", "SELL": "Продажа"}.get(
        str(value).upper(), str(value) or "—"
    )


def _event_title(value: str) -> str:
    return {
        "CONNECT": "Подключение",
        "DISCONNECT": "Отключение",
        "DEMO_ORDER": "Демо-заявка",
        "LIVE_ORDER": "Заявка БКС",
        "LIVE_ORDER_ERROR": "Ошибка заявки",
        "LIVE_ORDER_RESULT_UNKNOWN": "Результат не подтверждён",
        "ORDER_CHECK": "Проверка заявки",
        "ORDER_CANCELLED_BY_USER": "Отмена подтверждения",
        "DEMO_CANCEL": "Отмена демо-заявки",
    }.get(value, value)
