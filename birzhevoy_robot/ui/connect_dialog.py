"""Диалог подключения к счёту БКС и предупреждение о рисках."""

from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from .. import config


RISK_TEXT = """<b>Вы подключаетесь к реальному брокерскому счёту БКС.</b>
<p>Заявки, отправленные из этого приложения, попадают на Московскую биржу и
исполняются с реальными деньгами. Отменить уже исполненную сделку нельзя.</p>
<ul>
<li>Робот выставляет заявки по вашей команде (кнопки «Купить» / «Продать»),
    а также закрывает позицию по стоп-лоссу / тейк-профиту, если вы их указали.</li>
<li>Стоп-лосс и тейк-профит контролируются программой на вашем компьютере:
    при закрытом приложении или обрыве связи они не сработают.</li>
<li>Стоимость акций меняется, возможны убытки больше ожидаемых
    (в том числе при торговле с плечом и по рыночным заявкам).</li>
<li>Ответственность за выставленные через API заявки лежит на владельце счёта.</li>
</ul>
<p>Ниже — краткая инструкция по получению токена. Токен нигде не передаётся
третьим лицам, кроме серверов БКС.</p>"""

TOKEN_HELP = """<b>Где взять токен (2 минуты):</b>
<ol>
<li>Войдите в <b>«БКС Мир инвестиций»</b> на сайте, раздел «Профиль».</li>
<li>Выберите свой брокерский счёт → <b>«Токены API»</b> → «Выпустить токен».</li>
<li>Тип токена: <b>«для торговли и чтения данных»</b> (trade-api-write).</li>
<li>Скопируйте токен и вставьте его в поле ниже. Он показывается один раз.</li>
</ol>"""


class RiskDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Перед началом торговли")
        self.setMinimumWidth(620)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)

        title = QLabel("Соглашение о рисках")
        title.setObjectName("PageTitle")
        layout.addWidget(title)

        body = QLabel(RISK_TEXT)
        body.setWordWrap(True)
        body.setTextFormat(Qt.RichText)
        layout.addWidget(body)

        self.accept_risks = QCheckBox(
            "Я понимаю риски и принимаю их. Торгую на реальном счёте осознанно."
        )
        layout.addWidget(self.accept_risks)

        buttons = QDialogButtonBox()
        self.ok_button = buttons.addButton("Согласен, продолжить", QDialogButtonBox.AcceptRole)
        self.ok_button.setObjectName("Primary")
        self.ok_button.setEnabled(False)
        cancel = buttons.addButton("Выйти", QDialogButtonBox.RejectRole)
        self.accept_risks.toggled.connect(self.ok_button.setEnabled)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._cancel = cancel

    def reject(self) -> None:
        # Закрытие окна = отказ от работы с реальным счётом
        self.done(QDialog.Rejected)


class ConnectDialog(QDialog):
    """Подключение к счёту: вставка refresh-токена и проверка доступа."""

    def __init__(self, settings, parent=None, test_func=None):
        super().__init__(parent)
        self.settings = settings
        self.test_func = test_func
        self.connected_info: str = ""
        self.setWindowTitle("Подключение к счёту БКС")
        self.setMinimumWidth(660)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)

        title = QLabel("Подключение к реальному счёту БКС")
        title.setObjectName("PageTitle")
        layout.addWidget(title)

        help_label = QLabel(TOKEN_HELP)
        help_label.setWordWrap(True)
        help_label.setTextFormat(Qt.RichText)
        layout.addWidget(help_label)

        form_card = QFrame()
        form_card.setObjectName("Card")
        form = QFormLayout(form_card)
        form.setContentsMargins(16, 14, 16, 14)
        form.setSpacing(10)

        token_row = QWidget()
        token_layout = QHBoxLayout(token_row)
        token_layout.setContentsMargins(0, 0, 0, 0)
        self.token_edit = QLineEdit()
        self.token_edit.setEchoMode(QLineEdit.Password)
        self.token_edit.setPlaceholderText("вставьте refresh-токен из личного кабинета БКС")
        self.show_button = QPushButton("Показать")
        self.show_button.setCheckable(True)
        self.show_button.toggled.connect(self._toggle_echo)
        token_layout.addWidget(self.token_edit, 1)
        token_layout.addWidget(self.show_button)
        form.addRow("Refresh-токен", token_row)

        self.scope_combo = QComboBox()
        self.scope_combo.addItem("Торговля и чтение (trade-api-write)", config.BCS_CLIENT_ID_WRITE)
        self.scope_combo.addItem("Только чтение (trade-api-read)", config.BCS_CLIENT_ID_READ)
        form.addRow("Права токена", self.scope_combo)

        self.remember_check = QCheckBox("Запомнить токен на этом компьютере (файл 0600)")
        form.addRow("", self.remember_check)

        layout.addWidget(form_card)

        self.risk_check = QCheckBox(
            "Подтверждаю: понимаю риски торговли на реальном счёте и согласен(на) с ними."
        )
        layout.addWidget(self.risk_check)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        self.status_label.setObjectName("Muted")
        layout.addWidget(self.status_label)

        buttons = QDialogButtonBox()
        self.connect_button = buttons.addButton("Проверить и подключиться", QDialogButtonBox.ActionRole)
        self.connect_button.setObjectName("Primary")
        cancel = buttons.addButton("Отмена", QDialogButtonBox.RejectRole)
        self.connect_button.clicked.connect(self._on_connect)
        cancel.clicked.connect(self.reject)
        layout.addWidget(buttons)

        self._prefill()

    def _prefill(self) -> None:
        token = self.settings.load_token()
        if token:
            self.token_edit.setText(token)
        self.remember_check.setChecked(bool(self.settings.get("rememberToken", False)))
        idx = self.scope_combo.findData(self.settings.get("clientId") or config.BCS_CLIENT_ID_WRITE)
        if idx >= 0:
            self.scope_combo.setCurrentIndex(idx)
        self.risk_check.setChecked(False)

    def _toggle_echo(self, visible: bool) -> None:
        self.token_edit.setEchoMode(QLineEdit.Normal if visible else QLineEdit.Password)
        self.show_button.setText("Скрыть" if visible else "Показать")

    def values(self) -> tuple[str, str, bool]:
        return (
            self.token_edit.text().strip(),
            self.scope_combo.currentData(),
            self.remember_check.isChecked(),
        )

    def _on_connect(self) -> None:
        token, _scope, _remember = self.values()
        if not token:
            self._error("Вставьте refresh-токен из личного кабинета БКС.")
            return
        if not self.risk_check.isChecked():
            self._error("Для продолжения подтвердите согласие с рисками.")
            return
        self.connect_button.setEnabled(False)
        self.connect_button.setText("Проверяю токен…")
        self.status_label.setText("Соединяюсь с BCS Trade API…")
        if self.test_func is None:
            self.accept()
            return
        try:
            message = self.test_func(token, self.scope_combo.currentData())
        except Exception as exc:  # noqa: BLE001 — текст ошибки показываем пользователю
            self.connect_button.setEnabled(True)
            self.connect_button.setText("Проверить и подключиться")
            self.connect_button.setObjectName("Primary")
            self._error(str(exc))
            return
        self.connected_info = message
        self.accept()

    def _error(self, text: str) -> None:
        self.status_label.setText(f"<span style='color:#f6465d'>{text}</span>")
        self.status_label.setTextFormat(Qt.RichText)
        QMessageBox.warning(self, "Не удалось подключиться", text)
