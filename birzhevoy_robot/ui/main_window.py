"""Главное окно: три раздела, форма заявки, журнал и портфель.

Окно ничего не решает: каждый обработчик клика вызывает сценарий из `Service`
и показывает его ответ. Любое изменение состояния — из ответа сценария,
а не из догадки интерфейса.
"""

from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (QAction, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                             QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox,
                             QPlainTextEdit, QPushButton, QSplitter, QTabWidget, QVBoxLayout,
                             QWidget)

from .. import config, theme
from ..bcs import BcsClient
from ..core import Direction, ExitSignal, TradeStatus
from ..journal import Journal
from ..service import OrderPreview, Plan, Service
from ..tradelog import TradeLog
from ..storage import Settings, load_settings, save_settings
from ..worker import DataWorker, Feed
from ..widgets import (CandleChart, ChartLevels, JournalTable, OrderBookWidget, OrderForm,
                       PortfolioTable, TapeWidget, Watchlist)

REFRESH_MS = 400            # как часто окно проверяет версию данных (без сети)
POSITIONS_LIMIT = 200


class TokenDialog(QDialog):
    """Ввод токена. Токен не показывается в открытом виде после сохранения."""

    def __init__(self, token: str = "", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Подключение к БКС")
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        text = QLabel("Вставьте refresh-токен из личного кабинета БКС "
                      "(право «торговля и чтение»).\n"
                      "Токен хранится только на этом компьютере.")
        text.setWordWrap(True)
        layout.addWidget(text)
        form = QFormLayout()
        self.field = QLineEdit(token)
        self.field.setEchoMode(QLineEdit.Password)
        self.field.setPlaceholderText("refresh-токен")
        form.addRow("Токен", self.field)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def token(self) -> str:
        return self.field.text().strip()


class RiskDialog(QDialog):
    """Соглашение о риске — показывается один раз."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Перед началом торговли")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        text = QLabel(
            "Робот выставляет реальные заявки на вашем брокерском счёте.\n\n"
            "• Стоп-лосс и тейк-профит — это ваши уровни, а не гарантия исполнения.\n"
            "• Робот закрывает позицию по рынку при достижении уровня: цена выхода "
            "может отличаться от уровня.\n"
            "• При разрыве связи позиция остаётся на счёте — проверяйте её вручную.\n"
            "• Начните с минимального количества лотов.")
        text.setWordWrap(True)
        layout.addWidget(text)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok)
        buttons.button(QDialogButtonBox.Ok).setText("Понятно, начать")
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)


class MainWindow(QMainWindow):
    def __init__(self, settings: Optional[Settings] = None):
        super().__init__()
        self.settings = settings or load_settings()
        self.demo = bool(getattr(config, "DEMO_MODE", False))
        title = f"{config.APP_NAME} {config.APP_VERSION}"
        self.setWindowTitle(title + (" — ДЕМО" if self.demo else ""))
        self.resize(*self.settings.window)
        self.setMinimumSize(880, 560)

        self.journal = Journal(config.JOURNAL_FILE)
        self.trade_log = TradeLog(config.TRADE_LOG_FILE)
        self.client = BcsClient(trade_log=self.trade_log)
        self.service = Service(self.client, self.journal)
        self.feed = Feed()
        self.worker: Optional[DataWorker] = None
        self._current: tuple[str, str] = (self.settings.ticker, config.DEFAULT_CLASS)
        self._lot_sizes: dict[str, int] = {}
        self._last_versions = (0, 0, 0, 0, 0, 0)
        self._positions_limit = POSITIONS_LIMIT

        self._build_ui()
        self._build_menu()
        self.statusBar().showMessage("Готово. Подключитесь к счёту БКС.")

        if self.settings.refresh_token:
            self.client.set_refresh_token(self.settings.refresh_token)
            self.service.restore()
            self._render_journal()
            QTimer.singleShot(150, self._start_worker)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh_view)
        self.timer.start(REFRESH_MS)
        self.setStyleSheet(theme.STYLESHEET)

    # --- построение --------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(8, 8, 8, 6)
        layout.setSpacing(6)

        self.connection_label = QLabel("не подключено")
        self.connection_label.setObjectName("dim")
        header = QHBoxLayout()
        if self.demo:
            demo_label = QLabel("ДЕМО · заявки не уходят на биржу")
            demo_label.setStyleSheet(
                f"background:{theme.CHIP_SELL_BG}; color:{theme.DOWN}; border:1px solid {theme.DOWN};"
                f"border-radius:6px; padding:3px 10px; font-weight:bold;")
            header.addWidget(demo_label)
        header.addWidget(QLabel("Счёт:"))
        header.addWidget(self.connection_label, 1)
        self.stream_label = QLabel("данные: —")
        self.stream_label.setObjectName("dim")
        header.addWidget(self.stream_label)
        self.connect_button = QPushButton("Подключиться")
        self.connect_button.clicked.connect(self._on_connect_clicked)
        header.addWidget(self.connect_button)
        layout.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_trade_tab(), "Торговля")
        self.tabs.addTab(self._build_portfolio_tab(), "Портфель")
        self.tabs.addTab(self._build_journal_tab(), "Журнал")
        layout.addWidget(self.tabs, 1)
        self.setCentralWidget(central)

    def _build_trade_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(6, 6, 6, 6)
        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(QLabel("Бумаги"))
        self.watchlist = Watchlist()
        self.watchlist.set_instruments([(t, n, c) for t, n, c in self.settings.watchlist])
        self.watchlist.ticker_chosen.connect(self._on_ticker_chosen)
        left_layout.addWidget(self.watchlist, 1)
        left.setMinimumWidth(170)
        splitter.addWidget(left)

        center = QWidget()
        center_layout = QVBoxLayout(center)
        center_layout.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.instrument_label = QLabel(self.settings.ticker)
        self.instrument_label.setObjectName("title")
        bar.addWidget(self.instrument_label)
        self.price_label = QLabel("—")
        self.price_label.setFont(theme.mono(13, bold=True))
        bar.addWidget(self.price_label)
        bar.addStretch(1)
        self.timeframe_combo = QComboBox()
        self.timeframe_combo.addItems(list(config.TIMEFRAMES))
        self.timeframe_combo.setCurrentText(self.settings.timeframe)
        self.timeframe_combo.currentTextChanged.connect(self._on_timeframe)
        bar.addWidget(self.timeframe_combo)
        center_layout.addLayout(bar)
        self.chart = CandleChart()
        center_layout.addWidget(self.chart, 1)
        # панели стакан/лента раздвигаются мышью: на узком окне их можно сжать
        self.market_splitter = QSplitter(Qt.Horizontal)
        self.market_splitter.setChildrenCollapsible(False)
        self.book_widget = OrderBookWidget()
        self.tape_widget = TapeWidget()
        self.market_splitter.addWidget(self.book_widget)
        self.market_splitter.addWidget(self.tape_widget)
        self.market_splitter.setSizes([240, 260])
        self.market_splitter.setMinimumHeight(140)
        center_layout.addWidget(self.market_splitter, 0)
        center.setMinimumWidth(320)
        splitter.addWidget(center)

        self.order_form = OrderForm()
        self.order_form.preview_requested.connect(self._on_preview)
        self.order_form.submit_requested.connect(self._on_submit)
        self.order_form.direction_changed.connect(self._on_direction)
        self.order_form.levels_changed.connect(self._sync_chart_levels)
        splitter.addWidget(self.order_form)

        splitter.setSizes(self.settings.panels)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        self.trade_splitter = splitter
        layout.addWidget(splitter, 1)
        return page

    def _build_portfolio_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        top = QHBoxLayout()
        self.account_label = QLabel("Данные счёта не загружены")
        top.addWidget(self.account_label, 1)
        refresh = QPushButton("Обновить")
        refresh.clicked.connect(self._reload_account)
        top.addWidget(refresh)
        layout.addLayout(top)
        self.portfolio_table = PortfolioTable()
        layout.addWidget(self.portfolio_table, 1)
        layout.addWidget(QLabel("Открытые позиции робота"))
        self.positions_table = JournalTable()
        layout.addWidget(self.positions_table, 1)
        return page

    def _build_journal_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        top = QHBoxLayout()
        self.stats_label = QLabel("Сделок нет")
        top.addWidget(self.stats_label, 1)
        clear_button = QPushButton("Обновить из журнала")
        clear_button.clicked.connect(self._reload_journal)
        top.addWidget(clear_button)
        layout.addLayout(top)
        self.journal_table = JournalTable()
        layout.addWidget(self.journal_table, 1)
        return page

    def _build_menu(self) -> None:
        menu = self.menuBar().addMenu("Приложение")
        token_action = QAction("Ввести токен БКС…", self)
        token_action.triggered.connect(self._ask_token)
        menu.addAction(token_action)
        reconnect = QAction("Переподключиться", self)
        reconnect.triggered.connect(self._start_worker)
        menu.addAction(reconnect)
        menu.addSeparator()
        quit_action = QAction("Выход", self)
        quit_action.triggered.connect(self.close)
        menu.addAction(quit_action)

        help_menu = self.menuBar().addMenu("Справка")
        diagnose = QAction("Проверка торговли…", self)
        diagnose.triggered.connect(self._show_diagnostics)
        help_menu.addAction(diagnose)
        log_action = QAction("Журнал обмена с БКС…", self)
        log_action.triggered.connect(self._show_trade_log)
        help_menu.addAction(log_action)

    # --- справка -----------------------------------------------------------
    def _show_diagnostics(self) -> None:
        """Самодиагностика: заявок не отправляет, проверяет доступность методов."""
        self.statusBar().showMessage("Проверяю подключение…")
        rows = self.client.diagnose()
        dialog = QDialog(self)
        dialog.setWindowTitle("Проверка торговли")
        dialog.setMinimumWidth(560)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        for name, ok, detail in rows:
            mark = QLabel("✔" if ok else "✘")
            mark.setStyleSheet(f"color:{theme.UP if ok else theme.DOWN}; font-weight:bold;")
            text = QLabel(detail)
            text.setWordWrap(True)
            line = QHBoxLayout()
            line.addWidget(mark)
            line.addWidget(QLabel(name + ":"))
            line.addWidget(text, 1)
            holder = QWidget()
            holder.setLayout(line)
            form.addRow(holder)
        layout.addLayout(form)
        tail = self.trade_log.tail(12)
        if tail:
            recent = QPlainTextEdit("".join(tail))
            recent.setReadOnly(True)
            recent.setMaximumHeight(160)
            layout.addWidget(QLabel("Последние строки журнала обмена:"))
            layout.addWidget(recent)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(dialog.accept)
        layout.addWidget(buttons)
        dialog.exec_()

    def _show_trade_log(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Журнал обмена с БКС")
        dialog.resize(900, 520)
        layout = QVBoxLayout(dialog)
        path = QLabel(str(self.trade_log.path))
        path.setObjectName("dim")
        layout.addWidget(path)
        view = QPlainTextEdit("".join(self.trade_log.tail(2000)) or "Журнал пуст")
        view.setReadOnly(True)
        layout.addWidget(view)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(dialog.accept)
        layout.addWidget(buttons)
        dialog.exec_()

    # --- подключение -------------------------------------------------------
    def _on_connect_clicked(self) -> None:
        if not self.client.has_token:
            self._ask_token()
            return
        self._start_worker()

    def _ask_token(self) -> None:
        dialog = TokenDialog("", self)
        if dialog.exec_() != QDialog.Accepted:
            return
        token = dialog.token()
        if not token:
            return
        if not self.settings.risk_agreed:
            RiskDialog(self).exec_()
            self.settings.risk_agreed = True
        self.client.set_refresh_token(token)
        self.settings.refresh_token = token
        save_settings(self.settings)
        self._start_worker()

    def _start_worker(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait(3000)
        if not self.client.has_token:
            self.statusBar().showMessage("Сначала введите токен БКС")
            return
        self.service.restore()
        self._render_journal()
        self.worker = DataWorker(self.service, self.feed, self)
        self.worker.error.connect(self._on_error)
        self.worker.connected.connect(lambda text: self.statusBar().showMessage(text, 6000))
        self.worker.start()
        self.statusBar().showMessage("Подключаюсь к БКС…")

    def _on_error(self, message: str) -> None:
        self.statusBar().showMessage(message, 8000)

    # --- выбор бумаги ------------------------------------------------------
    def _on_ticker_chosen(self, ticker: str, class_code: str) -> None:
        ticker = ticker.upper()
        if (ticker, class_code) == self._current:
            return
        result = self.service.switch_ticker(ticker)
        self._current = (ticker, class_code)
        self.instrument_label.setText(ticker)
        self.price_label.setText("—")
        self.order_form.disarm()
        self.order_form.set_instrument(ticker, self._lot_sizes.get(ticker, 10), 0.0)
        self.order_form.show_hint(result.text)
        self.chart.set_levels(None)
        if self.worker:
            self.worker.set_instrument(ticker, class_code)

    def _on_timeframe(self, timeframe: str) -> None:
        self.settings.timeframe = timeframe
        save_settings(self.settings)
        if self.worker:
            self.worker.set_timeframe(timeframe)

    # --- направление и уровни ---------------------------------------------
    def _on_direction(self, direction: Direction) -> None:
        self._sync_chart_levels()
        chip = "ПРОДАЖА ↓" if direction is Direction.SELL else "ПОКУПКА ↑"
        self.order_form.show_hint(f"Выбрано направление {chip}. Задайте стоп и тейк.")

    def _sync_chart_levels(self) -> None:
        direction = self.order_form.direction
        entry = self.order_form.entry_price()
        if entry <= 0:
            self.chart.set_levels(None)
            return
        self.chart.set_levels(ChartLevels(direction=direction, entry=entry,
                                          stop=self.order_form.stop_price(),
                                          take=self.order_form.take_price(),
                                          ticker=self._current[0]))

    def _plan(self) -> Plan:
        return Plan(direction=self.order_form.direction, ticker=self._current[0],
                    class_code=self._current[1], lots=self.order_form.lot_count(),
                    lot_size=self.order_form.lot_size(),
                    entry_price=self.order_form.entry_price(),
                    stop_price=self.order_form.stop_price(),
                    take_price=self.order_form.take_price(),
                    limit=self.order_form.is_limit(), price=self.order_form.limit_price())

    def _plan_key(self) -> tuple:
        plan = self._plan()
        return (plan.direction, plan.ticker.upper(), plan.lots, plan.lot_size,
                round(plan.entry_price, 4))

    # --- клики по кнопке сделки -------------------------------------------
    def _on_preview(self) -> None:
        plan = self._plan()
        preview, result = self.service.preview(plan)
        if preview is None:
            self.order_form.show_hint(result.text, ok=False)
            self.order_form.show_check("Проверка: заявка не уйдёт", ok=False)
            self.order_form.disarm()
            return
        self._show_preview(preview)
        self.order_form.arm()
        self.order_form.show_hint(preview.hint)
        self.order_form.show_check("Проверка пройдена: жмите кнопку ещё раз", ok=True)
        self._sync_chart_levels()

    def _show_preview(self, preview: OrderPreview) -> None:
        self.order_form.show_hint(
            f"{preview.side_caption} · {preview.quantity} шт · вход {preview.entry_price:g} · "
            f"стоп {preview.stop_price or 0:g} (−{preview.risk_points:g} п.) · "
            f"тейк {preview.take_price or 0:g} (+{preview.reward_points:g} п.)")
        self.chart.set_levels(ChartLevels(direction=preview.direction, entry=preview.entry_price,
                                          stop=preview.stop_price, take=preview.take_price,
                                          ticker=preview.ticker))

    def _on_submit(self) -> None:
        plan = self._plan()
        if not self.service.is_armed(plan):
            self.order_form.disarm()
            self.order_form.show_hint("Параметры изменились — нажмите кнопку ещё раз, "
                                      "чтобы проверить уровни.", ok=False)
            return
        trade, result = self.service.submit(plan, confirmed=True)
        self.order_form.disarm()
        self.order_form.show_check(result.text, ok=result.ok)
        self.order_form.show_hint(result.text, ok=result.ok)
        if trade is not None:
            self._render_journal()
            self._render_positions()
            if trade.status is TradeStatus.REJECTED:
                self.statusBar().showMessage(result.text, 8000)
            else:
                self.statusBar().showMessage(result.text, 6000)

    # --- выход по стопу/тейку ---------------------------------------------
    def _on_exit_signal(self, signal: ExitSignal) -> None:
        """Стоп/тейк сработал: закрываем сами, без диалога — это защита позиции."""
        self.service.close_by_signal(signal)
        self._render_journal()
        self._render_positions()

    # --- обновление вида ---------------------------------------------------
    def _refresh_view(self) -> None:
        snapshot = self.feed.snapshot
        versions = (snapshot.quotes_version, snapshot.candles_version, snapshot.book_version,
                    snapshot.tape_version, snapshot.account_version, snapshot.exits_version)
        if versions[0] != self._last_versions[0]:
            if snapshot.quotes:
                self.watchlist.update_quotes(snapshot.quotes)
                quote = snapshot.quotes.get(snapshot.ticker or self._current[0])
                if quote:
                    self.price_label.setText(f"{quote.price:.2f}")
                    self.price_label.setStyleSheet(
                        f"color:{theme.UP if quote.change >= 0 else theme.DOWN}")
                    self.order_form.set_instrument(snapshot.ticker or self._current[0],
                                                   self._lot_sizes.get(self._current[0], 10),
                                                   quote.price)
                    self._sync_chart_levels()
                    self._render_positions()
        if versions[1] != self._last_versions[1] and snapshot.candles:
            self.chart.set_candles(snapshot.candles)
        if versions[2] != self._last_versions[2] and snapshot.book is not None:
            self.book_widget.set_book(snapshot.book)
        if versions[3] != self._last_versions[3]:
            self.tape_widget.set_trades(snapshot.tape)
        if versions[4] != self._last_versions[4] and snapshot.account is not None:
            self.portfolio_table.render_account(snapshot.account)
            account = snapshot.account
            self.account_label.setText(
                f"Свободно {account.cash_free:,.0f} ₽ · бумаги {account.holdings_value:,.0f} ₽ "
                f"· всего {account.total_value:,.0f} ₽ · обновлено {account.fetched_at or '—'}"
                .replace(",", " "))
        self._last_versions = versions
        if snapshot.exits and snapshot.exits_version != getattr(self, "_last_exits", 0):
            self._last_exits = snapshot.exits_version
            for signal in snapshot.exits:
                self._on_exit_signal(signal)
        self._render_connection(snapshot)

    def _render_connection(self, snapshot) -> None:
        if snapshot.connected:
            accounts = ", ".join(self.service.status.account_names) or "счёт БКС"
            self.connection_label.setText(f"подключён · {accounts}")
            self.connection_label.setStyleSheet(f"color:{theme.UP}")
            self.connect_button.setText("Переподключиться")
        elif snapshot.last_error:
            self.connection_label.setText(snapshot.last_error[:120])
            self.connection_label.setStyleSheet(f"color:{theme.WARN}")
        stream = snapshot.stream or "—"
        if snapshot.stream_degraded:
            stream += " ⚠"
        self.stream_label.setText(f"данные: {stream}")
        self.stream_label.setStyleSheet(
            f"color:{theme.WARN if snapshot.stream_degraded else theme.TEXT_DIM}")

    def _render_journal(self) -> None:
        trades = list(reversed(self.service.trades))[:self._positions_limit]
        prices = {ticker: quote.price for ticker, quote in self.service.last_quotes.items()}
        self.journal_table.render_trades(trades, prices)
        stats = self.service.stats()
        self.stats_label.setText(
            f"Сделок {stats['closed']:.0f} · прибыльных {stats['wins']:.0f} "
            f"· winrate {stats['winrate']:.0f}% · итог {stats['pnl']:+,.0f} ₽ "
            f"({stats['points']:+.2f} п.)".replace(",", " "))

    def _render_positions(self) -> None:
        positions = self.service.positions
        prices = {ticker: quote.price for ticker, quote in self.service.last_quotes.items()}
        self.positions_table.render_trades(
            [trade for trade in positions if not trade.status.is_finished], prices)

    def _reload_journal(self) -> None:
        self.service.restore()
        self._render_journal()

    def _reload_account(self) -> None:
        try:
            account = self.service.refresh_account()
        except Exception as exc:      # noqa: BLE001 — текст ошибки показываем как есть
            QMessageBox.warning(self, "Счёт", str(exc))
            return
        self.portfolio_table.render_account(account)

    # --- закрытие ----------------------------------------------------------
    def closeEvent(self, event) -> None:  # noqa: N802
        self.timer.stop()
        if self.worker is not None:
            self.worker.stop()
            self.worker.wait(3000)
        self.settings.ticker = self._current[0]
        self.settings.timeframe = self.timeframe_combo.currentText()
        self.settings.panels = self.trade_splitter.sizes()
        self.settings.window = [self.width(), self.height()]
        try:
            save_settings(self.settings)
        except OSError:
            pass
        self.journal.close()
        super().closeEvent(event)
