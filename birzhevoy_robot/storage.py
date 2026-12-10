"""Настройки на диске: токен, список бумаг, таймфрейм, размеры панелей.

Запись атомарная: сначала временный файл, затем замена. Так настройки не теряются,
если приложение закрыли в момент сохранения (SPEC §5).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import config


@dataclass
class Settings:
    refresh_token: str = ""
    remember_token: bool = True
    watchlist: list[list[str]] = field(
        default_factory=lambda: [[t, n, c] for t, n, c in config.DEFAULT_WATCHLIST])
    timeframe: str = config.DEFAULT_TIMEFRAME
    ticker: str = config.DEFAULT_TICKER
    panels: list[int] = field(default_factory=lambda: [210, 470, 360])
    window: list[int] = field(default_factory=lambda: [1280, 800])
    risk_agreed: bool = False

    # --- сериализация ------------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        data = {
            "watchlist": self.watchlist,
            "timeframe": self.timeframe,
            "ticker": self.ticker,
            "panels": self.panels,
            "window": self.window,
            "remember_token": self.remember_token,
            "risk_agreed": self.risk_agreed,
        }
        if self.remember_token:
            data["refresh_token"] = self.refresh_token
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Settings":
        settings = cls()
        if not isinstance(data, dict):
            return settings
        settings.refresh_token = str(data.get("refresh_token") or "")
        settings.remember_token = bool(data.get("remember_token", True))
        watchlist = data.get("watchlist")
        if isinstance(watchlist, list):
            rows = []
            for item in watchlist:
                if isinstance(item, (list, tuple)) and len(item) >= 2:
                    rows.append([str(item[0]), str(item[1]), str(item[2] if len(item) > 2 else "TQBR")])
            if rows:
                settings.watchlist = rows
        if data.get("timeframe") in config.TIMEFRAMES:
            settings.timeframe = str(data["timeframe"])
        if data.get("ticker"):
            settings.ticker = str(data["ticker"]).upper()
        for name in ("panels", "window"):
            value = data.get(name)
            if isinstance(value, list) and len(value) == 3 and all(isinstance(v, int) for v in value):
                setattr(settings, name, value)
        settings.risk_agreed = bool(data.get("risk_agreed", False))
        return settings


def load_settings(path: Path | None = None) -> Settings:
    path = path or config.SETTINGS_FILE
    settings = _read(path)
    token = os.environ.get("BIRZHEVOY_TOKEN", "").strip()
    if token:                     # токен можно передать окружением, не сохраняя на диск
        settings.refresh_token = token
    return settings


def _read(path: Path) -> Settings:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return Settings.from_dict(json.load(handle))
    except (OSError, ValueError):
        return Settings()


def save_settings(settings: Settings, path: Path | None = None) -> None:
    path = Path(path or config.SETTINGS_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(settings.to_dict(), handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
