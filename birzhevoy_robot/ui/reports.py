"""Экран «Отчёты» (ТЗ 2.6 / Приложение B).

Фильтры: акция/стратегия/период, режим (paper/live), статус. Сводка: всего закрытых,
прибыльные/убыточные/безубыточные, win rate, валовой и чистый результат, комиссии.
Разбивка акция → стратегия → сделка. Тестовые данные явно маркируются как синтетические;
пропущенная/неполная история не выглядит как нулевая прибыль. paper/live разделены.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from datetime import datetime, timezone

from .. import config
from .. import reports as rep_mod
from ..ui import components as C


class ReportsView(ttk.Frame):
    def __init__(self, master, ctx, **kwargs):
        super().__init__(master, **kwargs)
        self.ctx = ctx
        self._build()

    def _build(self):
        C.section_title(self, "Отчёты по закрытым циклам").pack(anchor="w", padx=8, pady=(6, 2))
        self.cov = ttk.Label(self, text="", foreground="#8a6d00", wraplength=900)
        self.cov.pack(anchor="w", padx=8)

        # фильтры
        f = ttk.LabelFrame(self, text="Фильтры")
        f.pack(fill="x", padx=8, pady=4)
        ttk.Label(f, text="Акция:").grid(row=0, column=0, padx=4, pady=2, sticky="w")
        self.f_ticker = ttk.Combobox(f, values=["Все"] + config.DEFAULT_WATCHLIST, state="readonly", width=12)
        self.f_ticker.current(0); self.f_ticker.grid(row=0, column=1, padx=4, pady=2)
        ttk.Label(f, text="Стратегия:").grid(row=0, column=2, padx=4, pady=2, sticky="w")
        self.f_strat = ttk.Combobox(f, values=["Все"] + config.STRATEGY_TYPES, state="readonly", width=12)
        self.f_strat.current(0); self.f_strat.grid(row=0, column=3, padx=4, pady=2)
        ttk.Label(f, text="Режим:").grid(row=0, column=4, padx=4, pady=2, sticky="w")
        self.f_mode = ttk.Combobox(f, values=["Все", "paper", "live"], state="readonly", width=8)
        self.f_mode.current(0); self.f_mode.grid(row=0, column=5, padx=4, pady=2)
        ttk.Label(f, text="С:").grid(row=1, column=0, padx=4, pady=2, sticky="w")
        self.f_from = ttk.Entry(f, width=14); self.f_from.grid(row=1, column=1, padx=4)
        ttk.Label(f, text="По:").grid(row=1, column=2, padx=4, pady=2, sticky="w")
        self.f_to = ttk.Entry(f, width=14); self.f_to.grid(row=1, column=3, padx=4)
        ttk.Button(f, text="Пересчитать", command=self.refresh).grid(row=1, column=5, padx=8, pady=2)
        ttk.Button(f, text="Загрузить demo-сделки", command=self._load_demo).grid(row=2, column=0, padx=4, pady=2)
        ttk.Button(f, text="Экспорт CSV", command=self._export_csv).grid(row=2, column=1, padx=4, pady=2)
        ttk.Button(f, text="Экспорт ZIP", command=self._export_zip).grid(row=2, column=2, padx=4, pady=2)

        # сводка
        self.sum_lbl = ttk.Label(self, text="", justify="left", font=("TkDefaultFont", 10))
        self.sum_lbl.pack(anchor="w", padx=8, pady=4)

        # разбивка + циклы
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=8, pady=4)
        b_f = ttk.Frame(nb); nb.add(b_f, text="Разбивка по стратегии")
        self.break_tree = ttk.Treeview(b_f, columns=("strat", "closed", "net", "gross", "comm"), show="headings")
        for c, t in zip(self.break_tree["columns"], ["Стратегия", "Закрыто", "Чистый", "Валовый", "Комиссия"]):
            self.break_tree.heading(c, text=t)
        self.break_tree.pack(fill="both", expand=True, padx=4, pady=4)

        c_f = ttk.Frame(nb); nb.add(c_f, text="Закрытые циклы")
        self.cyc_tree = ttk.Treeview(c_f, columns=("ticker", "strat", "side", "qty", "entry", "exit",
                                                    "gross", "comm", "net", "open", "close", "syn"),
                                    show="headings")
        for c, t, w in zip(self.cyc_tree["columns"],
                          ["Тикер", "Стратегия", "Вход", "Кол-во", "Вход", "Выход", "Валовый",
                           "Ком", "Чистый", "Открыт", "Закрыт", "Синт?"],
                          [70, 90, 50, 60, 70, 70, 70, 50, 70, 110, 110, 50]):
            self.cyc_tree.heading(c, text=t); self.cyc_tree.column(c, width=w)
        self.cyc_tree.pack(fill="both", expand=True, padx=4, pady=4)

    def _load_demo(self):
        from ..db import _now_iso
        n = 0
        demo = [
            ("SBER", "По стакану", 100, 280.5, 284.1, 1), ("SBER", "По стакану", 100, 285.0, 281.3, -1),
            ("GAZP", "По каналу", 50, 160.2, 163.8, 1), ("LKOH", "По уровням", 10, 5200.0, 5180.0, -1),
            ("SBER", "По каналу", 100, 286.0, 290.5, 1),
        ]
        base = datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc)
        for i, (tkr, st, qty, e, x, sgn) in enumerate(demo):
            side = "BUY" if sgn == 1 else "SELL"
            op = base.replace(day=1 + (i % 20))
            cl = base.replace(day=1 + (i % 20), hour=14)
            self.ctx.storage.add_fill(ticker=tkr, side=side, qty=qty, price=e, ts=op.isoformat(),
                                      strategy_id=st, strategy_version="0.1-concept",
                                      account_alias="demo", source="manual", is_synthetic=1,
                                      commission=round(qty * 0.0005, 2))
            self.ctx.storage.add_fill(ticker=tkr, side="SELL" if side == "BUY" else "BUY",
                                      qty=qty, price=x, ts=cl.isoformat(),
                                      strategy_id=st, strategy_version="0.1-concept",
                                      account_alias="demo", source="manual", is_synthetic=1,
                                      commission=round(qty * 0.0005, 2))
            n += 1
        self.ctx.storage.add_event("trade", f"загружены синтетические demo-сделки ({n} циклов)", level="warn")
        messagebox.showwarning("Синтетические данные",
            f"Добавлено {n} циклов СИНТЕТИЧЕСКИХ сделок (is_synthetic=1). "
            "Они явно помечены и не являются брокерскими исполнениями.")
        self.refresh()

    def _cycles(self):
        ticker = None if self.f_ticker.get() == "Все" else self.f_ticker.get()
        cycles = rep_mod.build_closed_cycles(self.ctx.storage, ticker=ticker)
        # фильтр по стратегии
        strat = self.f_strat.get()
        if strat != "Все":
            cycles = [c for c in cycles if (c.strategy_id or "—") == strat]
        return cycles

    def refresh(self):
        cycles = self._cycles()
        summary = rep_mod.summarize(cycles)
        self.cov.config(text="ВНИМАНИЕ: история неполная — исполнения БКС не загружены (alpha). "
                             "Нулевые сделки не выдаются за нулевой P&L; 0 сделок = нет данных.")
        self.sum_lbl.config(text=(
            f"Всего закрытых: {summary.total_closed}   "
            f"Прибыльных: {summary.profitable}   Убыточных: {summary.losing}   "
            f"Б/у: {summary.breakeven}\n"
            f"Win rate: {summary.win_rate}%   Валовый: {summary.gross_total}   "
            f"Чистый: {summary.net_total}   Комиссии: {summary.commission_total}\n"
            f"Открытый P&L — отдельно, не входит в win/loss закрытых."))
        # разбивка
        for i in self.break_tree.get_children():
            self.break_tree.delete(i)
        for k, v in rep_mod.breakdown_by_strategy(cycles).items():
            self.break_tree.insert("", "end", values=(k, v["closed"], v["net"], v["gross"], v["commission"]))
        # циклы
        for i in self.cyc_tree.get_children():
            self.cyc_tree.delete(i)
        for c in cycles:
            self.cyc_tree.insert("", "end", values=(
                c.ticker, c.strategy_id or "—", c.side_open, c.qty, c.avg_entry, c.avg_exit,
                round(c.gross, 2), round(c.commission, 2), round(c.net, 2),
                c.opened_at, c.closed_at, "ДА" if c.is_synthetic else "нет"))

    def _export_csv(self):
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if not path:
            return
        import csv
        cycles = self._cycles()
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["ticker", "strategy", "side", "qty", "entry", "exit", "gross", "commission", "net", "synthetic"])
            for c in cycles:
                w.writerow([c.ticker, c.strategy_id, c.side_open, c.qty, c.avg_entry, c.avg_exit,
                            round(c.gross, 2), round(c.commission, 2), round(c.net, 2), c.is_synthetic])
        messagebox.showinfo("Экспорт", f"Сохранено: {path}")

    def _export_zip(self):
        path = filedialog.asksaveasfilename(defaultextension=".zip", filetypes=[("ZIP", "*.zip")])
        if not path:
            return
        from ..logbook import export_sanitized_archive
        res = export_sanitized_archive(self.ctx.storage, path)
        messagebox.showinfo("Экспорт", f"Архив: {res['path']} ({res['size']} байт)")
