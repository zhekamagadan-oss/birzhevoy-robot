"""Главное окно нативного приложения «Биржевой робот» (Tkinter, тёмная тема).

Шапка: название, индикатор режима (read-only/trading), московское время биржи,
состояние соединения и кнопка подключения БКС. Боковая навигация: Рабочее место,
Автоматические стратегии, Отчёты, Библиотека знаний, Связь с Android,
Обновления приложения, Настройки. Внизу — статус-бар с режимом/соединением/обновлением.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from datetime import datetime, timezone, timedelta
from pathlib import Path

from .. import config
from ..ui import theme as T
from ..ui import state as st
from ..ui.workplace import WorkplaceView
from ..ui.strategies import StrategiesView
from ..ui.reports import ReportsView
from ..ui.knowledge import KnowledgeView
from ..ui.android import AndroidView
from ..ui.updates import UpdatesView
from ..ui.settings import SettingsView
from ..ui.connect import ConnectDialog


class App(tk.Tk):
    SECTIONS = [
        ("Рабочее место", WorkplaceView),
        ("Автоматические стратегии", StrategiesView),
        ("Отчёты", ReportsView),
        ("Библиотека знаний", KnowledgeView),
        ("Связь с Android", AndroidView),
        ("Обновления приложения", UpdatesView),
        ("Настройки", SettingsView),
    ]

    def __init__(self):
        super().__init__()
        self.title(f"{config.APP_NAME} — {config.APP_VERSION}")
        self.geometry("1320x860")
        T.apply_theme(self)

        from ..db import get_storage
        from ..bcs import BcsClient
        from ..android_link import AndroidLink
        from ..market import MarketDataHub
        from ..logbook import LogSettings
        self.ctx = st.AppContext(
            storage=get_storage(), bcs=BcsClient(), android=AndroidLink(),
            market=MarketDataHub(), log_settings=LogSettings())

        self.nav_buttons: dict[str, tk.Button] = {}
        self._current = None
        self._build_header()
        self._build_body()
        self._build_statusbar()
        self._show(WorkplaceView)
        self._tick_clock()

    # ---------------- шапка ----------------
    def _build_header(self):
        hdr = tk.Frame(self, bg=T.BG_HEADER, height=54)
        hdr.pack(fill="x", side="top")
        hdr.pack_propagate(False)

        tk.Label(hdr, text="◧ " + config.APP_NAME, bg=T.BG_HEADER,
                 fg=T.TEXT, font=("DejaVu Sans", 14, "bold")).pack(side="left", padx=16)

        self.mode_pill = tk.Label(hdr, text=self.ctx.mode_label, bg=T.GREEN, fg="#06281c",
                                  font=("DejaVu Sans", 10, "bold"), padx=12, pady=4)
        self.mode_pill.pack(side="left", padx=10)

        self.clock_lbl = tk.Label(hdr, text="--:--:-- MSK", bg=T.BG_HEADER, fg=T.TEXT_MUTED,
                                  font=("DejaVu Sans", 11))
        self.clock_lbl.pack(side="left", padx=14)

        tk.Label(hdr, text=f"{config.BROKER_NAME} · {config.MARKET_NAME} · {config.DEFAULT_BOARD}",
                 bg=T.BG_HEADER, fg=T.TEXT_MUTED, font=("DejaVu Sans", 9)).pack(side="left", padx=8)

        # подключение БКС
        self.conn_btn = tk.Button(hdr, text="Подключить БКС", bg=T.BG_PANEL, fg=T.TEXT,
                                  font=("DejaVu Sans", 10, "bold"), relief="flat",
                                  padx=14, pady=6, command=self._open_connect)
        self.conn_btn.pack(side="right", padx=14)
        self.conn_state = tk.Label(hdr, text="БКС: не подключён", bg=T.BG_HEADER, fg=T.RED,
                                   font=("DejaVu Sans", 9, "bold"))
        self.conn_state.pack(side="right", padx=4)

    # ---------------- тело: боковая навигация + контент ----------------
    def _build_body(self):
        body = tk.PanedWindow(self, orient="horizontal", bg=T.BG, bd=0, sashwidth=0)
        body.pack(fill="both", expand=True, side="top")

        sidebar = tk.Frame(body, bg=T.BG_SIDEBAR, width=232)
        sidebar.pack_propagate(False)
        tk.Label(sidebar, text="НАВИГАЦИЯ", bg=T.BG_SIDEBAR, fg=T.TEXT_MUTED,
                 font=("DejaVu Sans", 9, "bold"), anchor="w").pack(fill="x", padx=16, pady=(14, 6))
        for name, _ in self.SECTIONS:
            b = tk.Button(sidebar, text=name, bg=T.BG_SIDEBAR, fg=T.TEXT_MUTED, anchor="w",
                          relief="flat", padx=16, pady=11, font=("DejaVu Sans", 10, "bold"),
                          command=lambda n=name: self._show_by_name(n))
            b.pack(fill="x")
            self.nav_buttons[name] = b

        body.add(sidebar, width=232)
        self.content = tk.Frame(body, bg=T.BG)
        body.add(self.content, stretch="always")

    # ---------------- статус-бар ----------------
    def _build_statusbar(self):
        self.status = tk.Label(self, text="", bg=T.BG_HEADER, fg=T.TEXT_MUTED,
                               anchor="w", padx=12, pady=5, font=("DejaVu Sans", 9))
        self.status.pack(fill="x", side="bottom")

    # ---------------- логика ----------------
    def _show_by_name(self, name):
        for n, v in self.SECTIONS:
            if n == name:
                self._show(v)
                break

    def _show(self, view_cls):
        for b in self.nav_buttons.values():
            b.config(bg=T.BG_SIDEBAR, fg=T.TEXT_MUTED)
        # подсветка активной кнопки
        for name, v in self.SECTIONS:
            if v is view_cls:
                self.nav_buttons[name].config(bg=T.SELECTED, fg=T.TEXT)
        if self._current is not None:
            self._current.destroy()
        self._current = view_cls(self.content, self.ctx)
        self._current.pack(fill="both", expand=True)
        self._refresh_statusbar()

    def _open_connect(self):
        ConnectDialog(self, self.ctx, on_connected=self._refresh_statusbar)

    def _refresh_statusbar(self):
        mode = self.ctx.mode_label
        ok = self.ctx.bcs.connected
        self.conn_state.config(text="БКС: подключён" if ok else "БКС: не подключён",
                               fg=T.GREEN if ok else T.RED)
        self.conn_btn.config(text="Отключить БКС" if ok else "Подключить БКС",
                             command=self._disconnect if ok else self._open_connect)
        self.mode_pill.config(text=mode, bg=T.GREEN if "READ" in mode else T.RED)
        self.status.config(text=f"Режим: {mode}   |   {config.APP_VERSION}   |   "
                                f"Обновление: {self.ctx.last_update_label or '—'}")

    def _disconnect(self):
        self.ctx.bcs.clear_secrets()
        self._refresh_statusbar()

    def _tick_clock(self):
        msk = datetime.now(timezone.utc) + timedelta(hours=3)
        self.clock_lbl.config(text=msk.strftime("%H:%M:%S") + " MSK")
        self.after(1000, self._tick_clock)

    def destroy(self):
        try:
            self.ctx.bcs.clear_secrets()
        except Exception:
            pass
        super().destroy()


def main():
    App().mainloop()


if __name__ == "__main__":
    main()
