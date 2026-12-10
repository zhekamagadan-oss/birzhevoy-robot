"""Запуск настольного приложения."""

from __future__ import annotations

import sys

from PyQt5.QtWidgets import QApplication

from .theme import APP_QSS
from .ui.main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Биржевой робот")
    app.setOrganizationName("Биржевой робот")
    app.setStyle("Fusion")
    app.setStyleSheet(APP_QSS)
    window = MainWindow()
    window.show()
    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(main())
