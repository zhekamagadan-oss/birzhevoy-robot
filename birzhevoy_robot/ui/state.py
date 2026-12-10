"""Общий контекст приложения: общие объекты для всех экранов.

Хранит ссылки на хранилище, клиент БКС, Android-связь, настройки журнала и
состояние автоматизации. Не содержит GUI-кода.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .. import config
from ..db import Storage
from ..bcs import BcsClient
from ..android_link import AndroidLink
from ..market import MarketDataHub
from ..logbook import LogSettings


@dataclass
class AppContext:
    storage: Storage
    bcs: BcsClient
    android: AndroidLink
    market: MarketDataHub
    log_settings: LogSettings = field(default_factory=LogSettings)
    automation: str = "Только сигналы"   # из config.AUTOMATION_STATES
    live_account_open: bool = False      # реальный счёт закрыт по умолчанию (ТЗ 2.3)
    last_update_label: str = "—"

    @property
    def mode_label(self) -> str:
        if self.automation == "Реальный счёт" and self.live_account_open:
            return "TRADING (live)"
        if self.automation == "Paper trading":
            return "PAPER"
        return "READ-ONLY / SIGNALS"
