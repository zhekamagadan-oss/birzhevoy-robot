"""Точка входа приложения: настройки, окно, цикл событий."""

from __future__ import annotations

import os
import sys
import time

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication

from . import config, theme
from .storage import load_settings
from .ui import MainWindow


def _demo_client(directory: str) -> None:
    """Демо-режим: свой каталог данных и свой мок, чтобы не трогать настоящий журнал."""
    import subprocess
    from pathlib import Path
    from . import config

    root = Path(__file__).resolve().parents[1]
    Path(directory).mkdir(parents=True, exist_ok=True)
    port = int(os.environ.get("BIRZHEVOY_DEMO_PORT", "8097"))
    os.environ["BIRZHEVOY_HOME"] = directory
    os.environ["BIRZHEVOY_DISABLE_WS"] = "1"
    already = False
    try:
        import urllib.request
        urllib.request.urlopen(f"http://127.0.0.1:{port}/mock/stats", timeout=0.5).read()
        already = True
    except Exception:      # noqa: BLE001 — мок просто ещё не поднят
        already = False
    if not already:
        subprocess.Popen([sys.executable, str(root / "tools" / "mock_api.py"),
                          "--port", str(port)], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        time.sleep(0.6)
    config.DEMO_MODE = True
    # адреса переключаем после того, как мок поднят
    config.bind_base(f"http://127.0.0.1:{port}")
    config.DATA_DIR = Path(directory)
    config.SETTINGS_FILE = config.DATA_DIR / "settings.json"
    config.JOURNAL_FILE = config.DATA_DIR / "journal.sqlite3"
    config.TRADE_LOG_FILE = config.DATA_DIR / "trade.log"


def main(argv: list[str] | None = None) -> int:
    demo = "--demo" in (argv if argv is not None else sys.argv[1:])
    if demo:
        from .config import data_dir
        _demo_client(str(data_dir() / "demo"))

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    # свои ключи (--demo) в Qt не передаём: он не должен их разбирать
    app = QApplication([sys.argv[0]])
    app.setApplicationName(config.APP_NAME)
    app.setApplicationVersion(config.APP_VERSION)
    app.setFont(theme.app_font(10))
    app.setStyleSheet(theme.STYLESHEET)
    settings = load_settings()
    if demo:
        settings.refresh_token = settings.refresh_token or "demo"
        settings.risk_agreed = True
    window = MainWindow(settings)
    window.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
