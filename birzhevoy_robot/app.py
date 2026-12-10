"""Точка входа приложения: настройки, окно, цикл событий."""

from __future__ import annotations

import sys

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication

from . import config, theme
from .storage import load_settings
from .ui import MainWindow


def main(argv: list[str] | None = None) -> int:
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(config.APP_NAME)
    app.setApplicationVersion(config.APP_VERSION)
    app.setFont(theme.app_font(10))
    app.setStyleSheet(theme.STYLESHEET)
    window = MainWindow(load_settings())
    window.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
