"""Экран «Автоматические стратегии» (ТЗ 2.2 / 5 / Приложение A).

Таблица назначений: тикер, стратегия (3 типа), переключатель ВКЛ/ВЫКЛ, режим
мониторинга. На тикере — одна стратегия; без выбора/включения — «Не торгуется».
Единый конвейер «качество данных → сессия → исполнимость → стратегия → контекст →
риск → поручение» с жёсткими veto; показывается объяснимая причина «почему входа нет».
Все примеры выключены; live-исполнение выключено; реальный счёт закрыт.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk, messagebox
from typing import Optional

from .. import config
from .. import strategies as strat_mod
from ..ui import components as C


class StrategiesView(ttk.Frame):
    def __init__(self, master, ctx, **kwargs):
        super().__init__(master, **kwargs)
        self.ctx = ctx
        self._build()

    def _build(self):
        ttk.Label(self, text="Назначения стратегий по инструментам",
                  font=("TkDefaultFont", 12, "bold")).pack(anchor="w", padx=8, pady=(6, 2))
        C.info_label(self,
            "Одна активная стратегия на тикер. ВКЛ = приоритетный мониторинг, НЕ разрешение на live-ордера. "
            "Реальный счёт закрыт; автоматическая торговля выключена по умолчанию.").pack(anchor="w", padx=8)

        # таблица назначений
        cols = ("ticker", "strategy", "enabled", "monitoring", "pipeline")
        self.tree = ttk.Treeview(self, columns=cols, show="headings", height=14)
        for c, w in zip(cols, (80, 110, 70, 110, 160)):
            self.tree.heading(c, text=c.capitalize())
            self.tree.column(c, width=w)
        self.tree.pack(fill="both", expand=True, padx=8, pady=4)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        # панель управления выбранной бумагой
        ctrl = ttk.Frame(self)
        ctrl.pack(fill="x", padx=8, pady=4)
        ttk.Label(ctrl, text="Стратегия:").pack(side="left")
        self.strat_var = tk.StringVar()
        self.strat_cb = ttk.Combobox(ctrl, textvariable=self.strat_var,
                                     values=config.STRATEGY_TYPES, state="readonly", width=14)
        self.strat_cb.pack(side="left", padx=4)
        self.enabled_var = tk.BooleanVar()
        self.en_chk = ttk.Checkbutton(ctrl, text="ВКЛ", variable=self.enabled_var, command=self._save)
        self.en_chk.pack(side="left", padx=4)
        ttk.Label(ctrl, text="Мониторинг:").pack(side="left", padx=(8, 0))
        self.mon_var = tk.StringVar(value="Фоновый")
        self.mon_cb = ttk.Combobox(ctrl, textvariable=self.mon_var, values=config.MONITORING_MODES,
                                   state="readonly", width=12)
        self.mon_cb.pack(side="left", padx=4)
        ttk.Button(ctrl, text="Сохранить", command=self._save).pack(side="left", padx=8)
        ttk.Button(ctrl, text="Почему нет входа?", command=self._explain).pack(side="left")

        # объяснение конвейера
        self.explain_txt = C.text_dark(self, height=6)
        self.explain_txt.pack(fill="x", padx=8, pady=(2, 8))

        # описания трёх стратегий
        C.section_title(self, "Три выбираемых типа стратегии (параметры не утверждены)").pack(anchor="w", padx=8)
        self._defs_frame = C.ScrollableFrame(self)
        self._defs_frame.pack(fill="both", expand=True, padx=8, pady=4)
        self._build_defs()

    def _build_defs(self):
        for name, d in strat_mod.STRATEGY_DEFS.items():
            f = ttk.LabelFrame(self._defs_frame.inner, text=f"{d.name}  (v{d.version})")
            f.pack(fill="x", padx=4, pady=4)
            ttk.Label(f, text=d.description, wraplength=820, justify="left").pack(anchor="w", padx=6, pady=2)
            ttk.Label(f, text="Параметры: " + ", ".join(f"{k}={v}" for k, v in d.parameters.items()),
                      wraplength=820, justify="left", foreground="#444").pack(anchor="w", padx=6, pady=2)
            ttk.Label(f, text="Статус: " + d.parameters_status, wraplength=820,
                      justify="left", foreground="#8a6d00").pack(anchor="w", padx=6, pady=(2, 6))

    def _populate(self):
        for i in self.tree.get_children():
            self.tree.delete(i)
        for tkr in config.DEFAULT_WATCHLIST:
            asg = self.ctx.storage.get_assignment(tkr)
            strat = asg["strategy"] if asg else "—"
            enabled = bool(asg["enabled"]) if asg else False
            mon = asg["monitoring_mode"] if asg else "Выключен"
            status = "Не торгуется" if not enabled else "мониторинг"
            self.tree.insert("", "end", iid=tkr, values=(tkr, strat,
                             "ДА" if enabled else "НЕТ", mon, status))
        if config.DEFAULT_WATCHLIST:
            self.tree.selection_set(config.DEFAULT_WATCHLIST[0])
            self._on_select(None)

    def _on_select(self, event):
        sel = self.tree.selection()
        if not sel:
            return
        tkr = sel[0]
        asg = self.ctx.storage.get_assignment(tkr)
        if asg:
            self.strat_var.set(asg["strategy"])
            self.enabled_var.set(bool(asg["enabled"]))
            self.mon_var.set(asg["monitoring_mode"])
        else:
            self.strat_var.set(config.STRATEGY_TYPES[0])
            self.enabled_var.set(False)
            self.mon_var.set("Выключен")

    def _save(self):
        sel = self.tree.selection()
        if not sel:
            return
        tkr = sel[0]
        self.ctx.storage.set_assignment(
            tkr, self.strat_var.get(), self.enabled_var.get(), self.mon_var.get())
        self.ctx.storage.add_audit("strategy_assign",
            {"ticker": tkr, "strategy": self.strat_var.get(), "enabled": self.enabled_var.get()})
        self._populate()
        messagebox.showinfo("Сохранено", f"Назначение для {tkr} обновлено (выключено по умолчанию).")

    def _explain(self):
        from ..strategies import MarketContext, run_orchestrator
        sel = self.tree.selection()
        tkr = sel[0] if sel else None
        asg = self.ctx.storage.get_assignment(tkr) if tkr else None
        strategy = asg["strategy"] if (asg and asg["enabled"]) else None
        # В alpha нет свежего потока -> конвейер честно блокирует по данным
        ctx = MarketContext(data_fresh=False, session_ok=False, tick_lot_ok=False,
                            spread_ok=False, depth_ok=False, slippage_ok=False,
                            broker_state_known=False, has_candles=False)
        res = run_orchestrator(ctx, strategy=strategy, automation=self.ctx.automation)
        text = (f"Тикер: {tkr or '—'} | стратегия: {strategy or 'не выбрана/выкл'}\n"
                f"Состояние конвейера: {res.state.value}\n"
                f"Причины: {'; '.join(res.reasons) or '—'}\n"
                f"Объяснение: {res.explain_no_entry}")
        self.explain_txt.configure(state="normal")
        self.explain_txt.delete("1.0", "end")
        self.explain_txt.insert("1.0", text)
        self.explain_txt.configure(state="disabled")

    def refresh(self):
        self._populate()
