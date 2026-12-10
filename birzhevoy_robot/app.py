"""Точка входа приложения: настройка Qt, тема, главное окно."""

from __future__ import annotations

import os
import sys

from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import QApplication, QMessageBox

from . import config
from .storage import Settings, TradeLog, _atomic_write
from .theme import apply_theme
from .ui.main_window import MainWindow


def _prepare_data_dir() -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)


def _first_run_notice() -> bool:
    """Экран рисков при первом запуске. Возвращает False, если пользователь отказался."""
    flag = config.DATA_DIR / "risks_accepted"
    if flag.exists():
        return True
    from .ui.connect_dialog import RiskDialog

    dialog = RiskDialog()
    if dialog.exec_() != RiskDialog.Accepted:
        return False
    _atomic_write(flag, "accepted\n", mode=0o600)
    return True


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    args = argv[1:]
    if "--version" in args:
        print(f"{config.APP_NAME} {config.APP_VERSION}")
        return 0

    _prepare_data_dir()

    # Используем X11/XWayland напрямую; offscreen — для проверки без дисплея.
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(argv)
    app.setApplicationName(config.APP_NAME)
    app.setApplicationVersion(config.APP_VERSION)
    app.setOrganizationName("BirzhevoyRobot")
    icon_path = Path(__file__).resolve().parents[1] / "assets" / "icon-256.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    apply_theme(app)

    settings = Settings()
    if not settings.get("risksAccepted", False):
        if not _first_run_notice():
            return 0
        settings.set("risksAccepted", True)
        settings.save()

    try:
        log = TradeLog()
    except Exception as exc:  # БД необязательна для запуска
        QMessageBox.warning(None, "Журнал", f"Не удалось открыть журнал: {exc}")
        log = TradeLog(config.DATA_DIR / "birzhevoy_tmp.sqlite3")

    window = MainWindow(settings, log)
    window.show()
    return app.exec_()
