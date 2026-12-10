"""Экран «Рабочее место» (ТЗ 2.1) — переработанный: тёмная тема, полноценный график.

Модульное рабочее место: список/поиск акций MOEX и избранное; японские свечи с
выбором таймфрейма (M10 помечен как будущая локальная агрегация из M1) и рисованием
осей/объёмов; стакан, котировки и лента обезличенных сделок; отдельные списки
собственных заявок/исполнений/позиций/стоп-заявок/событий (потоки НЕ смешиваются).
Ручные Buy/Sell отключены в alpha (нет методов ордеров). Индикатор режима и
последнего обновления; устаревшие/неполные данные явно маркируются.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from typing import Optional

from .. import config
from .. import market as market_mod
from ..ui import theme as T


class WorkplaceView(ttk.Frame):
    def __init__(self, master, ctx, **kwargs):
        super().__init__(master, **kwargs)
        self.ctx = ctx
        self.selected: Optional[str] = None
        self._chart_candles = []
        self._chart_source = "demo_synthetic"
        self._build()
        if config.DEFAULT_WATCHLIST:
            self._select(config.DEFAULT_WATCHLIST[0])

    def _build(self):
        # верхняя панель режима/соединения
        top = tk.Frame(self, bg=T.BG)
        top.pack(fill="x", padx=8, pady=6)
        self.mode_lbl = tk.Label(top, text=self.ctx.mode_label, bg=T.GREEN, fg="#06281c",
                                 font=("DejaVu Sans", 10, "bold"), padx=12, pady=4)
        self.mode_lbl.pack(side="left", padx=(0, 8))
        self.conn_lbl = tk.Label(top, text=self.ctx.market.status(), bg=T.BG, fg=T.RED,
                                 font=("DejaVu Sans", 9, "bold"))
        self.conn_lbl.pack(side="left", padx=(0, 8))
        self.upd_lbl = tk.Label(top, text="обновление: —", bg=T.BG, fg=T.TEXT_MUTED,
                               font=("DejaVu Sans", 9))
        self.upd_lbl.pack(side="left")
        self.connect_btn = tk.Button(top, text="Подключить БКС", bg=T.BG_PANEL, fg=T.TEXT,
                                     font=("DejaVu Sans", 9, "bold"), relief="flat", padx=12, pady=5,
                                     command=self._connect)
        self.connect_btn.pack(side="right", padx=4)
        ttk.Button(top, text="Обновить", command=self.refresh).pack(side="right", padx=4)

        # основной сплит
        paned = ttk.PanedWindow(self, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=8, pady=4)

        # левая панель: список/поиск/избранное
        left = ttk.LabelFrame(paned, text="Акции MOEX")
        ttk.Label(left, text="Поиск:").pack(anchor="w", padx=6, pady=(4, 0))
        self.search = ttk.Entry(left)
        self.search.pack(fill="x", padx=6, pady=3)
        self.search.bind("<KeyRelease>", lambda e: self._populate_watchlist())
        self.fav_var = tk.BooleanVar()
        ttk.Checkbutton(left, text="Только избранное", variable=self.fav_var,
                        command=self._populate_watchlist).pack(anchor="w", padx=6)
        self.wl = ttk.Treeview(left, columns=("last", "strat", "status"),
                               show="tree headings", height=24)
        self.wl.heading("#0", text="Тикер")
        for c, t, w in zip(("last", "strat", "status"), ("Цена", "Стратегия", "Статус"), (70, 95, 95)):
            self.wl.heading(c, text=t); self.wl.column(c, width=w)
        self.wl.column("#0", width=70)
        self.wl.pack(fill="both", expand=True, padx=6, pady=4)
        self.wl.bind("<<TreeviewSelect>>", self._on_select_wl)
        paned.add(left, weight=1)

        # центральная панель
        center = ttk.Frame(paned)
        self._build_center(center)
        paned.add(center, weight=3)

        # правая панель: разделённые потоки
        right = ttk.Frame(paned)
        self._build_right(right)
        paned.add(right, weight=2)

    def _build_center(self, parent):
        ttk.Label(parent, text="График и микроструктура",
                  font=("DejaVu Sans", 11, "bold")).pack(anchor="w", padx=6, pady=(4, 2))
        ctrl = ttk.Frame(parent)
        ctrl.pack(fill="x", padx=6, pady=2)
        ttk.Label(ctrl, text="Таймфрейм:").pack(side="left")
        self.tf_var = tk.StringVar(value="M5")
        self.tf = ttk.Combobox(ctrl, textvariable=self.tf_var, width=8,
                               values=market_mod.BCS_INTERVALS + market_mod.LOCAL_INTERVALS,
                               state="readonly")
        self.tf.pack(side="left", padx=3)
        self.tf.bind("<<ComboboxSelected>>", lambda e: self._redraw())
        ttk.Button(ctrl, text="Загрузить CSV…", command=self._load_csv).pack(side="left", padx=6)
        ttk.Button(ctrl, text="Пример (демо)", command=self._load_demo).pack(side="left", padx=2)
        self.tf_note = ttk.Label(ctrl, text="", foreground=T.ACCENT, font=("DejaVu Sans", 8, "italic"))
        self.tf_note.pack(side="left", padx=6)

        self.chart = tk.Canvas(parent, bg="#0c1016", height=320, highlightthickness=0)
        self.chart.pack(fill="both", expand=True, padx=6, pady=2)
        self.chart.bind("<Configure>", lambda e: self._draw_chart())

        # индикатор источника данных
        self.src_badge = tk.Label(parent, text="", bg="#0c1016", fg=T.TEXT_MUTED,
                                  font=("DejaVu Sans", 8, "italic"), anchor="w")
        self.src_badge.pack(fill="x", padx=8)

        # стакан и лента — отдельные блоки
        streams = ttk.Frame(parent)
        streams.pack(fill="both", expand=True, padx=6, pady=2)
        ob = ttk.LabelFrame(streams, text="Стакан (до 20 ур. на сторону)")
        ob.pack(side="left", fill="both", expand=True)
        self._nodata(ob, "НЕТ ДАННЫХ: стакан БКС (WebSocket) не подключён в alpha.")
        tape = ttk.LabelFrame(streams, text="Лента обезличенных сделок")
        tape.pack(side="left", fill="both", expand=True)
        self._nodata(tape, "НЕТ ДАННЫХ: поток сделок БКС не подключён в alpha.")

        # ручные действия (отключены)
        act = ttk.Frame(parent)
        act.pack(fill="x", padx=6, pady=4)
        self.buy_btn = ttk.Button(act, text="Купить", state="disabled", command=self._blocked_order)
        self.sell_btn = ttk.Button(act, text="Продать", state="disabled", command=self._blocked_order)
        self.buy_btn.pack(side="left", padx=4)
        self.sell_btn.pack(side="left", padx=4)
        ttk.Label(act, text="Кнопки отключены: методы ордеров не реализованы (ТЗ 10.8).",
                  foreground=T.ACCENT).pack(side="left", padx=8)

    def _nodata(self, parent, msg):
        tk.Label(parent, text=msg, bg=parent.cget("background") if False else T.BG_PANEL,
                 fg=T.ACCENT, wraplength=220, justify="left",
                 font=("DejaVu Sans", 8, "italic"), padx=8, pady=8).pack(fill="x")

    def _build_right(self, parent):
        ttk.Label(parent, text="Собственные потоки (разделены)",
                  font=("DejaVu Sans", 11, "bold")).pack(anchor="w", padx=6, pady=(4, 2))
        nb = ttk.Notebook(parent)
        nb.pack(fill="both", expand=True, padx=6, pady=2)
        for name in ("Заявки", "Исполнения", "Позиции", "Стоп-заявки", "События/ошибки"):
            f = ttk.Frame(nb)
            nb.add(f, text=name)
            self._empty_stream(f, name)

    def _empty_stream(self, parent, name):
        msg = {
            "Заявки": "НЕТ ДАННЫХ: собственные заявки БКС не загружены (alpha).",
            "Исполнения": "НЕТ ДАННЫХ: исполнения (fills) БКС не загружены (alpha).",
            "Позиции": "НЕТ ДАННЫХ: позиции БКС не загружены (alpha).",
            "Стоп-заявки": "НЕТ ДАННЫХ: защитные стоп/выходы не реализованы (ТЗ 9.3).",
            "События/ошибки": "Локальный журнал событий — см. «Настройки → Журнал работы».",
        }.get(name, "НЕТ ДАННЫХ")
        self._nodata(parent, msg)

    # --- логика ---
    def _populate_watchlist(self):
        for i in self.wl.get_children():
            self.wl.delete(i)
        q = self.search.get().strip().upper()
        fav_only = self.fav_var.get()
        for tkr in config.DEFAULT_WATCHLIST:
            if q and q not in tkr:
                continue
            asg = self.ctx.storage.get_assignment(tkr)
            strat = asg["strategy"] if asg else "—"
            enabled = bool(asg["enabled"]) if asg else False
            status = "Не торгуется" if not enabled else "мониторинг"
            last = "—"
            self.wl.insert("", "end", iid=tkr, text=tkr, values=(last, strat, status))

    def _on_select_wl(self, event):
        sel = self.wl.selection()
        if sel:
            self._select(sel[0])

    def _select(self, ticker: str):
        self.selected = ticker
        self._populate_watchlist()
        self._redraw()

    def _redraw(self):
        tf = self.tf_var.get()
        if tf == "M10":
            self.tf_note.config(text="M10 — будущая локальная агрегация из M1 (не штатный ТФ БКС).")
        else:
            self.tf_note.config(text="")
        self._draw_chart()

    def _draw_chart(self):
        canvas = self.chart
        canvas.delete("all")
        w = canvas.winfo_width() or 600
        h = canvas.winfo_height() or 320
        if not self.selected:
            return
        # данные: сначала БД (user_csv), иначе демо-синтетика (честно помечается)
        candles = self.ctx.storage.get_candles(self.selected, self.tf_var.get(), limit=300)
        if candles:
            self._chart_candles = candles
            self._chart_source = "user_csv"
        else:
            self._chart_candles = market_mod.generate_demo_candles(
                self.selected, self.tf_var.get(), n=160)
            self._chart_source = "demo_synthetic"

        self.src_badge.config(
            text=(f"ДЕМО-ДАННЫЕ (синтетические, не брокерский feed) · {self.selected} {self.tf_var.get()}"
                  if self._chart_source == "demo_synthetic"
                  else f"user_csv (offline) · {self.selected} {self.tf_var.get()}"))

        if not self._chart_candles:
            return
        # нормализуем к словарям (БД возвращает dict, демо — объекты Candle)
        norm = []
        for c in self._chart_candles:
            if isinstance(c, dict):
                norm.append(c)
            else:
                norm.append({"ts": c.ts, "o": c.o, "h": c.h, "l": c.l, "c": c.c, "v": c.v})
        self._render_candles(canvas, w, h, norm)

    def _render_candles(self, canvas, w, h, candles):
        pad_l, pad_r, pad_t, pad_b = 52, 12, 12, 64  # снизу — панель объёмов
        vol_h = 46
        plot_w = w - pad_l - pad_r
        plot_h = h - pad_t - pad_b
        if plot_w <= 10 or plot_h <= 10:
            return
        n = len(candles)
        lo = min(c["l"] for c in candles)
        hi = max(c["h"] for c in candles)
        rng = (hi - lo) or 1.0
        vmax = max((c.get("v", 0) for c in candles), default=1) or 1
        step = max(2, plot_w / max(1, n))
        body_w = max(1, step * 0.62)

        def y(price):
            return pad_t + (hi - price) / rng * plot_h

        def yv(vol):
            return pad_t + plot_h + (vol / vmax) * (vol_h - 4)

        # сетка и подписи цен
        for g in range(5):
            py = pad_t + plot_h * g / 4
            price = hi - (hi - lo) * g / 4
            canvas.create_line(pad_l, py, w - pad_r, py, fill="#1c2530", width=1)
            canvas.create_text(pad_l - 6, py, text=f"{price:.2f}", fill=T.TEXT_MUTED,
                              font=("DejaVu Sans", 8), anchor="e")
        # ось времени (каждые ~10 баров)
        for i in range(0, n, max(1, n // 8)):
            x = pad_l + i * step + step / 2
            canvas.create_text(x, pad_t + plot_h + 8, text=candles[i]["ts"][11:16],
                              fill=T.TEXT_MUTED, font=("DejaVu Sans", 8), anchor="n")

        # свечи
        for i, c in enumerate(candles):
            x = pad_l + i * step + step / 2
            up = c["c"] >= c["o"]
            col = T.GREEN if up else T.RED
            canvas.create_line(x, y(c["h"]), x, y(c["l"]), fill=col, width=1)
            yo, yc = y(c["o"]), y(c["c"])
            top, bot = min(yo, yc), max(yo, yc)
            canvas.create_rectangle(x - body_w / 2, top, x + body_w / 2, bot, fill=col, outline=col)
            # объём
            vy0 = pad_t + plot_h
            vy1 = yv(c.get("v", 0))
            canvas.create_line(x, vy0, x, vy1, fill=col, width=max(1, body_w * 0.5))

        # последняя цена — пунктир
        last = candles[-1]["c"]
        ly = y(last)
        canvas.create_line(pad_l, ly, w - pad_r, ly, fill=T.ACCENT, width=1, dash=(4, 3))
        canvas.create_text(w - pad_r, ly, text=f"{last:.2f}", fill=T.ACCENT,
                          font=("DejaVu Sans", 8, "bold"), anchor="w")

    def _load_csv(self):
        path = filedialog.askopenfilename(title="CSV свечи (ts,o,h,l,c,v)",
                                          filetypes=[("CSV", "*.csv"), ("Все", "*.*")])
        if not path:
            return
        try:
            candles = market_mod.load_candles_csv(path)
            if not candles:
                raise ValueError("пустой или неверный формат")
            tf = self.tf_var.get()
            saved = self.ctx.storage.add_candles(self.selected, tf,
                                                 market_mod.candles_to_dicts(candles))
            self.ctx.storage.add_event("market",
                f"загружены свечи {self.selected} {tf} из CSV ({saved} баров)")
            messagebox.showinfo("Загружено",
                f"Сохранено {saved} свечей для {self.selected} ({tf}). Источник: user_csv (offline).")
            self._draw_chart()
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))

    def _load_demo(self):
        """Перегенерировать демо-синтетику для текущего тикера/ТФ (для наглядности UI)."""
        if not self.selected:
            return
        self._chart_candles = market_mod.generate_demo_candles(
            self.selected, self.tf_var.get(), n=160)
        self._chart_source = "demo_synthetic"
        self._draw_chart()

    def _connect(self):
        from ..ui.connect import ConnectDialog
        ConnectDialog(self, self.ctx, on_connected=self.refresh)

    def _blocked_order(self):
        messagebox.showwarning("Отключено",
            "Ручные Buy/Sell отключены: в alpha нет методов создания заявок. "
            "Автоматическая торговля выключена по умолчанию; реальный счёт закрыт.")

    def refresh(self):
        self.conn_lbl.config(text=self.ctx.market.status(),
                             fg=T.GREEN if self.ctx.bcs.connected else T.RED)
        self.mode_lbl.config(text=self.ctx.mode_label,
                             bg=T.GREEN if "READ" in self.ctx.mode_label else T.RED)
        if self.ctx.bcs.connected:
            self.connect_btn.config(text="Отключить БКС",
                                    command=lambda: (self.ctx.bcs.clear_secrets(), self.refresh()))
        else:
            self.connect_btn.config(text="Подключить БКС", command=self._connect)
        self._populate_watchlist()
        self._draw_chart()
