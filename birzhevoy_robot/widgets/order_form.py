"""Форма заявки: сторона, лоты, стоп и тейк, проверка перед отправкой.

Форма ничего не отправляет сама: она собирает `Plan` и сообщает о двух кликах.
Все проверки — в сервисе; форма только показывает его ответ. Ни одно поле
не может обрезаться: минимальная ширина рассчитана на самый узкий вариант окна.
"""

from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (QComboBox, QDoubleSpinBox, QFormLayout, QFrame, QGroupBox,
                             QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
                             QSpinBox, QVBoxLayout, QWidget)

from .. import theme
from ..core import Direction


class DirectionChip(QLabel):
    """Чип направления: «ПОКУПКА» зелёный, «ПРОДАЖА» красный."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(42)
        self.set_direction(Direction.BUY)

    def set_direction(self, direction: Direction) -> None:
        sell = direction is Direction.SELL
        self.setText("ПРОДАЖА" if sell else "ПОКУПКА")
        background = theme.CHIP_SELL_BG if sell else theme.CHIP_BUY_BG
        color = theme.DOWN if sell else theme.UP
        self.setStyleSheet(f"background:{background}; color:{color}; border-radius:8px;"
                           f"font-size:16px; font-weight:bold; letter-spacing:2px;")


class OrderForm(QWidget):
    """Панель заявки. Две кнопки: «купить» и «продать» задают сторону явно."""

    preview_requested = pyqtSignal()
    submit_requested = pyqtSignal()
    direction_changed = pyqtSignal(object)      # Direction
    levels_changed = pyqtSignal()

    MIN_WIDTH = 268

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._direction = Direction.BUY
        self._ticker = ""
        self._lot_size = 10
        self._price = 0.0
        self._armed = False

        self.setMinimumWidth(self.MIN_WIDTH)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.chip = DirectionChip()
        layout.addWidget(self.chip)

        buttons = QHBoxLayout()
        self.buy_button = QPushButton("Купить")
        self.sell_button = QPushButton("Продать")
        self.buy_button.setMinimumHeight(32)
        self.sell_button.setMinimumHeight(32)
        self.buy_button.clicked.connect(lambda: self.set_direction(Direction.BUY))
        self.sell_button.clicked.connect(lambda: self.set_direction(Direction.SELL))
        buttons.addWidget(self.buy_button)
        buttons.addWidget(self.sell_button)
        layout.addLayout(buttons)

        # поля прокручиваются: на низком окне форма не обрезается, а листается
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setMinimumHeight(120)
        fields = QWidget()
        scroll.setWidget(fields)
        fields_layout = QVBoxLayout(fields)
        fields_layout.setContentsMargins(0, 0, 0, 0)

        box = QGroupBox("Заявка")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignLeft)
        form.setFormAlignment(Qt.AlignTop)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(7)

        self.ticker_label = QLabel("—")
        self.ticker_label.setFont(theme.mono(11, bold=True))
        form.addRow("Бумага", self.ticker_label)

        self.lots_spin = QSpinBox()
        self.lots_spin.setRange(1, 100000)
        self.lots_spin.setValue(1)
        self.lots_spin.setSuffix(" лот")
        self.lots_spin.valueChanged.connect(self._on_lots)
        form.addRow("Лоты", self.lots_spin)

        self.quantity_label = QLabel("0 шт")
        self.quantity_label.setObjectName("dim")
        form.addRow("Количество", self.quantity_label)

        self.entry_label = QLabel("—")
        self.entry_label.setFont(theme.mono(10))
        form.addRow("Вход", self.entry_label)

        self.stop_spin = QDoubleSpinBox()
        self.stop_spin.setRange(0.0, 1_000_000.0)
        self.stop_spin.setDecimals(2)
        self.stop_spin.setSingleStep(0.01)
        self.stop_spin.setSpecialValueText("без стопа")
        self.stop_spin.valueChanged.connect(self._on_levels)
        form.addRow("Стоп", self.stop_spin)

        self.take_spin = QDoubleSpinBox()
        self.take_spin.setRange(0.0, 1_000_000.0)
        self.take_spin.setDecimals(2)
        self.take_spin.setSingleStep(0.01)
        self.take_spin.setSpecialValueText("без тейка")
        self.take_spin.valueChanged.connect(self._on_levels)
        form.addRow("Тейк", self.take_spin)

        self.risk_label = QLabel("—")
        self.risk_label.setObjectName("dim")
        self.risk_label.setWordWrap(True)
        form.addRow("Риск", self.risk_label)

        self.limit_combo = QComboBox()
        self.limit_combo.addItem("Рыночная", False)
        self.limit_combo.addItem("Лимитная", True)
        self.limit_combo.currentIndexChanged.connect(self._on_limit_mode)
        form.addRow("Тип", self.limit_combo)

        self.price_spin = QDoubleSpinBox()
        self.price_spin.setRange(0.0, 1_000_000.0)
        self.price_spin.setDecimals(2)
        self.price_spin.setValue(0.0)
        self.price_spin.setSpecialValueText("по рынку")
        self.price_spin.valueChanged.connect(self._on_levels)
        form.addRow("Цена", self.price_spin)
        for field in (self.lots_spin, self.stop_spin, self.take_spin, self.price_spin,
                      self.limit_combo):
            field.setMinimumWidth(102)
        fields_layout.addWidget(box)
        layout.addWidget(scroll, 1)

        self.deal_button = QPushButton("Проверить и отправить")
        self.deal_button.setMinimumHeight(40)
        self.deal_button.setStyleSheet(
            f"background:{theme.PANEL_ALT}; border:1px solid {theme.ACCENT};"
            f"font-size:14px; font-weight:bold;")
        self.deal_button.clicked.connect(self._on_deal_clicked)
        layout.addWidget(self.deal_button)

        self.hint_label = QLabel("Выберите бумагу и задайте стоп и тейк.")
        self.hint_label.setWordWrap(True)
        self.hint_label.setObjectName("dim")
        self.hint_label.setMinimumHeight(20)
        self.hint_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        layout.addWidget(self.hint_label)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet(f"color:{theme.BORDER}")
        layout.addWidget(line)

        self.check_label = QLabel("Проверка: —")
        self.check_label.setWordWrap(True)
        self.check_label.setMinimumHeight(20)
        layout.addWidget(self.check_label)
        layout.addStretch(0)

        self.set_direction(Direction.BUY)

    # --- состояние ---------------------------------------------------------
    @property
    def direction(self) -> Direction:
        return self._direction

    def set_direction(self, direction: Direction) -> None:
        """Сторона задаётся кнопкой, а не подразумевается. Уровни переставляются."""
        self._direction = direction
        self.chip.set_direction(direction)
        sell = direction is Direction.SELL
        self.buy_button.setStyleSheet("" if sell else f"border-color:{theme.UP};color:{theme.UP}")
        self.sell_button.setStyleSheet("" if not sell else f"border-color:{theme.DOWN};color:{theme.DOWN}")
        self.deal_button.setText("ПРОДАТЬ · проверить" if sell else "КУПИТЬ · проверить")
        self._retarget_levels()
        self.disarm()
        self.direction_changed.emit(direction)
        self.levels_changed.emit()

    def set_instrument(self, ticker: str, lot_size: int, price: float) -> None:
        self._ticker = ticker.upper()
        self._lot_size = max(int(lot_size or 1), 1)
        self.set_price(price)
        self.ticker_label.setText(f"{self._ticker} · {self._lot_size} шт/лот")
        self.disarm()
        self._on_lots()

    def set_price(self, price: float) -> None:
        """Новая котировка. Уже заданные стоп и тейк не переписываются."""
        self._price = float(price or 0.0)
        self.entry_label.setText(f"{self._price:g}" if self._price else "—")
        if not self.stop_spin.value() and not self.take_spin.value():
            self._retarget_levels()
        else:
            self._on_levels()

    def _retarget_levels(self) -> None:
        """Стоп и тейк по умолчанию — с правильной стороны от входа."""
        if self._price <= 0:
            return
        step = max(self._price * 0.01, 0.01)
        sell = self._direction is Direction.SELL
        self.stop_spin.blockSignals(True)
        self.take_spin.blockSignals(True)
        self.stop_spin.setValue(round(self._price + step * (2 if sell else -2), 2))
        self.take_spin.setValue(round(self._price + step * (-4 if sell else 4), 2))
        self.stop_spin.blockSignals(False)
        self.take_spin.blockSignals(False)
        self._on_levels()

    def _on_limit_mode(self) -> None:
        limit = bool(self.limit_combo.currentData())
        self.price_spin.setEnabled(limit)
        if limit and self.price_spin.value() <= 0:
            self.price_spin.setValue(self._price or 0.01)
        self.disarm()

    def _on_lots(self) -> None:
        self.quantity_label.setText(f"{self.lots_spin.value() * self._lot_size} шт")
        self.disarm()
        self.levels_changed.emit()

    def _on_levels(self) -> None:
        entry = self.price_spin.value() if bool(self.limit_combo.currentData()) else self._price
        risk = abs(entry - self.stop_spin.value()) if entry and self.stop_spin.value() else 0.0
        reward = abs(self.take_spin.value() - entry) if entry and self.take_spin.value() else 0.0
        quantity = self.lots_spin.value() * self._lot_size
        if risk or reward:
            self.risk_label.setText(
                f"риск {risk:g} п. = {risk * quantity:,.0f} ₽ · цель {reward:g} п.".replace(",", " "))
        else:
            self.risk_label.setText("уровни не заданы")
        self.disarm()
        self.levels_changed.emit()

    # --- клики -------------------------------------------------------------
    @property
    def armed(self) -> bool:
        return self._armed

    def arm(self) -> None:
        """Первый клик принят сервисом: кнопка ждёт второго нажатия."""
        self._armed = True
        self.deal_button.setText("Подтвердить отправку" if self._direction is Direction.BUY
                                 else "Подтвердить продажу")
        self.deal_button.setStyleSheet(
            f"background:{theme.CHIP_BUY_BG if self._direction is Direction.BUY else theme.CHIP_SELL_BG};"
            f"border:1px solid {theme.ACCENT}; font-size:14px; font-weight:bold;")

    def disarm(self) -> None:
        self._armed = False
        sell = self._direction is Direction.SELL
        self.deal_button.setText("ПРОДАТЬ · проверить" if sell else "КУПИТЬ · проверить")
        self.deal_button.setStyleSheet(
            f"background:{theme.PANEL_ALT}; border:1px solid {theme.ACCENT};"
            f"font-size:14px; font-weight:bold;")

    def _on_deal_clicked(self) -> None:
        if self._armed:
            self.submit_requested.emit()
        else:
            self.preview_requested.emit()

    # --- данные для сервиса ------------------------------------------------
    def lot_count(self) -> int:
        return self.lots_spin.value()

    def lot_size(self) -> int:
        return self._lot_size

    def entry_price(self) -> float:
        if bool(self.limit_combo.currentData()) and self.price_spin.value() > 0:
            return self.price_spin.value()
        return self._price

    def stop_price(self) -> Optional[float]:
        value = self.stop_spin.value()
        return value or None

    def take_price(self) -> Optional[float]:
        value = self.take_spin.value()
        return value or None

    def is_limit(self) -> bool:
        return bool(self.limit_combo.currentData())

    def limit_price(self) -> Optional[float]:
        return self.price_spin.value() if self.is_limit() else None

    def show_hint(self, text: str, *, ok: bool = True) -> None:
        self.hint_label.setText(text)
        self.hint_label.setStyleSheet(f"color:{theme.TEXT if ok else theme.WARN}")

    def show_check(self, text: str, *, ok: bool = True) -> None:
        self.check_label.setText(text)
        self.check_label.setStyleSheet(f"color:{theme.UP if ok else theme.WARN}")
