"""Главное окно «Биржевой робот»: наблюдение за акциями и торговля через BCS Trade API."""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import QSize, Qt, QTimer
from PyQt5.QtGui import QColor, QFont, QIcon, QPixmap, QPainter
from PyQt5.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSpinBox,
    QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from .. import config
from ..bcs import BcsClient, BcsError, Candle, OrderBook, Portfolio, Quote, looks_like_token_mask
from ..market_feed import MarketFeed
from ..robot import (ExitSignal, Side, Trade, TradeBook, TradeStatus, check_side_affordable,
                     describe_status, levels_from_percent, validate_levels)
from ..storage import Settings, TradeLog
from ..tasks import TaskRunner
from .connect_dialog import ConnectDialog, RiskDialog
from ..theme import BUY, MUTED, SELL, WARN, mono_font
from ..widgets.candles import CandlesChart
from ..widgets.orderbook import OrderBookWidget
from ..widgets.tape import TapeWidget

WATCHLIST_COLUMNS = ["Тикер", "Бумага", "Цена", "%", "Лот"]
ORDER_COLUMNS = ["Время", "Тикер", "Сторона", "Кол-во, шт", "Цена", "Статус", "ID заявки"]
TRADE_COLUMNS = ["Открыта", "Тикер", "Сторона", "Лоты", "Вход", "Стоп", "Тейк", "Статус",
                 "Риск, п.", "Профит, п.", "P&L ₽", "P&L, п."]
PORTFOLIO_COLUMNS = ["Тикер", "Бумага", "Кол-во, шт", "Лотов", "Средняя", "Текущая",
                     "Стоимость ₽", "P&L ₽", "P&L %"]


def _icon(letter: str, color: str) -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(QColor("#12151c"))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor(color))
    painter.setPen(Qt.NoPen)
    painter.drawRoundedRect(6, 6, 52, 52, 14, 14)
    painter.setPen(QColor("#0b0f14"))
    font = QFont("DejaVu Sans", 34, QFont.Bold)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignCenter, letter)
    painter.end()
    return QIcon(pixmap)


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings, log: TradeLog):
        super().__init__()
        self.settings = settings
        self.log = log
        self.client = BcsClient(client_id=str(settings.get("clientId") or config.BCS_CLIENT_ID_WRITE))
        self.feed = MarketFeed(self.client)
        self.runner = TaskRunner(self)
        self.trades = TradeBook()
        self.orders: list = []
        self.portfolio: Optional[Portfolio] = None
        self._levels_reset_pending = False
        self._lot_cache: dict[str, int] = {}
        self._meta_cache: dict[str, dict] = {}
        self._quotes_busy = False
        self._last_candle_pull = 0.0
        self._feed_status = ""
        self._feed_rest_busy = False
        self._portfolio_busy = False

        self.current_ticker = str(settings.get("ticker") or config.DEFAULT_TICKER)
        self.current_class = str(settings.get("classCode") or config.DEFAULT_CLASS_CODE)
        self.current_lot = 1
        self.tick_size = 0.01
        # Направление, под которое сейчас посчитаны SL/TP и нарисованы уровни.
        # Пока заявка не отправлена, направление переключается кнопкой (Купить/Продать).
        self.order_side: Side = Side.BUY
        # Пользователь уже видел уровни для этого направления (первый клик)
        self._side_confirmed = False
        self.current_quote: Optional[Quote] = None
        self.last_entry_price = 0.0
        self._watch_quotes: dict[str, Quote] = {}

        self._build_menu()
        self.setWindowTitle(f"{config.APP_NAME} — BCS Trade API")
        icon_path = Path(__file__).resolve().parents[2] / "assets" / "icon-256.png"
        self.setWindowIcon(QIcon(str(icon_path)) if icon_path.exists() else _icon("Б", "#3b82f6"))
        self.setMinimumSize(1240, 740)
        self.resize(1500, 940)

        self._build_ui()
        self._restore_state()
        self._restore_splitters()
        self._setup_timers()

        if self.client.has_token:
            self._set_status("Найден сохранённый токен. Проверяю подключение…")
            QTimer.singleShot(300, lambda: self._connect_with_token(
                self.client._refresh_token, self.client.client_id, remember=False, silent=True))
        else:
            self._set_status("Нет подключения к БКС — нажмите «Подключиться».")
            self.account_button.setText("Подключиться к счёту")
            self.account_button.setObjectName("Primary")
            self.account_button.setStyleSheet("")

    # ================================================================== МЕНЮ
    def _build_menu(self) -> None:
        menu = self.menuBar()
        account_menu = menu.addMenu("Счёт")
        connect_action = account_menu.addAction("Подключиться к счёту…")
        connect_action.triggered.connect(self.on_account_button)
        refresh_action = account_menu.addAction("Обновить счёт и заявки")
        refresh_action.triggered.connect(lambda: (self.refresh_account(), self.on_refresh_orders()))
        account_menu.addSeparator()
        quit_action = account_menu.addAction("Выход")
        quit_action.triggered.connect(self.close)

        help_menu = menu.addMenu("Справка")
        risks_action = help_menu.addAction("Риски и как это работает")
        risks_action.triggered.connect(self._show_help)
        about_action = help_menu.addAction("О программе")
        about_action.triggered.connect(self._show_about)

    def _show_help(self) -> None:
        QMessageBox.information(
            self, "Как это работает",
            "<b>Подключение.</b> Токен выпускается в личном кабинете «БКС Мир инвестиций» "
            "→ Профиль → счёт → «Токены API» → тип «для торговли и чтения».<br><br>"
            "<b>Данные.</b> Котировки, стакан и лента сделок идут из BCS Trade API в реальном "
            "времени (WebSocket); свечи — исторические, по выбранному таймфрейму.<br><br>"
            "<b>Заявки.</b> «Купить»/«Продать» выставляют реальную заявку: лимитную по цене "
            "из поля «Цена» или рыночную, если снять галочку «Лимитная заявка». "
            "Количество — в лотах, на биржу уходит количество бумаг (лот × лотность).<br><br>"
            "<b>Стоп-лосс и тейк-профит.</b> Цены можно задать вручную или процентами "
            "от цены входа. Пока приложение открыто, робот следит за ценой и закрывает "
            "позицию по рынку при достижении уровня. При закрытом приложении уровни "
            "не работают — выставляйте стоп-заявку и в терминале БКС.<br><br>"
            "<b>Важно.</b> Рыночная заявка исполняется по текущей цене и может проскользнуть; "
            "проверяйте цену и объём перед подтверждением.")

    def _show_about(self) -> None:
        QMessageBox.about(
            self, "О программе",
            f"<b>{config.APP_NAME}</b> {config.APP_VERSION}<br>"
            "Нативное приложение для торговли акциями MOEX через BCS Trade API.<br><br>"
            "Qt5 + Python. Документация API: https://trade-api.bcs.ru<br>"
            "Токен хранится локально (по желанию), не передаётся никому, кроме серверов БКС.")

    # ==================================================================== UI
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(14, 12, 14, 8)
        outer.setSpacing(10)

        outer.addWidget(self._build_header())
        outer.addWidget(self._build_sections(), 1)

        self.statusBar().showMessage("Готов")

    # ---- разделы: Торговля / Портфель / Журнал -----------------------------
    def _build_sections(self) -> QWidget:
        """Верхние вкладки-разделы. Внутри раздела остаются свои нижние вкладки."""
        self.section_tabs = QTabWidget()
        self.section_tabs.setObjectName("SectionTabs")
        self.section_tabs.setDocumentMode(True)
        self.section_tabs.currentChanged.connect(self._on_section_changed)

        self.workspace = QWidget()
        workspace_layout = QVBoxLayout(self.workspace)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_layout.setSpacing(10)

        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(10)
        self.splitter.addWidget(self._build_watch_panel())
        self.splitter.addWidget(self._build_center_panel())
        self.splitter.addWidget(self._build_trade_panel())
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([420, 470, 430])
        # нижние вкладки в вертикальном сплиттере: их высоту можно тянуть вверх-вниз
        self.vertical_split = QSplitter(Qt.Vertical)
        self.vertical_split.setChildrenCollapsible(False)
        self.vertical_split.setHandleWidth(8)
        self.vertical_split.addWidget(self.splitter)
        self.vertical_split.addWidget(self._build_bottom_tabs())
        self.vertical_split.setStretchFactor(0, 1)
        self.vertical_split.setStretchFactor(1, 0)
        self.vertical_split.setSizes([520, 150])
        workspace_layout.addWidget(self.vertical_split, 1)

        self.section_tabs.addTab(self.workspace, "Торговля")
        self.section_tabs.addTab(self._build_portfolio_page(), "Портфель")
        self.section_tabs.addTab(self._build_journal_page(), "Журнал")
        return self.section_tabs

    def _on_section_changed(self, index: int) -> None:
        # при входе в портфель сразу подтягиваем свежие данные счёта
        if index == 1 and self.client.has_token:
            self.refresh_account()

    # ---- шапка -------------------------------------------------------------
    def _build_header(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        layout = QHBoxLayout(card)
        layout.setContentsMargins(16, 10, 16, 10)
        layout.setSpacing(14)

        title = QLabel("БИРЖЕВОЙ РОБОТ")
        title.setStyleSheet("font-size:15px; font-weight:800; letter-spacing:2px;")
        layout.addWidget(title)

        self.mode_chip = QLabel("НЕТ ПОДКЛЮЧЕНИЯ")
        self.mode_chip.setObjectName("Chip")
        self.mode_chip.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        layout.addWidget(self.mode_chip)

        self.account_label = QLabel("счёт не выбран")
        self.account_label.setObjectName("Muted")
        self.account_label.setToolTip("Свободные деньги и оценка портфеля")
        self.account_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.account_label.setMinimumWidth(0)
        self.account_label.setMaximumWidth(430)
        self.account_label.setText("счёт не выбран")
        layout.addWidget(self.account_label)

        layout.addStretch(1)

        self.ws_chip = QLabel("● поток: выкл")
        self.ws_chip.setObjectName("Chip")
        layout.addWidget(self.ws_chip)

        self.account_button = QPushButton("Подключиться к счёту")
        self.account_button.setMinimumWidth(200)
        self.account_button.clicked.connect(self.on_account_button)
        layout.addWidget(self.account_button)

        return card

    # ---- панель акций ------------------------------------------------------
    def _build_watch_panel(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 10, 12, 10)
        layout.setSpacing(8)

        layout.addWidget(_card_title("АКЦИИ MOEX"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Поиск тикера…")
        self.search_edit.textChanged.connect(self._filter_watchlist)
        layout.addWidget(self.search_edit)

        self.watch_table = QTableWidget(0, len(WATCHLIST_COLUMNS))
        self.watch_table.setHorizontalHeaderLabels(WATCHLIST_COLUMNS)
        self.watch_table.verticalHeader().setVisible(False)
        self.watch_table.setShowGrid(False)
        self.watch_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.watch_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.watch_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        header = self.watch_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setMinimumSectionSize(44)
        header.setSectionResizeMode(2, QHeaderView.Fixed)
        header.setSectionResizeMode(3, QHeaderView.Fixed)
        header.setSectionResizeMode(4, QHeaderView.Fixed)
        self.watch_table.setColumnWidth(0, 58)
        self.watch_table.setColumnWidth(2, 82)
        self.watch_table.setColumnWidth(3, 72)
        self.watch_table.setColumnWidth(4, 30)
        # цифры цены и % не должны сжиматься из-за длинного названия бумаги
        self.watch_table.setMinimumWidth(392)
        self.watch_table.setTextElideMode(Qt.ElideRight)
        self.watch_table.setFont(mono_font(9))
        self.watch_table.verticalHeader().setDefaultSectionSize(21)
        self.watch_table.cellClicked.connect(self._on_watch_clicked)
        self.watch_table.setSortingEnabled(False)
        layout.addWidget(self.watch_table, 1)

        add_row = QHBoxLayout()
        self.new_ticker_edit = QLineEdit()
        self.new_ticker_edit.setPlaceholderText("Тикер, напр. AFLT")
        self.new_ticker_edit.returnPressed.connect(self.on_add_ticker)
        add_button = QPushButton("+ Добавить")
        add_button.clicked.connect(self.on_add_ticker)
        add_row.addWidget(self.new_ticker_edit, 1)
        add_row.addWidget(add_button)
        layout.addLayout(add_row)

        hint = QLabel("Клик по строке открывает график.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout.addWidget(hint)

        card.setMinimumWidth(360)
        card.setMaximumWidth(430)
        return card

    # ---- центр: график -----------------------------------------------------
    def _build_center_panel(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        # Шапка графика: 2 строки, цена и изменение — одной меткой (не наезжают)
        top = QGridLayout()
        top.setHorizontalSpacing(12)
        top.setVerticalSpacing(2)

        self.ticker_label = QLabel(self.current_ticker)
        self.ticker_label.setStyleSheet("font-size:22px; font-weight:800;")
        top.addWidget(self.ticker_label, 0, 0)

        self.instrument_label = QLabel("")
        self.instrument_label.setObjectName("Muted")
        self.instrument_label.setMaximumWidth(140)
        self.instrument_label.setMinimumWidth(0)
        self.instrument_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        top.addWidget(self.instrument_label, 0, 1)

        self.price_label = QLabel("—")
        self.price_label.setStyleSheet("font-size:20px; font-weight:800;")
        self.price_label.setMinimumWidth(0)
        self.price_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        top.addWidget(self.price_label, 0, 2)

        self.change_label = QLabel("")
        self.change_label.setFont(mono_font(9))
        self.change_label.setMinimumWidth(0)
        self.change_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        top.addWidget(self.change_label, 0, 3)

        self.bidask_label = QLabel("бид —   аск —")
        self.bidask_label.setFont(mono_font(9))
        self.bidask_label.setTextFormat(Qt.RichText)
        self.bidask_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        top.addWidget(self.bidask_label, 1, 0, 1, 2)

        tf_row = QHBoxLayout()
        tf_row.setContentsMargins(0, 0, 0, 0)
        tf_row.setSpacing(6)
        tf_label = QLabel("ТФ")
        tf_label.setObjectName("Muted")
        self.tf_combo = QComboBox()
        for tf in ("M1", "M5", "M15", "M30", "H1", "H4", "D"):
            self.tf_combo.addItem(tf)
        self.tf_combo.setCurrentText(str(self.settings.get("timeframe") or config.DEFAULT_TIMEFRAME))
        self.tf_combo.currentTextChanged.connect(self.on_timeframe_changed)
        self.tf_combo.setFixedWidth(72)
        self.refresh_button = QPushButton("↻")
        self.refresh_button.setFixedWidth(34)
        self.refresh_button.setToolTip("Перезагрузить свечи с сервера БКС")
        self.refresh_button.clicked.connect(self.reload_market_data)
        tf_row.addWidget(tf_label)
        tf_row.addWidget(self.tf_combo)
        tf_row.addWidget(self.refresh_button)
        top.addLayout(tf_row, 1, 3, 1, 2)
        top.setColumnStretch(2, 0)
        top.setColumnStretch(3, 1)
        layout.addLayout(top)

        self.chart = CandlesChart()
        self.chart.candle_hovered.connect(self._on_candle_hovered)
        layout.addWidget(self.chart, 1)

        self.ohlc_label = QLabel("Наведите курсор на свечу — увидите OHLCV.")
        self.ohlc_label.setObjectName("Muted")
        self.ohlc_label.setFont(mono_font(9))
        self.ohlc_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.ohlc_label.setText("Наведите курсор на свечу — OHLCV")
        layout.addWidget(self.ohlc_label)
        return card

    # ---- правая панель: стакан + заявка + лента ---------------------------
    def _build_trade_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Правую колонку тоже можно тянуть: стакан вверх, форма заявки вниз.
        self.trade_split = QSplitter(Qt.Vertical)
        self.trade_split.setChildrenCollapsible(False)
        self.trade_split.setHandleWidth(8)

        market_box = QWidget()
        market_layout = QVBoxLayout(market_box)
        market_layout.setContentsMargins(0, 0, 0, 0)
        market_layout.setSpacing(0)

        book_card = QFrame()
        book_card.setObjectName("Card")
        book_layout = QVBoxLayout(book_card)
        book_layout.setContentsMargins(10, 8, 10, 8)
        book_layout.setSpacing(4)
        book_layout.addWidget(_card_title("СТАКАН"))
        self.book_widget = OrderBookWidget()
        self.book_widget.price_clicked = self._on_book_price_clicked
        self.book_widget.set_max_depth(20)
        self.book_widget.setMinimumHeight(120)
        book_layout.addWidget(self.book_widget, 1)
        market_layout.addWidget(book_card, 1)

        # Лента сделок — во вкладках внизу (рядом с заявками и позициями)
        self.tape_widget = TapeWidget()
        self.tape_widget.verticalHeader().setDefaultSectionSize(17)
        self.tape_widget.setMinimumHeight(90)

        self.trade_split.addWidget(market_box)

        # --- заявка: всегда внизу и всегда целиком видна
        order_card = QFrame()
        order_card.setObjectName("Card")
        order_layout = QVBoxLayout(order_card)
        order_layout.setContentsMargins(10, 6, 10, 6)
        order_layout.setSpacing(4)
        order_title_row = QHBoxLayout()
        order_title_row.setSpacing(6)
        order_title_row.addWidget(_card_title("ЗАЯВКА"))
        self.side_chip = QLabel("ПОКУПКА")
        self.side_chip.setObjectName("SideChip")
        self.side_chip.setAlignment(Qt.AlignCenter)
        self.side_chip.setToolTip("Направление, под которое посчитаны стоп, тейк и уровни на графике")
        order_title_row.addWidget(self.side_chip, 1)
        order_layout.addLayout(order_title_row)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)

        grid.addWidget(QLabel("Лотов"), 0, 0)
        self.lots_spin = QSpinBox()
        self.lots_spin.setRange(1, 100000)
        self.lots_spin.setValue(int(self.settings.get("lots") or 1))
        self.lots_spin.valueChanged.connect(self._recalc_order)
        grid.addWidget(self.lots_spin, 0, 1)

        grid.addWidget(QLabel("Цена"), 0, 2)
        self.price_spin = QDoubleSpinBox()
        self.price_spin.setDecimals(3)
        self.price_spin.setRange(0.0, 1_000_000.0)
        self.price_spin.setSingleStep(0.01)
        self.price_spin.valueChanged.connect(self._recalc_order)
        grid.addWidget(self.price_spin, 0, 3)

        grid.addWidget(QLabel("Стоп"), 1, 0)
        self.stop_spin = QDoubleSpinBox()
        self.stop_spin.setDecimals(3)
        self.stop_spin.setRange(0.0, 1_000_000.0)
        self.stop_spin.setSingleStep(0.01)
        self.stop_spin.setToolTip("Цена стоп-лосса. Робот закроет позицию при её достижении.")
        self.stop_spin.valueChanged.connect(self._recalc_order)
        grid.addWidget(self.stop_spin, 1, 1)

        grid.addWidget(QLabel("Тейк"), 1, 2)
        self.take_spin = QDoubleSpinBox()
        self.take_spin.setDecimals(3)
        self.take_spin.setRange(0.0, 1_000_000.0)
        self.take_spin.setSingleStep(0.01)
        self.take_spin.setToolTip("Цена тейк-профита. Робот закроет позицию с прибылью при её достижении.")
        self.take_spin.valueChanged.connect(self._recalc_order)
        grid.addWidget(self.take_spin, 1, 3)

        grid.addWidget(QLabel("Риск, %"), 2, 0)
        self.stop_pct_spin = QDoubleSpinBox()
        self.stop_pct_spin.setDecimals(2)
        self.stop_pct_spin.setRange(0.0, 90.0)
        self.stop_pct_spin.setValue(1.0)
        self.stop_pct_spin.setToolTip("Стоп-лосс в процентах от цены входа")
        self.stop_pct_spin.valueChanged.connect(self._apply_pct_levels)
        grid.addWidget(self.stop_pct_spin, 2, 1)

        grid.addWidget(QLabel("Профит, %"), 2, 2)
        self.take_pct_spin = QDoubleSpinBox()
        self.take_pct_spin.setDecimals(2)
        self.take_pct_spin.setRange(0.0, 200.0)
        self.take_pct_spin.setValue(2.0)
        self.take_pct_spin.setToolTip("Тейк-профит в процентах от цены входа")
        self.take_pct_spin.valueChanged.connect(self._apply_pct_levels)
        grid.addWidget(self.take_pct_spin, 2, 3)

        grid.addWidget(QLabel("Стоп, п."), 3, 0)
        self.stop_points_spin = QDoubleSpinBox()
        self.stop_points_spin.setDecimals(3)
        self.stop_points_spin.setRange(0.0, 1_000_000.0)
        self.stop_points_spin.setToolTip("Стоп-лосс в пунктах цены (1 пункт = минимальный шаг цены)")
        self.stop_points_spin.valueChanged.connect(self._apply_points_levels)
        grid.addWidget(self.stop_points_spin, 3, 1)

        grid.addWidget(QLabel("Профит, п."), 3, 2)
        self.take_points_spin = QDoubleSpinBox()
        self.take_points_spin.setDecimals(3)
        self.take_points_spin.setRange(0.0, 1_000_000.0)
        self.take_points_spin.setToolTip("Тейк-профит в пунктах цены")
        self.take_points_spin.valueChanged.connect(self._apply_points_levels)
        grid.addWidget(self.take_points_spin, 3, 3)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        order_layout.addLayout(grid)

        self.limit_radio = QCheckBox("Лимитная (снять — рыночная)")
        self.limit_radio.setChecked(True)
        self.limit_radio.toggled.connect(self._update_order_type_state)
        order_layout.addWidget(self.limit_radio)
        self.auto_exit_check = QCheckBox("Робот закрывает по SL / TP")
        self.auto_exit_check.setChecked(True)
        self.auto_exit_check.setToolTip(
            "Пока приложение открыто, робот следит за ценой и закрывает позицию по рынку "
            "при достижении стоп-лосса или тейк-профита.")
        order_layout.addWidget(self.auto_exit_check)

        self.order_summary = QLabel("")
        self.order_summary.setObjectName("Muted")
        self.order_summary.setWordWrap(False)
        self.order_summary.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.order_summary.setToolTip("Итог заявки: лоты, штуки, цена, сумма, риск и потенциал")
        self.order_summary.setFont(mono_font(9))
        order_layout.addWidget(self.order_summary)

        buy_sell = QHBoxLayout()
        buy_sell.setSpacing(10)
        self.buy_button = QPushButton("КУПИТЬ")
        self.buy_button.setObjectName("BuyButton")
        self.buy_button.setMinimumHeight(38)
        self.buy_button.setFont(QFont("DejaVu Sans", 12, QFont.Bold))
        self.buy_button.setToolTip("Покупка. Первый клик — посмотреть уровни на графике, "
                                   "второй — выставить заявку.")
        self.buy_button.clicked.connect(lambda: self.on_submit(Side.BUY))
        self.sell_button = QPushButton("ПРОДАТЬ")
        self.sell_button.setObjectName("SellButton")
        self.sell_button.setMinimumHeight(42)
        self.sell_button.setFont(QFont("DejaVu Sans", 12, QFont.Bold))
        self.sell_button.setToolTip("Продажа. Первый клик — посмотреть уровни на графике, "
                                    "второй — выставить заявку.")
        self.sell_button.clicked.connect(lambda: self.on_submit(Side.SELL))
        buy_sell.addWidget(self.buy_button)
        buy_sell.addWidget(self.sell_button)
        order_layout.addLayout(buy_sell)

        for widget in (self.lots_spin, self.price_spin, self.stop_spin, self.take_spin,
                       self.stop_pct_spin, self.take_pct_spin,
                       self.stop_points_spin, self.take_points_spin):
            widget.setMinimumHeight(26)
            widget.setMinimumWidth(96)

        # Заявка не растягивается: ей хватает своей высоты, излишек уходит стакану
        order_card.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self.trade_split.addWidget(order_card)
        self.trade_split.setStretchFactor(0, 1)
        self.trade_split.setStretchFactor(1, 0)
        self.trade_split.setSizes([520, 300])
        layout.addWidget(self.trade_split)

        panel.setMinimumWidth(410)
        panel.setMaximumWidth(560)
        return panel

    # ---- нижние вкладки ----------------------------------------------------
    def _build_bottom_tabs(self) -> QWidget:
        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(True)
        self.tabs.tabBar().setExpanding(False)
        # содержимое вкладок не должно диктовать минимальную ширину окна
        self.tabs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.tabs.setMinimumWidth(0)

        tape_page = QWidget()
        tape_page_layout = QVBoxLayout(tape_page)
        tape_page_layout.setContentsMargins(0, 4, 0, 0)
        tape_page_layout.addWidget(self.tape_widget)
        self.tabs.addTab(tape_page, "Лента сделок")
        self.tabs.setMinimumHeight(120)
        self.tabs.setMaximumHeight(16777215)

        orders_page = QWidget()
        orders_layout = QVBoxLayout(orders_page)
        orders_layout.setContentsMargins(0, 6, 0, 0)
        self.orders_table = QTableWidget(0, len(ORDER_COLUMNS))
        self.orders_table.setHorizontalHeaderLabels(ORDER_COLUMNS)
        self.orders_table.verticalHeader().setVisible(False)
        self.orders_table.setShowGrid(False)
        self.orders_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.orders_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        header = self.orders_table.horizontalHeader()
        header.setSectionResizeMode(5, QHeaderView.Stretch)
        for column in (0, 1, 2, 3, 4, 6):
            header.setSectionResizeMode(column, QHeaderView.Interactive)
        for column, width in ((0, 90), (1, 70), (2, 90), (3, 90), (4, 100), (6, 300)):
            self.orders_table.setColumnWidth(column, width)
        orders_layout.addWidget(self.orders_table, 1)
        buttons = QHBoxLayout()
        refresh_orders = QPushButton("Обновить список")
        refresh_orders.clicked.connect(self.on_refresh_orders)
        cancel_selected = QPushButton("Отменить выбранную")
        cancel_selected.clicked.connect(self.on_cancel_selected_order)
        buttons.addWidget(refresh_orders)
        buttons.addWidget(cancel_selected)
        buttons.addStretch(1)
        orders_layout.addLayout(buttons)
        self.tabs.addTab(orders_page, "Заявки")
        return self.tabs

    def _build_portfolio_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(8)

        self.portfolio_summary = QLabel("Портфель не загружен — подключитесь к счёту БКС.")
        self.portfolio_summary.setObjectName("Muted")
        self.portfolio_summary.setFont(mono_font(10))
        self.portfolio_summary.setWordWrap(True)
        self.portfolio_summary.setMinimumHeight(32)
        self.portfolio_summary.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.portfolio_summary.setMinimumWidth(0)
        self.portfolio_summary.setMaximumHeight(60)
        layout.addWidget(self.portfolio_summary)

        self.portfolio_table = QTableWidget(0, len(PORTFOLIO_COLUMNS))
        self.portfolio_table.setHorizontalHeaderLabels(PORTFOLIO_COLUMNS)
        self.portfolio_table.verticalHeader().setVisible(False)
        self.portfolio_table.setShowGrid(False)
        self.portfolio_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.portfolio_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.portfolio_table.setSelectionMode(QAbstractItemView.SingleSelection)
        portfolio_header = self.portfolio_table.horizontalHeader()
        portfolio_header.setSectionResizeMode(1, QHeaderView.Stretch)
        for column in (0, 2, 3, 4, 5, 6, 7, 8):
            portfolio_header.setSectionResizeMode(column, QHeaderView.Interactive)
        for column, width in ((0, 70), (2, 96), (3, 74), (4, 104), (5, 104),
                              (6, 124), (7, 110), (8, 84)):
            self.portfolio_table.setColumnWidth(column, width)
        self.portfolio_table.verticalHeader().setDefaultSectionSize(21)
        self.portfolio_table.cellDoubleClicked.connect(self._on_portfolio_double_clicked)
        layout.addWidget(self.portfolio_table, 1)

        self.positions_label = QLabel("Открытых позиций робота нет.")
        self.positions_label.setObjectName("Muted")
        self.positions_label.setWordWrap(True)
        self.positions_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout.addWidget(self.positions_label)

        buttons = QHBoxLayout()
        refresh_portfolio = QPushButton("Обновить портфель")
        refresh_portfolio.clicked.connect(self.refresh_portfolio)
        buttons.addWidget(refresh_portfolio)
        buttons.addStretch(1)
        hint = QLabel("двойной клик по бумаге — открыть её график")
        hint.setObjectName("Muted")
        hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        buttons.addWidget(hint)
        layout.addLayout(buttons)
        return page

    def _build_journal_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(8)

        self.journal_hint = QLabel(
            "Здесь появятся сделки робота: вход, стоп, тейк, результат в пунктах и рублях. "
            "Пока сделок нет — выставите первую заявку во вкладке «Торговля».")
        self.journal_hint.setObjectName("Muted")
        self.journal_hint.setWordWrap(True)
        self.journal_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout.addWidget(self.journal_hint)

        self.trades_table = QTableWidget(0, len(TRADE_COLUMNS))
        self.trades_table.setHorizontalHeaderLabels(TRADE_COLUMNS)
        self.trades_table.verticalHeader().setVisible(False)
        self.trades_table.setShowGrid(False)
        self.trades_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        trades_header = self.trades_table.horizontalHeader()
        trades_header.setSectionResizeMode(7, QHeaderView.Stretch)
        for column in (0, 1, 2, 3, 4, 5, 6, 8, 9, 10, 11):
            trades_header.setSectionResizeMode(column, QHeaderView.Interactive)
        for column, width in ((0, 92), (1, 68), (2, 96), (3, 58), (4, 88), (5, 88),
                              (6, 88), (8, 88), (9, 92), (10, 96), (11, 84)):
            self.trades_table.setColumnWidth(column, width)
        layout.addWidget(self.trades_table, 1)

        buttons = QHBoxLayout()
        close_now = QPushButton("Закрыть выбранную по рынку")
        close_now.clicked.connect(self.on_close_selected_trade)
        self.stats_label = QLabel("")
        self.stats_label.setObjectName("Muted")
        self.stats_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        buttons.addWidget(close_now)
        buttons.addStretch(1)
        buttons.addWidget(self.stats_label)
        layout.addLayout(buttons)
        return page

    # --------------------------------------------------------------- сост. UI
    def _restore_splitters(self) -> None:
        """Пользователь один раз растянул панели — приложение помнит это."""
        saved = self.settings.get("splitterSizes") or {}
        for name, splitter in (("columns", self.splitter), ("rows", self.vertical_split),
                               ("right", self.trade_split)):
            sizes = saved.get(name)
            if isinstance(sizes, list) and len(sizes) == splitter.count():
                splitter.setSizes([int(v) for v in sizes])

    def _save_splitters(self) -> None:
        self.settings.set("splitterSizes", {
            "columns": self.splitter.sizes(),
            "rows": self.vertical_split.sizes(),
            "right": self.trade_split.sizes(),
        })

    def _restore_state(self) -> None:
        geometry = self.settings.get("windowGeometry", "")
        if geometry:
            try:
                from PyQt5.QtCore import QByteArray
                self.restoreGeometry(QByteArray.fromBase64(geometry.encode("ascii")))
            except Exception:
                pass
        self._rebuild_watchlist()
        self._update_order_type_state()

    def closeEvent(self, event) -> None:  # noqa: N802
        try:
            self.settings.set("windowGeometry",
                              bytes(self.saveGeometry().toBase64()).decode("ascii"))
            self.settings.set("ticker", self.current_ticker)
            self.settings.set("classCode", self.current_class)
            self.settings.set("timeframe", self.tf_combo.currentText())
            self.settings.set("lots", self.lots_spin.value())
            self._save_splitters()
            if not self.settings.get("rememberToken", False):
                self.settings.clear_token()
            self.settings.save()
        except Exception:
            pass
        self.feed.stop()
        self.log.close()
        super().closeEvent(event)

    def _setup_timers(self) -> None:
        # поток данных опрашивается каждые 150 мс: стакан/котировки «живые»,
        # а перерисовка идёт только при реальном изменении данных
        self.feed_timer = QTimer(self)
        self.feed_timer.setInterval(150)
        self.feed_timer.timeout.connect(self._poll_feed)
        self.feed_timer.start()

        self.watch_timer = QTimer(self)
        self.watch_timer.setInterval(max(1, int(self.settings.get("autoRefreshSec", 2) or 2)) * 1000)
        self.watch_timer.timeout.connect(self.refresh_watch_quotes)
        self.watch_timer.start()

        self.account_timer = QTimer(self)
        self.account_timer.setInterval(5000)
        self.account_timer.timeout.connect(self.refresh_account)
        self.account_timer.start()

        self.orders_timer = QTimer(self)
        self.orders_timer.setInterval(5000)
        self.orders_timer.timeout.connect(self.on_refresh_orders)
        self.orders_timer.start()

        self.candles_timer = QTimer(self)
        self.candles_timer.setInterval(60000)
        self.candles_timer.timeout.connect(self._refresh_candles_if_due)
        self.candles_timer.start()

    # ---------------------------------------------------------------- статус
    def _set_status(self, text: str) -> None:
        self.statusBar().showMessage(text)
        self.setWindowTitle(f"{config.APP_NAME} — {self.current_ticker} — {text}"[:160])

    def _update_mode_chip(self) -> None:
        if self.client.has_token:
            if self.client.client_id == config.BCS_CLIENT_ID_WRITE:
                self.mode_chip.setText("ТОРГОВЛЯ")
                self.mode_chip.setStyleSheet(
                    f"color:{BUY}; border:1px solid {BUY}; border-radius:10px; padding:2px 10px;")
            else:
                self.mode_chip.setText("ТОЛЬКО ЧТЕНИЕ")
                self.mode_chip.setStyleSheet(
                    f"color:{WARN}; border:1px solid {WARN}; border-radius:10px; padding:2px 10px;")
        else:
            self.mode_chip.setText("НЕТ ПОДКЛЮЧЕНИЯ")
            self.mode_chip.setStyleSheet("")

    # ------------------------------------------------------------ подключение
    def on_account_button(self) -> None:
        if self.client.has_token:
            answer = QMessageBox.question(
                self, "Счёт БКС",
                "Вы уже подключены.\n\nОтключиться и ввести другой токен?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
            self.feed.stop()
            self.client.set_refresh_token("", self.client.client_id)
            self.settings.clear_token()
            self._update_mode_chip()
            self.account_label.setText("счёт не выбран")
        self._open_connect_dialog()

    def _open_connect_dialog(self) -> None:
        risk = RiskDialog(self)
        if risk.exec_() != RiskDialog.Accepted:
            self._set_status("Подключение отменено. Работа без счёта невозможна.")
            return
        dialog = ConnectDialog(self.settings, self, test_func=self._test_token)
        if dialog.exec_() != ConnectDialog.Accepted:
            self._set_status("Подключение отменено.")
            return
        token, scope, remember = dialog.values()
        self._connect_with_token(token, scope, remember)

    def _test_token(self, token: str, scope: str) -> str:
        """Проверка токена до закрытия диалога (в UI-потоке: короткий запрос)."""
        if looks_like_token_mask(token):
            raise BcsError(
                "Вставленный текст похож на маску токена с сайта БКС "
                "(например, eyJ••••Dl3w). На странице «Выпуск токена» нажмите "
                "кнопку «Скопировать» и вставьте токен целиком — он длиной 600+ символов.")
        probe = BcsClient(token, scope)
        try:
            info = probe.check_connection(probe_portfolio=False)
        except BcsError as exc:
            # при отказе с правами торговли пробуем «только чтение»: часто токен выпущен read-only
            if scope == config.BCS_CLIENT_ID_WRITE:
                try:
                    BcsClient(token, config.BCS_CLIENT_ID_READ).check_connection(probe_portfolio=False)
                except BcsError:
                    pass
                else:
                    raise BcsError(
                        "Токен рабочий, но выпущен с правами «Только для чтения» — торговля "
                        "недоступна. Выпустите токен типа «Для торговли и чтения данных» "
                        "или переключите «Права токена» на «Только чтение».") from exc
            raise
        accounts = info.get("accounts") or []
        text = "Токен принят БКС. Доступ: " + ("торговля и чтение" if scope == config.BCS_CLIENT_ID_WRITE else "только чтение")
        if accounts:
            text += f"\nСчёт: {', '.join(accounts)}"
        return text

    def _connect_with_token(self, token: str, scope: str, remember: bool, silent: bool = False) -> None:
        if not token:
            return
        self._set_status("Подключаюсь к счёту БКС…")
        self.client.set_refresh_token(token, scope)

        def done(info: dict) -> None:
            accounts = info.get("accounts") or []
            self.account_label.setText("счёт: " + (", ".join(accounts) if accounts else "подключён"))
            self._update_mode_chip()
            self.account_button.setText("Счёт подключён ✓")
            self.account_button.setObjectName("")
            self.account_button.setStyleSheet(
                f"QPushButton{{background:#16241d; border:1px solid {BUY}; "
                f"color:{BUY}; border-radius:6px; padding:7px 14px; font-weight:600;}}")
            if remember:
                self.settings.set("rememberToken", True)
                self.settings.store_token(token)
            else:
                self.settings.set("rememberToken", False)
                self.settings.store_token("")
            self.settings.set("clientId", scope)
            self.settings.save()
            self.log.log("connect", detail=f"scope={scope}")
            self.watch_timer.setInterval(max(1, int(self.settings.get("autoRefreshSec", 2) or 2)) * 1000)
            self._set_status("Подключено. Проверьте реальные данные и выставляйте заявки.")
            self.reload_market_data()
            self.refresh_watch_quotes()
            self._fill_missing_names()
            self.refresh_account()
            self.on_refresh_orders()

        def failed(error: str) -> None:
            if not silent:
                QMessageBox.critical(self, "Ошибка подключения", error)
            self._set_status("Не подключено: " + error)
            self.client.set_refresh_token("", self.client.client_id)
            self._update_mode_chip()

        self.runner.run("connect", lambda: self.client.check_connection(), on_done=done, on_error=failed)

    # ------------------------------------------------------- данные рынка
    def reload_market_data(self) -> None:
        ticker, klass = self.current_ticker, self.current_class
        frame = self.tf_combo.currentText()
        self._set_status(f"Загрузка {ticker} {frame}…")

        def done(result) -> None:
            candles, instrument = result
            self.chart.set_candles(candles, frame)
            name = str(instrument.get("name") or instrument.get("shortName") or "")
            if instrument:
                self._remember_instrument(ticker, instrument)
                step = float(instrument.get("minimumStep") or instrument.get("minStep") or 0 or 0)
                if step:
                    self.tick_size = step
            lot = self._lot_cache.get(ticker.upper(), self.current_lot) or 1
            self.current_lot = lot
            self.instrument_label.setText(name if name else f"лот {lot}")
            self._update_row_lot(ticker, lot)
            if candles:
                self.last_candle_price = candles[-1].close
            self._update_levels()
            self._recalc_order()
            self._set_status(f"Загружено {len(candles)} свечей {ticker} · {frame}")
            # перезапуск WS-потока не должен блокировать UI (внутри join старого потока)
            threading.Thread(target=self.feed.start, args=(ticker, klass), daemon=True).start()

        lot_size = self._lot_cache.get(ticker.upper())

        def load():
            candles = self.client.candles(ticker, klass, frame, bars=320)
            instrument = {}
            if lot_size is None:   # справочник запрашиваем один раз на инструмент
                try:
                    instrument = self.client.instrument(ticker, klass)
                except BcsError:
                    instrument = {}
            return candles, instrument

        def failed(error: str) -> None:
            self._set_status("Ошибка свечей: " + error)

        self.runner.run("candles", load, on_done=done, on_error=failed)

    def _refresh_candles_if_due(self) -> None:
        """Раз в минуту подтянуть последние бары, если окно открыто и есть токен."""
        if not self.client.has_token:
            return
        import time as _time
        if _time.monotonic() - self._last_candle_pull < 45:
            return
        self._last_candle_pull = _time.monotonic()
        self.reload_market_data()

    def on_timeframe_changed(self, frame: str) -> None:
        self.settings.set("timeframe", frame)
        if self.client.has_token:
            self.reload_market_data()
            self._fill_missing_names()

    def _fill_missing_names(self) -> None:
        """Подтянуть названия и лотность из справочника (одним запросом на пачку).

        Раньше спрашивали по одной бумаге на каждый тикер и только если имя пустое,
        поэтому в списке подолгу висели прочерки. Теперь справочник запрашивается
        один раз на все тикеры, и известные имена обновляют строки без пересборки.
        """
        if not self.client.has_token:
            return
        rows = self.settings.watchlist
        missing = [row["ticker"] for row in rows if not self._meta_cache.get(row["ticker"])]
        if not missing:
            return

        def load():
            return self.client.instruments(missing)

        def done(items: list) -> None:
            if not items:
                return
            changed = False
            by_ticker = {}
            for item in items:
                ticker = str(item.get("ticker") or "").upper()
                if ticker:
                    by_ticker[ticker] = item
                    self._remember_instrument(ticker, item)
            for row in self.settings.watchlist:
                instrument = by_ticker.get(row["ticker"].upper())
                if not instrument:
                    continue
                name = str(instrument.get("name") or instrument.get("shortName") or "")
                lot = self._lot_cache.get(row["ticker"].upper(), 1)
                if name and row.get("name") != name:
                    # в списке обновляем только текст: пересборка сбивает выделение
                    self._set_row_name(row["ticker"], name)
                    row["name"] = name
                    changed = True
                if lot and row.get("lotSize") != lot:
                    self._update_row_lot(row["ticker"], lot)
                    row["lotSize"] = lot
                    changed = True
            if changed:
                self.settings.set_watchlist(self.settings.watchlist)
            if self.current_ticker.upper() in by_ticker:
                instrument = by_ticker[self.current_ticker.upper()]
                title = str(instrument.get("name") or instrument.get("shortName") or "")
                if title:
                    self.instrument_label.setText(title)

        self.runner.run("instrument_names", load, on_done=done, unique=True,
                        on_error=lambda e: None)

    def _set_row_name(self, ticker: str, name: str) -> None:
        for row in range(self.watch_table.rowCount()):
            item = self.watch_table.item(row, 0)
            if item and item.text().upper() == ticker.upper():
                name_item = self.watch_table.item(row, 1)
                if name_item is not None and name_item.text() != name:
                    name_item.setText(name)
                    name_item.setToolTip(name)
                return

    def refresh_watch_quotes(self) -> None:
        rows = self.settings.watchlist
        if not rows or not self.client.has_token:
            return
        if self._quotes_busy:
            return
        self._quotes_busy = True
        instruments = [(r["ticker"], r["classCode"]) for r in rows]
        ticker, klass = self.current_ticker, self.current_class

        def load():
            quotes = self.client.quotes(instruments)
            if (ticker, klass) not in instruments and ticker.upper() not in quotes:
                try:
                    quotes.update(self.client.quotes([(ticker, klass)]))
                except BcsError:
                    pass
            return quotes

        def done(quotes) -> None:
            self._quotes_busy = False
            self._watch_quotes.update(quotes)
            self._fill_watch_prices()
            if quotes.get(ticker.upper()):
                self._apply_quote(quotes[ticker.upper()])
            self._fill_missing_names()

        def failed(error: str) -> None:
            self._quotes_busy = False
            self._set_status("Котировки: " + error)

        self.runner.run("watch_quotes", load, on_done=done, on_error=failed, unique=True)

    def _set_bid_ask(self, bid: float, ask: float) -> None:
        self.bidask_label.setText(
            f'<span style="color:{BUY}">бид {_fmt_price(bid)}</span>'
            f'<span style="color:{MUTED}">   </span>'
            f'<span style="color:{SELL}">аск {_fmt_price(ask)}</span>')

    def _apply_quote(self, quote: Quote) -> None:
        # запоздавший ответ по прошлому инструменту не должен менять цену и уровни
        if quote.ticker and self.current_ticker and quote.ticker.upper() != self.current_ticker.upper():
            return
        self.current_quote = quote
        color = BUY if quote.change >= 0 else SELL
        self.price_label.setStyleSheet(f"font-size:20px; font-weight:800; color:{color};")
        self.price_label.setText(_fmt_price(quote.last or quote.mid))
        self.change_label.setStyleSheet(f"color:{color};")
        self.change_label.setText(f"{quote.change:+.2f} ({quote.change_rate:+.2f}%)")
        self.price_label.setTextFormat(Qt.RichText)
        self._set_bid_ask(quote.bid, quote.ask)
        if self.price_spin.value() == 0 and quote.mid:
            self.price_spin.setValue(round(quote.mid, 4))
            if self._levels_reset_pending:
                # новая бумага: SL/TP пересчитаем только от её цены, а не от чужой
                self._levels_reset_pending = False
                self.chart.set_levels(type(self.chart._levels)())
                self._apply_pct_levels()
            else:
                self._apply_pct_levels()
        self._update_levels()

    def _poll_feed(self) -> None:
        snapshot = self.feed.snapshot()
        # Поток мог подняться, но первое сообщение ещё не пришло: подтягиваем REST-снимок,
        # иначе на новом инструменте стакан и цена остаются пустыми.
        if not snapshot.connected and self.client.has_token and not self._feed_rest_busy:
            self._feed_rest_busy = True
            ticker, klass = self.current_ticker, self.current_class

            def load():
                quote = self.client.quotes([(ticker, klass)])
                book = self.client.order_book(ticker, klass)
                return quote.get(ticker.upper()), book

            def done(result) -> None:
                self._feed_rest_busy = False
                quote, book = result
                if ticker != self.current_ticker:
                    return
                if quote:
                    self._watch_quotes[ticker.upper()] = quote
                    self._apply_quote(quote)
                if book is not None and book.bids:
                    self.book_widget.set_book(book)

            self.runner.run("feed_rest", load, on_done=done, unique=True,
                            on_error=lambda e: setattr(self, "_feed_rest_busy", False))
        if snapshot.quote:
            self._apply_quote(snapshot.quote)
            self.chart.update_last_price(snapshot.quote.last or snapshot.quote.mid)
        if snapshot.book is not None:
            self.book_widget.set_book(snapshot.book)
        if snapshot.trades:
            self.tape_widget.set_trades(snapshot.trades)
        status = snapshot.status if not snapshot.connected else "онлайн"
        if status != self._feed_status:
            self._feed_status = status
            if snapshot.connected:
                self.ws_chip.setText("● поток: онлайн")
                self.ws_chip.setStyleSheet(
                    f"color:{BUY}; border:1px solid {BUY}; border-radius:10px; padding:2px 10px;")
            else:
                self.ws_chip.setText("● поток: выкл")
                self.ws_chip.setStyleSheet("")
                self.ws_chip.setToolTip(snapshot.status)
        self._check_robot_exits(snapshot.quote)

    def _on_candle_hovered(self, candle: Optional[Candle]) -> None:
        if candle is None:
            self.ohlc_label.setText("Наведите курсор на свечу — увидите OHLCV.")
            return
        self.ohlc_label.setText(
            f"{candle.time:%d.%m %H:%M}   O {_fmt_price(candle.open)}  H {_fmt_price(candle.high)}  "
            f"L {_fmt_price(candle.low)}  C {_fmt_price(candle.close)}  V {candle.volume:,.0f}".replace(",", " ")
        )

    # ------------------------------------------------------------- акции
    def _rebuild_watchlist(self) -> None:
        rows = self.settings.watchlist
        self.watch_table.setRowCount(len(rows))
        for row, item in enumerate(rows):
            ticker_item = QTableWidgetItem(item["ticker"])
            ticker_item.setFont(QFont("DejaVu Sans", 9, QFont.Bold))
            name_item = QTableWidgetItem(item.get("name") or "")
            price_item = QTableWidgetItem("…")
            price_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            change_item = QTableWidgetItem("…")
            change_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            lot_item = QTableWidgetItem(str(item.get("lotSize") or 1))
            lot_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            for col, widget_item in enumerate((ticker_item, name_item, price_item, change_item, lot_item)):
                self.watch_table.setItem(row, col, widget_item)
        self._fill_watch_prices()
        self._highlight_current_row()

    def _fill_watch_prices(self) -> None:
        for row in range(self.watch_table.rowCount()):
            ticker_item = self.watch_table.item(row, 0)
            if ticker_item is None:
                continue
            quote = self._watch_quotes.get(ticker_item.text().upper())
            if quote is None or not (quote.last or quote.mid):
                continue
            price_item = self.watch_table.item(row, 2)
            change_item = self.watch_table.item(row, 3)
            color = QColor(BUY if quote.change >= 0 else SELL)
            price_item.setText(_fmt_price(quote.last or quote.mid))
            price_item.setForeground(color)
            change_item.setText(f"{quote.change_rate:+.2f}%")
            change_item.setForeground(color)

    def _remember_instrument(self, ticker: str, instrument: dict) -> None:
        if not instrument:
            return
        ticker = ticker.upper()
        self._meta_cache[ticker] = instrument
        self._lot_cache[ticker] = int(instrument.get("lotSize") or instrument.get("ratioQuantity") or 1)
        if ticker == self.current_ticker.upper():
            self.book_widget.set_lot_size(self._lot_cache[ticker])

    def _update_row_lot(self, ticker: str, lot_size: int) -> None:
        for row in range(self.watch_table.rowCount()):
            item = self.watch_table.item(row, 0)
            if item and item.text().upper() == ticker.upper():
                lot_item = self.watch_table.item(row, 4)
                if lot_item:
                    lot_item.setText(str(lot_size))

    def _highlight_current_row(self) -> None:
        for row in range(self.watch_table.rowCount()):
            item = self.watch_table.item(row, 0)
            if item and item.text().upper() == self.current_ticker.upper():
                self.watch_table.selectRow(row)
                return

    def _filter_watchlist(self, text: str) -> None:
        needle = text.strip().upper()
        for row in range(self.watch_table.rowCount()):
            item = self.watch_table.item(row, 0)
            name_item = self.watch_table.item(row, 1)
            haystack = (item.text() if item else "") + " " + (name_item.text() if name_item else "")
            self.watch_table.setRowHidden(row, bool(needle) and needle not in haystack.upper())

    def _on_watch_clicked(self, row: int, _column: int) -> None:
        item = self.watch_table.item(row, 0)
        if not item:
            return
        self._switch_ticker(item.text().upper())

    def _switch_ticker(self, ticker: str) -> None:
        """Переключить инструмент: сбросить чужие уровни и данные, загрузить заново."""
        ticker = ticker.upper()
        if not ticker or ticker == self.current_ticker:
            return
        for entry in self.settings.watchlist:
            if entry["ticker"] == ticker:
                self.current_class = entry["classCode"]
                self.current_lot = max(int(entry.get("lotSize") or 1), 1)
                break
        self.current_ticker = ticker
        lot = self._lot_cache.get(ticker, self.current_lot)
        self.book_widget.set_lot_size(lot)
        self.settings.set("ticker", ticker)
        self.settings.set("classCode", self.current_class)
        self.ticker_label.setText(ticker)
        self.instrument_label.setText("")
        self.price_label.setText("—")
        self.change_label.setText("")
        self._set_bid_ask(0.0, 0.0)
        self.current_quote = None
        # Новая бумага — снова нужно подтвердить направление, а стоп/тейк старые
        # не переносим: иначе заявка уходит по цене другого инструмента.
        self._side_confirmed = False
        self._levels_reset_pending = True
        from ..widgets.candles import PriceLevels as ChartLevels
        self.chart.set_levels(ChartLevels())
        self.price_spin.setValue(0)
        self.stop_spin.setValue(0)
        self.take_spin.setValue(0)
        self.book_widget.set_book(None)
        self.tape_widget.clear_trades()
        self.chart.set_candles([], self.tf_combo.currentText())
        self._highlight_current_row()
        self._recalc_order()
        if self.client.has_token:
            self.reload_market_data()
            self._fill_missing_names()

    def _on_portfolio_double_clicked(self, row: int, _column: int) -> None:
        item = self.portfolio_table.item(row, 0)
        if item is None or not item.text():
            return
        ticker = item.text().upper()
        if ticker == self.current_ticker:
            return
        if not any(r["ticker"] == ticker for r in self.settings.watchlist):
            self.settings.add_to_watchlist({"ticker": ticker, "classCode": config.DEFAULT_CLASS_CODE,
                                            "name": "", "lotSize": 1})
            self._rebuild_watchlist()
        self._switch_ticker(ticker)

    def on_add_ticker(self) -> None:
        ticker = self.new_ticker_edit.text().strip().upper()
        if not ticker:
            return
        if not ticker.replace("-", "").isalnum() or len(ticker) > 12:
            QMessageBox.warning(self, "Тикер", "Тикер должен состоять из латинских букв и цифр.")
            return
        self.settings.add_to_watchlist({"ticker": ticker, "classCode": config.DEFAULT_CLASS_CODE,
                                        "name": "", "lotSize": 1})
        self.new_ticker_edit.clear()
        self._rebuild_watchlist()
        if self.client.has_token:
            self._load_instrument_info(ticker)

    def _load_instrument_info(self, ticker: str) -> None:
        def done(item: dict) -> None:
            name = str(item.get("name") or item.get("shortName") or "")
            lot = int(item.get("lotSize") or 1)
            rows = self.settings.watchlist
            for row in rows:
                if row["ticker"] == ticker:
                    row["name"] = name or row.get("name", "")
                    row["lotSize"] = lot
            self.settings.set_watchlist(rows)
            self._rebuild_watchlist()
            self.refresh_watch_quotes()

        self.runner.run("instrument", lambda: self.client.instrument(ticker, config.DEFAULT_CLASS_CODE),
                        on_done=done,
                        on_error=lambda e: self._set_status(f"{ticker}: {e}"))

    # ------------------------------------------------------------- заявка
    def _set_order_side(self, side: Side) -> None:
        """Переключить направление формы: пересчитать уровни и перекрасить подсказки."""
        if side is self.order_side:
            return
        self.order_side = side
        color = BUY if side is Side.BUY else SELL
        self.side_chip.setText("ПОКУПКА" if side is Side.BUY else "ПРОДАЖА")
        self.side_chip.setStyleSheet(
            f"QLabel#SideChip{{color:{color}; border:1px solid {color};"
            f"border-radius:5px; padding:2px 8px; font-weight:700; font-size:11px;}}")
        self.buy_button.setObjectName("BuyButtonActive" if side is Side.BUY else "BuyButton")
        self.sell_button.setObjectName("SellButtonActive" if side is Side.SELL else "SellButton")
        for button in (self.buy_button, self.sell_button):
            button.style().unpolish(button)
            button.style().polish(button)
        # Стоп и тейк считаем заново под новое направление от той же цены.
        self._apply_pct_levels()
        self._update_levels()
        self._recalc_order()

    def _order_side_price(self, side: Side) -> float:
        quote = self.current_quote
        if not self.limit_radio.isChecked():
            return self.price_spin.value()
        if self.price_spin.value() > 0:
            return self.price_spin.value()
        if quote:
            return quote.ask if side is Side.BUY else quote.bid
        return 0.0

    def _update_order_type_state(self) -> None:
        self.price_spin.setEnabled(self.limit_radio.isChecked())
        self._recalc_order()

    def _apply_points_levels(self) -> None:
        """SL/TP в пунктах: для покупки стоп ниже входа, для продажи — выше."""
        side = self.order_side
        entry = self.price_spin.value() or self._order_side_price(side)
        if entry <= 0:
            return
        step = max(self.tick_size, 1e-9)
        stop_points = self.stop_points_spin.value()
        take_points = self.take_points_spin.value()
        if stop_points:
            stop = entry - stop_points * step if side is Side.BUY else entry + stop_points * step
            self.stop_spin.setValue(round(stop, 6))
            self.stop_pct_spin.blockSignals(True)
            self.stop_pct_spin.setValue(round(stop_points * step / entry * 100, 2))
            self.stop_pct_spin.blockSignals(False)
        if take_points:
            take = entry + take_points * step if side is Side.BUY else entry - take_points * step
            self.take_spin.setValue(round(take, 6))
            self.take_pct_spin.blockSignals(True)
            self.take_pct_spin.setValue(round(take_points * step / entry * 100, 2))
            self.take_pct_spin.blockSignals(False)
        self._update_levels()
        self._recalc_order()

    def _sync_points_from_prices(self, entry: float) -> None:
        """Обновить поля в пунктах под текущие цены SL/TP."""
        step = max(self.tick_size, 1e-9)
        stop = self.stop_spin.value()
        take = self.take_spin.value()
        for widget, level in ((self.stop_points_spin, stop), (self.take_points_spin, take)):
            widget.blockSignals(True)
            widget.setValue(round(abs(entry - level) / step, 3) if level and entry else 0.0)
            widget.blockSignals(False)

    def _apply_pct_levels(self) -> None:
        side = self.order_side
        entry = self.price_spin.value() or self._order_side_price(side)
        if entry <= 0:
            return
        stop, take = levels_from_percent(side, entry, self.stop_pct_spin.value(),
                                         self.take_pct_spin.value())
        if stop:
            self.stop_spin.setValue(round(stop, 4))
        if take:
            self.take_spin.setValue(round(take, 4))
        self._sync_points_from_prices(entry)
        self._update_levels()
        self._recalc_order()

    def _update_levels(self) -> None:
        from ..widgets.candles import PriceLevels as ChartLevels
        entry = self.price_spin.value() or (self.current_quote.mid if self.current_quote else 0.0)
        self.chart.set_levels(ChartLevels(
            entry=entry or None,
            stop=self.stop_spin.value() or None,
            take=self.take_spin.value() or None,
            side=self.order_side.value,
        ))

    def _on_book_price_clicked(self, price: float) -> None:
        self.price_spin.setValue(round(price, 4))
        self._apply_pct_levels()
        self._update_levels()

    def _recalc_order(self) -> None:
        # Пересчёт сводки меняет поля формы — это не действие пользователя,
        # сторону заявки трогать нельзя.
        self.lots_spin.blockSignals(True)
        try:
            self._recalc_order_inner()
        finally:
            self.lots_spin.blockSignals(False)

    def _recalc_order_inner(self) -> None:
        lots = self.lots_spin.value()
        price = self.price_spin.value() or (self.current_quote.mid if self.current_quote else 0.0)
        lot_size = max(self.current_lot, 1)
        quantity = lots * lot_size
        cost = price * quantity
        stop = self.stop_spin.value()
        take = self.take_spin.value()
        risk = abs(price - stop) * quantity if stop and price else 0.0
        reward = abs(take - price) * quantity if take and price else 0.0
        risk_points = abs(price - stop) if stop and price else 0.0
        reward_points = abs(take - price) if take and price else 0.0
        parts = [
            f"{'покупка' if self.order_side is Side.BUY else 'продажа'}",
            f"{quantity} шт",
            f"{_fmt_money(cost)} ₽",
        ]
        # Пункты — в строке (коротко), рубли — в подсказке: панель узкая.
        if risk_points:
            parts.append(f"риск {risk_points:.2f} п.")
        if reward_points:
            parts.append(f"тейк {reward_points:.2f} п.")
        self.order_summary.setText(" · ".join(parts))
        detail = [f"{lots} лот × {lot_size} = {quantity} шт"]
        if price:
            detail.append(f"цена {_fmt_price(price)}")
        detail.append(f"сумма {_fmt_money(cost)} ₽")
        if risk:
            detail.append(f"риск {_fmt_level(risk_points)} п. = {_fmt_money(risk)} ₽ на {quantity} шт")
        if reward:
            detail.append(f"потенциал {_fmt_level(reward_points)} п. = {_fmt_money(reward)} ₽")
        if risk and reward:
            detail.append(f"соотношение прибыль/риск {reward / risk:.1f}")
        self.order_summary.setToolTip(" · ".join(detail))
        self._update_levels()

    def on_submit(self, side: Side) -> None:
        if not self.client.has_token:
            QMessageBox.information(self, "Нет подключения",
                                     "Сначала подключитесь к реальному счёту БКС.")
            return
        if self.client.client_id != config.BCS_CLIENT_ID_WRITE:
            QMessageBox.warning(self, "Только чтение",
                                "Токен выпущен с правом «только чтение» — торговля недоступна.\n"
                                "Подключитесь с токеном «для торговли и чтения».")
            return
        if self.order_side is not side:
            # Первый клик по кнопке не отправляет заявку: сначала показываем, как
            # выглядят стоп и тейк именно для этого направления.
            self._set_order_side(side)
            self._side_confirmed = False
        if not self._side_confirmed:
            # Первый клик: показываем уровни и просим подтвердить второй раз.
            self._side_confirmed = True
            self._set_status(
                f"{side.title} {self.current_ticker}: стоп {_fmt_price(self.stop_spin.value())}, "
                f"тейк {_fmt_price(self.take_spin.value())}. Нажмите кнопку ещё раз, "
                "чтобы выставить заявку.")
            return
        lots = self.lots_spin.value()
        lot_size = max(self.current_lot, 1)
        quantity = lots * lot_size
        limit = self.limit_radio.isChecked()
        price = self.price_spin.value()
        if limit and price <= 0:
            price = self._order_side_price(side)
        if not limit:
            price = self.current_quote.mid if self.current_quote else (self.chart.candles[-1].close if self.chart.candles else 0.0)
        if limit and price <= 0:
            QMessageBox.warning(self, "Цена", "Укажите цену лимитной заявки или выберите рыночную.")
            return
        stop = self.stop_spin.value() or None
        take = self.take_spin.value() or None
        if stop or take:
            ok, _message = validate_levels(side, price, stop, take)
            if not ok:
                # Уровни остались от противоположной стороны — пересчитываем по процентам
                stop, take = levels_from_percent(side, price, self.stop_pct_spin.value(),
                                                 self.take_pct_spin.value())
                if stop:
                    self.stop_spin.setValue(round(stop, 4))
                if take:
                    self.take_spin.setValue(round(take, 4))
                ok, message = validate_levels(side, price, stop, take)
                if not ok:
                    QMessageBox.warning(self, "Стоп-лосс / тейк-профит", message)
                    return
        if quantity <= 0:
            QMessageBox.warning(self, "Количество", "Количество должно быть больше нуля.")
            return
        # Проверяем, что на счёте есть бумага (для продажи) или деньги (для покупки):
        # иначе биржа отклонит заявку, и человек не поймёт почему.
        ok_deal, why = self._check_deal_possible(side, quantity, price)
        if not ok_deal:
            QMessageBox.warning(self, f"Нельзя {side.title.lower()} {self.current_ticker}", why)
            return
        cost = price * quantity
        summary = (
            f"<b>{side.title.upper()}</b> {self.current_ticker} ({self.current_class})<br>"
            f"{lots} лот × {lot_size} = <b>{quantity} шт</b><br>"
            f"Тип: {'лимитная по ' + _fmt_price(price) if limit else 'рыночная'}<br>"
            f"Сумма: <b>{_fmt_money(cost)} ₽</b>"
        )
        if stop:
            summary += (f"<br>Стоп-лосс: {_fmt_price(stop)} "
                        f"({_fmt_level(abs(price - stop))} п. · {_fmt_money(abs(price - stop) * quantity)} ₽ риска)")
        if take:
            summary += (f"<br>Тейк-профит: {_fmt_price(take)} "
                        f"({_fmt_level(abs(take - price))} п. · {_fmt_money(abs(take - price) * quantity)} ₽)")
        if self.settings.get("confirmOrders", True):
            answer = QMessageBox.question(
                self, "Подтверждение заявки",
                summary + "<br><br>Выставить заявку на реальном счёте?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        self._submit_order(side=side, limit=limit, price=price, quantity=quantity,
                           lots=lots, lot_size=lot_size, stop=stop, take=take)

    def _submit_order(self, *, side: Side, limit: bool, price: float, quantity: int,
                      lots: int, lot_size: int, stop: Optional[float],
                      take: Optional[float]) -> None:
        ticker, klass = self.current_ticker, self.current_class
        self.buy_button.setEnabled(False)
        self.sell_button.setEnabled(False)
        self._set_status(f"Отправка заявки {side.title.lower()} {ticker}…")
        order_type = 2 if limit else 1

        def send():
            return self.client.place_order(
                ticker=ticker, class_code=klass, side=int(side.bcs_code),
                order_type=order_type, quantity=quantity,
                price=price if limit else None, sync=True,
            )

        def done(report) -> None:
            self.buy_button.setEnabled(True)
            self.sell_button.setEnabled(True)
            status = str(report.status)
            filled = report.filled_quantity or 0
            status_text = describe_status(status)
            # Раньше любое «не пустое» считалось работой, поэтому отклонённая заявка
            # висела в журнале как «в работе» со стопом 0. Теперь статус честный.
            if status in {"1", "4"}:
                self._log_order_failure(ticker, side, quantity, price, stop, take, report, status_text)
                self._set_status(f"Заявка {side.title.lower()} {ticker}: {status_text}")
                QMessageBox.critical(
                    self, "Заявка отклонена",
                    f"Брокер не принял заявку ({status_text}).\n\n"
                    f"Код ответа: {status or 'пусто'}.\n"
                    "Чаще всего это значит: нет бумаги на счёте для продажи, не хватает "
                    "денег на покупку, истекла сессия торгов или цена вне коридора биржи.\n\n"
                    "Проверьте вкладку «Портфель» и повторите заявку.")
                self.on_refresh_orders()
                self.refresh_account()
                return
            if filled or status in {"2", "3", "0", "5", "10", "11"}:
                fill_price = report.average_price or (report.price if limit else price)
                trade_status = TradeStatus.ACTIVE if filled else TradeStatus.NEW
                trade = Trade(
                    ticker=ticker, class_code=klass, side=side, lots=lots, lot_size=lot_size,
                    entry_price=fill_price or price, stop_price=stop, take_price=take,
                    client_order_id=report.client_order_id, status=trade_status,
                    message=status_text, account=", ".join(self.portfolio.accounts) if self.portfolio else "",
                    portfolio_position=self._portfolio_quantity(ticker, side, quantity),
                    portfolio_settled=filled > 0,
                )
                self.trades.add(trade)
                fallback = getattr(self.client, "_sync_order_fallback_error", None)
                detail = f"{status_text}; стоп={stop}; тейк={take}"
                if fallback:
                    detail += f"; /orders/sync: {fallback}"
                self.log.log("order", ticker=ticker, side=side.title, quantity=quantity,
                             price=price, detail=detail, payload=report.raw)
                self._refresh_trades_table()
                self._set_status(f"Заявка {side.title.lower()} {ticker}: {status_text}")
                self.on_refresh_orders()
                self.refresh_account()
                if stop or take:
                    QMessageBox.information(
                        self, "Заявка принята",
                        f"{side.title} {ticker}: {status_text}.\n\n"
                        f"Стоп {_fmt_price(stop)}, тейк {_fmt_price(take)}.\n"
                        "Робот держит их под контролем, пока приложение открыто.")
                return
            self._log_order_failure(ticker, side, quantity, price, stop, take, report, status_text)

        def failed(error: str) -> None:
            self.buy_button.setEnabled(True)
            self.sell_button.setEnabled(True)
            self.log.log("order_error", ticker=ticker, side=side.title, quantity=quantity,
                         price=price, detail=error)
            rejected = Trade(
                ticker=ticker, class_code=klass, side=side, lots=lots, lot_size=lot_size,
                entry_price=price, stop_price=stop, take_price=take,
                status=TradeStatus.REJECTED, message=error,
                account=", ".join(self.portfolio.accounts) if self.portfolio else "",
                portfolio_position=self._portfolio_quantity(ticker),
            )
            self.trades.add(rejected)
            self._refresh_trades_table()
            self._set_status("Заявка не выставлена: " + error)
            QMessageBox.critical(self, "Заявка не выставлена", error)

        self.runner.run("order", send, on_done=done, on_error=failed)

    def _check_deal_possible(self, side: Side, quantity: int, price: float) -> tuple[bool, str]:
        """Проверка «есть ли чем торговать» по данным счёта (без сети).

        Если портфель ещё не загружен — подтягиваем его синхронно, но не дольше
        пары секунд: лучше подождать, чем отправить заведомо отклоняемую заявку.
        """
        if self.portfolio is None and self.client.has_token:
            try:
                self.portfolio = self.client.portfolio()
            except BcsError:
                self.portfolio = None
        portfolio = self.portfolio
        if portfolio is None:
            return True, ""     # данных нет — не мешаем торговать
        positions = {p.ticker.upper(): p.quantity for p in portfolio.positions}
        return check_side_affordable(side, self.current_ticker, quantity, positions,
                                     portfolio.cash_free, price)

    def _portfolio_quantity(self, ticker: str, side: Optional[Side] = None,
                            quantity: int = 0) -> float:
        """Сколько штук бумаги было на счёте до этой заявки.

        Для продажи вычитаем проданное только после исполнения, поэтому при
        постановке берём текущее количество как «было».
        """
        if not self.portfolio:
            return 0.0
        for position in self.portfolio.positions:
            if position.ticker.upper() == ticker.upper():
                return position.quantity
        return 0.0

    def _log_order_failure(self, ticker: str, side: Side, quantity: int, price: float,
                           stop: Optional[float], take: Optional[float], report, text: str) -> None:
        """Отказ брокера: сделка остаётся в журнале как отклонённая, с уровнями на месте."""
        self.log.log("order_rejected", ticker=ticker, side=side.title, quantity=quantity,
                     price=price, detail=text, payload=getattr(report, "raw", None))
        self.trades.add(Trade(
            ticker=ticker, class_code=self.current_class, side=side, lots=max(quantity // max(self.current_lot, 1), 1),
            lot_size=max(self.current_lot, 1), entry_price=report.average_price or price,
            stop_price=stop, take_price=take, status=TradeStatus.REJECTED, message=text,
            client_order_id=report.client_order_id,
            account=", ".join(self.portfolio.accounts) if self.portfolio else "",
            portfolio_position=self._portfolio_quantity(ticker),
        ))
        self._refresh_trades_table()

    # --------------------------------------------------------- робот SL/TP
    def _check_robot_exits(self, quote: Optional[Quote]) -> None:
        if not quote or not self.auto_exit_check.isChecked():
            return
        price = quote.last or quote.mid
        if not price:
            return
        for signal in self.trades.check_exits(price, self.current_ticker):
            self._close_trade(signal, market=True)

    def _close_trade(self, signal: ExitSignal, market: bool = True) -> None:
        """Закрыть реальную позицию встречной рыночной заявкой.

        Закрываем только то, что действительно исполнено (статус «в работе»):
        иначе на счёт уходила встречная заявка по сделке, которой нет.
        """
        trade = signal.trade
        if trade.status is not TradeStatus.ACTIVE:
            return
        # Защита от повторных срабатываний: помечаем сразу
        trade.status = TradeStatus.CLOSED
        trade.exit_reason = signal.reason
        trade.exit_price = None
        self._set_status(f"Закрываю {trade.ticker} по {signal.reason}…")

        def send():
            return self.client.place_order(
                ticker=trade.ticker, class_code=trade.class_code,
                side=int(trade.exit_side().bcs_code), order_type=1,
                quantity=trade.quantity, sync=True,
            )

        def done(report) -> None:
            status = str(report.status)
            if status in {"1", "4"}:
                # встречная заявка отклонена — позиция на счёте осталась!
                trade.status = TradeStatus.ACTIVE
                trade.exit_reason = ""
                self._refresh_trades_table()
                self.log.log("exit_rejected", ticker=trade.ticker, side=trade.exit_side().title,
                             quantity=trade.quantity, detail=describe_status(status),
                             payload=report.raw)
                QMessageBox.critical(
                    self, "Позиция не закрыта",
                    f"{trade.ticker}: брокер отклонил встречную заявку "
                    f"({describe_status(status)}).\n\nПозиция всё ещё на счёте — "
                    "закройте её вручную или проверьте портфель.")
                return
            trade.exit_price = (report.average_price or signal.price
                                or (self.current_quote.mid if self.current_quote else trade.entry_price))
            trade.status = TradeStatus.CLOSED
            self._refresh_trades_table()
            self.log.log("robot_exit", ticker=trade.ticker, side=trade.exit_side().title,
                         quantity=trade.quantity, price=trade.exit_price or 0.0,
                         detail=signal.reason, payload=report.raw)
            pnl = trade.pnl
            QMessageBox.information(
                self, "Позиция закрыта",
                f"{trade.ticker}: {signal.reason}.\n"
                f"Вход {_fmt_price(trade.entry_price or 0)} → выход {_fmt_price(trade.exit_price or 0)}.\n"
                f"Результат: {_fmt_level(trade.pnl_points() or 0)} п. · {_fmt_money(pnl or 0)} ₽")
            self._set_status(
                f"{trade.ticker}: позиция закрыта по «{signal.reason}», "
                f"результат {_fmt_level(trade.pnl_points() or 0)} п.")
            self.on_refresh_orders()
            self.refresh_account()

        def failed(error: str) -> None:
            trade.status = TradeStatus.ACTIVE
            self._refresh_trades_table()
            self.log.log("robot_exit_error", ticker=trade.ticker, side=trade.exit_side().title,
                         quantity=trade.quantity, detail=error)
            QMessageBox.critical(self, "Не удалось закрыть позицию",
                                 f"{trade.ticker}: {error}\n\nПозиция осталась на счёте — "
                                 "закройте её вручную.")

        self.runner.run("robot_exit", send, on_done=done, on_error=failed)

    def on_close_selected_trade(self) -> None:
        row = self.trades_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "Позиции", "Выберите позицию в таблице.")
            return
        item = self.trades_table.item(row, len(TRADE_COLUMNS) - 1)
        trade = self.trades.find(item.data(Qt.UserRole) or "") if item else None
        if trade is None:
            return
        if trade.status is not TradeStatus.ACTIVE:
            QMessageBox.information(
                self, "Позиции",
                f"Сделка в статусе «{trade.status.value}» — закрывать нечего.\n"
                "Закрыть можно только исполненную позицию («в работе»).")
            return
        answer = QMessageBox.question(
            self, "Закрытие позиции",
            f"Закрыть {trade.ticker} ({trade.lots} лот) по рынку?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self._close_trade(ExitSignal(trade, "ручное закрытие", trade.entry_price), market=True)

    # ------------------------------------------------------------ заявки БКС
    def on_refresh_orders(self) -> None:
        if not self.client.has_token:
            return

        def done(orders) -> None:
            self.orders = orders
            self.orders_table.setRowCount(len(orders))
            for row, order in enumerate(orders):
                created = str(order.raw.get("createdAt") or "")
                created = created[:19].replace("T", " ")[11:] if "T" in created else created
                values = [
                    created,
                    order.ticker,
                    "Покупка" if str(order.side) == "1" else "Продажа",
                    str(order.order_quantity),
                    _fmt_price(order.average_price or order.price),
                    describe_status(order.status),
                    order.client_order_id,
                ]
                for col, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setData(Qt.UserRole, order.client_order_id)
                    if col == 5:
                        item.setForeground(QColor(BUY if order.is_active else MUTED))
                    self.orders_table.setItem(row, col, item)
            self._sync_trades_with_orders(orders)
            self._refresh_trades_table()

        self.runner.run("orders", self.client.orders, on_done=done, unique=True,
                        on_error=lambda e: self._set_status("Заявки: " + e))

    def _sync_trades_with_orders(self, orders: list) -> None:
        """Перевести заявки робота в «в работе», когда БКС их исполнил."""
        by_id = {o.client_order_id: o for o in orders if o.client_order_id}
        changed = False
        for trade in self.trades.trades:
            order = by_id.get(trade.client_order_id)
            if order is None:
                continue
            filled = order.filled_quantity or 0
            status = str(order.status)
            if trade.status is TradeStatus.NEW and filled > 0:
                trade.status = TradeStatus.ACTIVE
                trade.entry_price = order.average_price or trade.entry_price
                trade.message = describe_status(status)
                trade.portfolio_settled = True
                changed = True
                self.log.log("fill", ticker=trade.ticker, side=trade.side.title,
                             quantity=filled, price=trade.entry_price,
                             detail="заявка исполнена, SL/TP взяты под контроль")
            elif trade.status is TradeStatus.NEW and status == "1":
                # отменена брокером/биржей, пока ждала исполнения
                trade.status = TradeStatus.CANCELLED
                trade.message = describe_status(status)
                changed = True
            elif trade.status is TradeStatus.NEW and status in {"2", "11"} and not filled:
                trade.status = TradeStatus.ACTIVE
                trade.message = describe_status(status)
                changed = True
        if changed:
            self._refresh_trades_table()

    def on_cancel_selected_order(self) -> None:
        row = self.orders_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "Заявки", "Выберите заявку в таблице.")
            return
        item = self.orders_table.item(row, 0)
        if item is None:
            return
        order_id = item.data(Qt.UserRole)
        answer = QMessageBox.question(self, "Отмена заявки",
                                      f"Отменить заявку {order_id}?",
                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        self._set_status("Отмена заявки…")
        self.runner.run("cancel", lambda: self.client.cancel_order(order_id),
                        on_done=lambda report: (self._set_status("Заявка отменена"), self.on_refresh_orders()),
                        on_error=lambda e: QMessageBox.critical(self, "Ошибка отмены", e))

    # --------------------------------------------------------------- счёт
    def refresh_account(self) -> None:
        """Портфель: деньги, бумаги, P&L — в шапку и на вкладку «Портфель»."""
        if not self.client.has_token or self._portfolio_busy:
            return
        self._portfolio_busy = True

        def done(portfolio: Portfolio) -> None:
            self._portfolio_busy = False
            self._apply_portfolio(portfolio)

        def failed(error: str) -> None:
            self._portfolio_busy = False
            self._set_status("Портфель: " + error)

        self.runner.run("portfolio", self.client.portfolio, on_done=done, on_error=failed,
                        unique=True)

    # старый вызов из меню/после подключения
    def refresh_portfolio(self) -> None:
        self.refresh_account()

    def _apply_portfolio(self, portfolio: Portfolio) -> None:
        self.portfolio = portfolio
        self._reconcile_trades(portfolio)
        cash = portfolio.cash_free or portfolio.cash_total
        pnl = portfolio.pnl_rub
        # «всего» = свободные деньги + заблокированные + бумаги; cash_total уже включает
        # заблокированное, поэтому складываем его с бумагами ровно один раз
        total = portfolio.cash_total + portfolio.positions_value
        full = f"{_fmt_money(cash)} ₽ свободно · {_fmt_money(total)} ₽ всего"
        self.account_label.setText(full)
        self.account_label.setMinimumWidth(
            min(self.account_label.fontMetrics().horizontalAdvance(full) + 6, 430))
        self.account_label.setToolTip(
            f"Свободно: {_fmt_money(cash)} ₽\n"
            f"Всего с бумагами: {_fmt_money(total)} ₽\n"
            f"Нереализованный P&L: {pnl:+,.0f} ₽\n"
            f"Позиций: {len(portfolio.positions)}")
        self.account_label.setToolTip(
            f"Деньги: {_fmt_money(portfolio.cash_total)} ₽ (свободно {_fmt_money(portfolio.cash_free)} ₽, "
            f"заблокировано {_fmt_money(portfolio.cash_blocked)} ₽)\n"
            f"Бумаги: {_fmt_money(portfolio.positions_value)} ₽\n"
            f"Оценка портфеля: {_fmt_money(portfolio.total_value)} ₽\n"
            f"Нереализованный P&L: {pnl:+,.0f} ₽")
        account = f"счёт {', '.join(portfolio.accounts)} · " if portfolio.accounts else ""
        self.portfolio_summary.setText(
            f"{account}свободно {_fmt_money(cash)} ₽ · бумаги "
            f"{_fmt_money(portfolio.positions_value)} ₽ · всего {_fmt_money(total)} ₽ · "
            f"P&L {pnl:+,.0f} ₽")
        self.portfolio_summary.setToolTip(
            f"Позиций: {len(portfolio.positions)} · заблокировано {_fmt_money(portfolio.cash_blocked)} ₽")
        # сводка двухстрочная (счёт + деньги + бумаги) — место под две строки
        self.portfolio_summary.adjustSize()
        self.portfolio_summary.setStyleSheet(
            f"color:{BUY if pnl >= 0 else SELL};" if portfolio.positions else "")
        table = self.portfolio_table
        table.setUpdatesEnabled(False)
        try:
            table.setRowCount(len(portfolio.positions))
            for row, position in enumerate(portfolio.positions):
                pnl_color = QColor(BUY if position.pnl_rub >= 0 else SELL)
                values = [
                    position.ticker,
                    position.name,
                    f"{position.quantity:,.0f}".replace(",", " "),
                    f"{position.lots:.0f}" if position.lots else "—",
                    _fmt_price(position.average_price),
                    _fmt_price(position.current_price),
                    _fmt_money(position.value_rub),
                    f"{position.pnl_rub:+,.0f}".replace(",", " "),
                    f"{position.pnl_percent:+.2f}%",
                ]
                for col, value in enumerate(values):
                    item = table.item(row, col)
                    if item is None:
                        item = QTableWidgetItem(value)
                        table.setItem(row, col, item)
                    elif item.text() != value:
                        item.setText(value)
                    if col == 0:
                        item.setFont(QFont("DejaVu Sans", 9, QFont.Bold))
                    if col == 1:
                        item.setForeground(QColor(MUTED))
                    if col in (2, 3, 4, 5, 6, 7, 8):
                        item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    if col in (7, 8):
                        item.setForeground(pnl_color)
        finally:
            table.setUpdatesEnabled(True)

    # --------------------------------------------- сверка сделок с портфелем
    def _reconcile_trades(self, portfolio: Portfolio) -> None:
        """Сверить сделки робота с реальными бумагами на счёте.

        Смысл: журнал не должен показывать закрытую позицию, если бумага всё ещё
        лежит на счёте, и наоборот. Если бумага по сделке на счёте есть, а робот
        считал её незакрытой — значит исполнение не заметили (перезапуск, сбой
        связи), и позицию надо взять под контроль, а не бросать без стопа.
        """
        holdings = {p.ticker.upper(): p.quantity for p in portfolio.positions}
        changed = False
        for trade in self.trades.active():
            have = holdings.get(trade.ticker.upper(), 0.0)
            expected = trade.quantity if trade.status is TradeStatus.ACTIVE else 0
            if trade.status is TradeStatus.NEW and have > 0 and not trade.portfolio_settled:
                # заявка на самом деле исполнилась (узнали по портфелю)
                trade.status = TradeStatus.ACTIVE
                trade.portfolio_settled = True
                trade.message = "исполнена (подтверждено портфелем)"
                trade.portfolio_settled = True
                changed = True
                self.log.log("fill_from_portfolio", ticker=trade.ticker, side=trade.side.title,
                             quantity=trade.quantity, price=trade.entry_price,
                             detail="позиция найдена в портфеле, SL/TP взяты под контроль")
                continue
            if (trade.status is TradeStatus.ACTIVE and expected and trade.portfolio_settled
                    and have < expected):
                trade.warning = (
                    f"на счёте {have:.0f} шт вместо {expected} шт — позиция могла быть "
                    "закрыта вне робота")
        if changed:
            self._refresh_trades_table()
            self._refresh_positions_table()

    def _refresh_positions_table(self) -> None:
        """Строка «Позиции робота» на вкладке портфеля: что открыто и где стоп."""
        rows = self.trades.positions()
        if hasattr(self, "positions_label"):
            if rows:
                self.positions_label.setText(
                    "В работе: " + ", ".join(
                        f"{t.ticker} {t.lots} лот, стоп {_fmt_price(t.stop)}, "
                        f"тейк {_fmt_price(t.take)}" for t in rows))
            else:
                self.positions_label.setText("Открытых позиций робота нет.")

    # ------------------------------------------------------- позиции робота
    def _refresh_trades_table(self) -> None:
        rows = list(reversed(self.trades.trades))
        if hasattr(self, "journal_hint"):
            self.journal_hint.setVisible(not rows)
        self._refresh_positions_table()
        self.trades_table.setRowCount(len(rows))
        for row, trade in enumerate(rows):
            pnl = trade.pnl
            values = [
                trade.created_at.strftime("%d.%m %H:%M"),
                trade.ticker,
                trade.side.title,
                str(trade.lots),
                _fmt_price(trade.entry_price),
                _fmt_price(trade.stop) if trade.stop else "—",
                _fmt_price(trade.take) if trade.take else "—",
                _trade_status_text(trade),
                _fmt_level(_risk_points(trade)),
                _fmt_level(_reward_points(trade)),
                _fmt_money(pnl) if pnl is not None else "—",
                _fmt_level(trade.pnl_points()) if trade.pnl_points() is not None else "—",
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.UserRole, trade.client_order_id)
                if col == 2:
                    item.setForeground(QColor(BUY if trade.side is Side.BUY else SELL))
                if col in (10, 11) and pnl is not None:
                    item.setForeground(QColor(BUY if pnl >= 0 else SELL))
                if col in (4, 5, 6, 8, 9, 10, 11):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.trades_table.setItem(row, col, item)
        stats = self.trades.stats()
        self.stats_label.setText(
            f"закрыто {stats['closed']} · winrate {stats['winrate']:.0f}% · "
            f"итог {_fmt_money(stats['pnl'])} ₽"
        )
        self.stats_label.setToolTip(
            f"Закрытых: {stats['closed']}, прибыльных: {stats['wins']}, "
            f"winrate {stats['winrate']:.0f}%, итог {_fmt_money(stats['pnl'])} ₽ (комиссия учтена)")


# --- вспомогательные ---------------------------------------------------------

def _card_title(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("CardTitle")
    return label


def _fmt_price(value: Optional[float]) -> str:
    if not value:
        return "—"
    if value >= 1000:
        return f"{value:,.2f}".replace(",", " ")
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _elide(label: QLabel, text: str) -> str:
    """Обрезать текст под ширину метки, чтобы он не расширял окно и не вылезал."""
    width = label.width()
    if width <= 0:
        return text
    return label.fontMetrics().elidedText(text, Qt.ElideRight, max(width - 4, 24))


def _risk_points(trade: Trade) -> float:
    """Риск сделки в пунктах — по стопу, который был задан при входе."""
    stop = trade.stop
    if not stop or not trade.entry_price:
        return 0.0
    return abs(trade.entry_price - stop)


def _reward_points(trade: Trade) -> float:
    take = trade.take
    if not take or not trade.entry_price:
        return 0.0
    return abs(take - trade.entry_price)


def _trade_status_text(trade: Trade) -> str:
    """Статус сделки для журнала: словами + причина выхода/расхождение."""
    text = trade.status.value
    if getattr(trade, "warning", ""):
        text += " ⚠"
    if getattr(trade, "warning", ""):
        text += f" ({trade.warning})"
    if trade.exit_reason:
        text += f" ({trade.exit_reason})"
    if trade.status is TradeStatus.REJECTED and trade.message:
        text += f": {trade.message}"
    return text


def _fmt_level(value: Optional[float]) -> str:
    """Пункты/уровни: до трёх знаков, без хвостовых нулей."""
    if value is None:
        return "—"
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return text or "0"


def _fmt_money(value: Optional[float]) -> str:
    """Сумма без лишних копеек: 4 731 ₽ — копейки только при их наличии."""
    if value is None:
        return "—"
    rounded = round(float(value), 2)
    if abs(rounded - round(rounded)) < 0.005:
        return f"{round(rounded):,}".replace(",", " ")
    return f"{rounded:,.2f}".replace(",", " ")
