"""Диалог безопасного подключения к BCS Trade API."""

from __future__ import annotations

from PyQt5.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QLabel,
    QLineEdit,
    QMessageBox,
    QRadioButton,
    QVBoxLayout,
    QHBoxLayout,
)


class ConnectDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Подключение к БКС")
        self.setModal(True)
        self.setMinimumWidth(500)
        self.refresh_token = ""
        self.write_access = True

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        title = QLabel("Подключить брокерский счёт")
        title.setStyleSheet("font-size: 18px; font-weight: 700; color: #f2f6fb")
        subtitle = QLabel(
            "Токен передаётся только в BCS Trade API и хранится в памяти до отключения."
        )
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("color: #93a0b2")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        scope_frame = QFrame()
        scope_layout = QVBoxLayout(scope_frame)
        scope_layout.setContentsMargins(12, 10, 12, 10)
        scope_layout.setSpacing(8)
        scope_frame.setStyleSheet(
            "QFrame { background: #171e2a; border: 1px solid #2b3546; border-radius: 7px; }"
        )
        self.trade_radio = QRadioButton("Чтение и торговля  ·  trade-api-write")
        self.read_radio = QRadioButton("Только чтение  ·  trade-api-read")
        self.trade_radio.setChecked(True)
        self.read_radio.toggled.connect(self._set_scope)
        scope_layout.addWidget(self.trade_radio)
        scope_layout.addWidget(self.read_radio)
        layout.addWidget(scope_frame)

        token_label = QLabel("Refresh-токен БКС")
        token_label.setStyleSheet("font-weight: 600; color: #cad3df")
        layout.addWidget(token_label)
        token_row = QHBoxLayout()
        self.token_edit = QLineEdit()
        self.token_edit.setEchoMode(QLineEdit.Password)
        self.token_edit.setPlaceholderText(
            "Вставьте полный токен из личного кабинета БКС"
        )
        self.token_edit.setMinimumHeight(38)
        self.show_token = QCheckBox("Показать")
        self.show_token.toggled.connect(self._toggle_visibility)
        token_row.addWidget(self.token_edit, 1)
        token_row.addWidget(self.show_token)
        layout.addLayout(token_row)

        caution = QLabel(
            "Токен не записывается в настройки и журнал. Не вставляйте в это окно пароль от личного кабинета. "
            "Для реального счёта заявки исполняются брокером, а рыночная цена может отличаться от ожидаемой."
        )
        caution.setWordWrap(True)
        caution.setStyleSheet(
            "background: #20242d; border-left: 3px solid #e5a94e; padding: 10px; color: #d0c5ad"
        )
        layout.addWidget(caution)

        self.ack = QCheckBox(
            "Понимаю: это реальный счёт, за отправленные заявки отвечаю я."
        )
        layout.addWidget(self.ack)

        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.connect_button = buttons.addButton(
            "Проверить подключение", QDialogButtonBox.AcceptRole
        )
        self.connect_button.setObjectName("PrimaryButton")
        buttons.rejected.connect(self.reject)
        self.connect_button.clicked.connect(self._accept_if_valid)
        layout.addWidget(buttons)
        self.token_edit.setFocus()

    def _toggle_visibility(self, visible: bool) -> None:
        self.token_edit.setEchoMode(QLineEdit.Normal if visible else QLineEdit.Password)

    def _set_scope(self, read_only: bool) -> None:
        self.write_access = not read_only
        if read_only:
            self.ack.setText(
                "Понимаю, что подключаю реальный счёт только для чтения; торговые заявки будут отключены."
            )
        else:
            self.ack.setText(
                "Понимаю, что подключаю реальный счёт и сам отвечаю за каждую отправленную заявку."
            )

    def _accept_if_valid(self) -> None:
        token = self.token_edit.text().strip()
        if not token:
            QMessageBox.warning(
                self, "Нужен токен", "Вставьте полный refresh-токен БКС."
            )
            return
        if any(marker in token for marker in ("•", "*", "…", "...")):
            QMessageBox.warning(
                self,
                "Токен выглядит замаскированным",
                "Скопируйте полный токен в личном кабинете БКС, а не его маску.",
            )
            return
        if not self.ack.isChecked():
            QMessageBox.warning(
                self,
                "Подтвердите предупреждение",
                "Чтобы подключиться, подтвердите понимание режима счёта.",
            )
            return
        self.refresh_token = token
        self.accept()
