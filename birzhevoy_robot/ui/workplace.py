"""Экран «Рабочее место» (ТЗ 2.1) — живой поток рыночных данных.

Модульное рабочее место: список/поиск акций MOEX и избранное; японские свечи с
выбором таймфрейма (M10 помечен как будущая локальная агрегация из M1) и ЖИВЫМ
обновлением (поток тиков формирует/закрывает свечи); живой стакан и лента обезличенных
сделок; отдельные списки собственных заявок/исполнений/позиций/стоп-заявок/событий
(потоки НЕ смешиваются). Ручные Buy/Sell отключены в alpha (нет методов ордеров).

Источник потока:
- по умолчанию — SimulatedFeed (демо, помечается «демо», не брокер);
- при подключении брокерского токена БКС — BCSMarketFeed (реальный стакан/свечи/сделки).
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from typing import Optional

from .. import config
from .. import market as market_mod
from ..market_feed import SimulatedFeed, MarketSnapshot
from ..ui import theme as T


class WorkplaceView(ttk.Frame):
    def __init__(self, master, ctx, **kwargs):
        super().__init__(master, **kwargs)
        self.ctx = ctx
        self.selected: Optional[str] = None
        self.candles: list = []
        self.book = ([], [])
        self.trades: list = []
        self.feed = None
        self._alive = True
        self._build()
        if config.DEFAULT_WATCHLIST:
            self._select(config.DEFAULT_WATCHLIST[0])

    # ---------------- построение ----------------
    def _build(self):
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
        # индикатор живого потока
        self.live_badge = tk.Label(top, text="○ стоп", bg=T.BG_PANEL, fg=T.TEXT_MUTED,
                                  font=("DejaVu Sans", 9, "bold"), padx=10, pady=4)
        self.live_badge.pack(side="left", padx=8)
        self.feed_btn = tk.Button(top, text="▶ Демо-поток", bg=T.BG_PANEL, fg=T.TEXT,
                                 font=("DejaVu Sans", 9, "bold"), relief="flat", padx=12, pady=5,
                                 command=self._toggle_feed)
        self.feed_btn.pack(side="left", padx=2)
        self.connect_btn = tk.Button(top, text="Подключить БКС", bg=T.BG_PANEL, fg=T.TEXT,
                                     font=("DejaVu Sans", 9, "bold"), relief="flat", padx=12, pady=5,
                                     command=self._connect)
        self.connect_btn.pack(side="right", padx=4)
        ttk.Button(top, text="Обновить", command=self.refresh).pack(side="right", padx=4)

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
        self.wl = ttk.Treeview(left, columns=("last", "strat", "status"), show="tree headings", height=24)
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

        # правая панель: собственные потоки
        right = ttk.Frame(paned)
        self._build_right(right)
        paned.add(right, weight=2)

    def _build_center(self, parent):
        ttk.Label(parent, text="График и микроструктура (живой поток)",
                  font=("DejaVu Sans", 11, "bold")).pack(anchor="w", padx=6, pady=(4, 2))
        ctrl = ttk.Frame(parent)
        ctrl.pack(fill="x", padx=6, pady=2)
        ttk.Label(ctrl, text="Таймфрейм:").pack(side="left")
        self.tf_var = tk.StringVar(value="M5")
        self.tf = ttk.Combobox(ctrl, textvariable=self.tf_var, width=8,
                               values=market_mod.BCS_INTERVALS + market_mod.LOCAL_INTERVALS, state="readonly")
        self.tf.pack(side="left", padx=3)
        self.tf.bind("<<ComboboxSelected>>", lambda e: self._on_tf_change())
        ttk.Button(ctrl, text="Загрузить CSV…", command=self._load_csv).pack(side="left", padx=6)
        self.tf_note = ttk.Label(ctrl, text="", foreground=T.ACCENT, font=("DejaVu Sans", 8, "italic"))
        self.tf_note.pack(side="left", padx=6)

        self.chart = tk.Canvas(parent, bg="#0c1016", height=300, highlightthickness=0)
        self.chart.pack(fill="both", expand=True, padx=6, pady=2)
        self.chart.bind("<Configure>", lambda e: self._redraw())
        self.src_badge = tk.Label(parent, text="", bg="#0c1016", fg=T.TEXT_MUTED,
                                  font=("DejaVu Sans", 8, "italic"), anchor="w")
        self.src_badge.pack(fill="x", padx=8)

        # живой стакан и лента
        streams = ttk.Frame(parent)
        streams.pack(fill="both", expand=True, padx=6, pady=2)
        ob = ttk.LabelFrame(streams, text="Стакан (live)")
        ob.pack(side="left", fill="both", expand=True)
        self.book_txt = tk.Text(ob, bg="#0c1016", fg=T.TEXT, relief="flat", height=12,
                                font=("DejaVu Sans", 9), state="disabled")
        self.book_txt.pack(fill="both", expand=True, padx=4, pady=4)
        self.book_txt.tag_configure("bid", foreground=T.GREEN)
        self.book_txt.tag_configure("ask", foreground=T.RED)
        self.book_txt.tag_configure("dim", foreground=T.TEXT_MUTED)
        tape = ttk.LabelFrame(streams, text="Лента обезличенных сделок (live)")
        tape.pack(side="left", fill="both", expand=True)
        self.trade_txt = tk.Text(tape, bg="#0c1016", fg=T.TEXT, relief="flat", height=12,
                                 font=("DejaVu Sans", 9), state="disabled")
        self.trade_txt.pack(fill="both", expand=True, padx=4, pady=4)
        self.trade_txt.tag_configure("buy", foreground=T.GREEN)
        self.trade_txt.tag_configure("sell", foreground=T.RED)

        # ручные действия (отключены)
        act = ttk.Frame(parent)
        act.pack(fill="x", padx=6, pady=4)
        self.buy_btn = ttk.Button(act, text="Купить", state="disabled", command=self._blocked_order)
        self.sell_btn = ttk.Button(act, text="Продать", state="disabled", command=self._blocked_order)
        self.buy_btn.pack(side="left", padx=4)
        self.sell_btn.pack(side="left", padx=4)
        ttk.Label(act, text="Кнопки отключены: методы ордеров не реализованы (ТЗ 10.8).",
                  foreground=T.ACCENT).pack(side="left", padx=8)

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
        tk.Label(parent, text=msg, bg=T.BG_PANEL, fg=T.ACCENT, wraplength=220, justify="left",
                 font=("DejaVu Sans", 8, "italic"), padx=8, pady=8).pack(fill="x")

    # ---------------- логика потока ----------------
    def _ensure_feed(self, symbol: str, interval: str):
        # выбираем источник: БКС (если подключён и есть токен) иначе демо
        if self.ctx.bcs.connected and getattr(self.ctx.bcs, "_access_token", None):
            try:
                from .. import bcs_market
                feed = bcs_market.BCSMarketFeed(symbol, interval, self.ctx.bcs._access_token)
                source = "БКС"
            except Exception:
                feed = SimulatedFeed(symbol, interval)
                source = "демо"
        else:
            feed = SimulatedFeed(symbol, interval)
            source = "демо"
        feed.set_callback(self._on_feed)
        feed.start()
        self.feed = feed
        self._feed_source = source
        return source

    def _toggle_feed(self):
        if self.feed and self.feed._running:
            self.feed.stop()
            self.feed.set_callback(None)
            self.feed = None
            self.live_badge.config(text="○ стоп", fg=T.TEXT_MUTED, bg=T.BG_PANEL)
            self.feed_btn.config(text="▶ Демо-поток")
        else:
            if self.selected:
                src = self._ensure_feed(self.selected, self.tf_var.get())
                self.live_badge.config(text=f"● LIVE ({src})", fg=T.GREEN, bg="#10301f")
                self.feed_btn.config(text="⏸ Стоп")
                self.src_badge.config(text=f"ЖИВОЙ ПОТОК ({src}): {self.selected} {self.tf_var.get()} — "
                                          + ("реальные данные БКС" if src == "БКС" else "демо-генерация, не брокерский feed"))

    def _on_feed(self, snap: MarketSnapshot):
        if not self._alive or self.selected != snap.symbol:
            return
        self.candles = list(snap.history) + [snap.candle]
        self.book = (snap.bids, snap.asks)
        self.trades = snap.trades
        # обновляем UI в основном потоке Tk
        self.after(0, self._render_live)

    def _render_live(self):
        if not self._alive:
            return
        self._render_candles(self.chart, self.chart.winfo_width() or 600,
                             self.chart.winfo_height() or 300, self.candles)
        # стакан
        self.book_txt.configure(state="normal"); self.book_txt.delete("1.0", "end")
        for p, q in self.book[0]:
            self.book_txt.insert("end", f"{p:>9.2f}  {int(q):>5}\n", "bid")
        self.book_txt.insert("end", "— — —\n", "dim")
        for p, q in self.book[1]:
            self.book_txt.insert("end", f"{p:>9.2f}  {int(q):>5}\n", "ask")
        self.book_txt.configure(state="disabled")
        # лента сделок
        self.trade_txt.configure(state="normal"); self.trade_txt.delete("1.0", "end")
        for t, p, q, side in reversed(self.trades[-40:]):
            tag = "buy" if side == "BUY" else "sell"
            self.trade_txt.insert("end", f"{t}  {p:>8.2f}  {int(q):>4}  {side}\n", tag)
        self.trade_txt.configure(state="disabled")

    # ---------------- выбор тикера / ТФ ----------------
    def _populate_watchlist(self):
        for i in self.wl.get_children():
            self.wl.delete(i)
        q = self.search.get().strip().upper()
        for tkr in config.DEFAULT_WATCHLIST:
            if q and q not in tkr:
                continue
            asg = self.ctx.storage.get_assignment(tkr)
            strat = asg["strategy"] if asg else "—"
            enabled = bool(asg["enabled"]) if asg else False
            status = "Не торгуется" if not enabled else "мониторинг"
            self.wl.insert("", "end", iid=tkr, text=tkr, values=("—", strat, status))

    def _on_select_wl(self, event):
        sel = self.wl.selection()
        if sel:
            self._select(sel[0])

    def _select(self, ticker: str):
        self.selected = ticker
        self._populate_watchlist()
        # перезапускаем поток под новый тикер, если он активен
        if self.feed and self.feed._running:
            self.feed.stop(); self.feed.set_callback(None)
            self.feed = None
            self._toggle_feed()
        else:
            self._redraw()

    def _on_tf_change(self):
        tf = self.tf_var.get()
        if tf == "M10":
            self.tf_note.config(text="M10 — будущая локальная агрегация из M1 (не штатный ТФ БКС).")
        else:
            self.tf_note.config(text="")
        # рестарт потока с новым ТФ
        if self.feed and self.feed._running:
            self.feed.stop(); self.feed.set_callback(None); self.feed = None
            self._toggle_feed()
        else:
            self._redraw()

    # ---------------- отрисовка ----------------
    def _redraw(self):
        if self.candles:
            self._render_candles(self.chart, self.chart.winfo_width() or 600,
                                self.chart.winfo_height() or 300, self.candles)
        elif self.selected:
            # пусто — сгенерируем стартовый демо-кадр, чтобы не было «картинки без жизни»
            self.candles = [c.__dict__ if not isinstance(c, dict) else c
                            for c in market_mod.generate_demo_candles(self.selected, self.tf_var.get(), n=120)]
            self._render_candles(self.chart, self.chart.winfo_width() or 600,
                                self.chart.winfo_height() or 300, self.candles)

    def _render_candles(self, canvas, w, h, candles):
        canvas.delete("all")
        if not candles:
            return
        pad_l, pad_r, pad_t, pad_b = 52, 12, 12, 64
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

        for g in range(5):
            py = pad_t + plot_h * g / 4
            price = hi - (hi - lo) * g / 4
            canvas.create_line(pad_l, py, w - pad_r, py, fill="#1c2530", width=1)
            canvas.create_text(pad_l - 6, py, text=f"{price:.2f}", fill=T.TEXT_MUTED,
                              font=("DejaVu Sans", 8), anchor="e")
        for i in range(0, n, max(1, n // 8)):
            x = pad_l + i * step + step / 2
            ts = candles[i].get("ts", "")
            label = ts[11:16] if len(ts) > 16 else (f"#{i}")
            canvas.create_text(x, pad_t + plot_h + 8, text=label, fill=T.TEXT_MUTED,
                              font=("DejaVu Sans", 8), anchor="n")

        for i, c in enumerate(candles):
            x = pad_l + i * step + step / 2
            up = c["c"] >= c["o"]
            col = T.GREEN if up else T.RED
            canvas.create_line(x, y(c["h"]), x, y(c["l"]), fill=col, width=1)
            yo, yc = y(c["o"]), y(c["c"])
            top, bot = min(yo, yc), max(yo, yc)
            canvas.create_rectangle(x - body_w / 2, top, x + body_w / 2, bot, fill=col, outline=col)
            vy0 = pad_t + plot_h
            vy1 = yv(c.get("v", 0))
            canvas.create_line(x, vy0, x, vy1, fill=col, width=max(1, body_w * 0.5))

        last = candles[-1]["c"]
        ly = y(last)
        canvas.create_line(pad_l, ly, w - pad_r, ly, fill=T.ACCENT, width=1, dash=(4, 3))
        canvas.create_text(w - pad_r, ly, text=f"{last:.2f}", fill=T.ACCENT,
                          font=("DejaVu Sans", 8, "bold"), anchor="w")

    # ---------------- действия ----------------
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
            self.ctx.storage.add_candles(self.selected, tf, market_mod.candles_to_dicts(candles))
            self.ctx.storage.add_event("market", f"загружены свечи {self.selected} {tf} из CSV ({len(candles)} баров)")
            messagebox.showinfo("Загружено", f"Сохранено {len(candles)} свечей. Источник: user_csv (offline).")
            self.candles = market_mod.candles_to_dicts(candles)
            self._redraw()
        except Exception as e:
            messagebox.showerror("Ошибка загрузки", str(e))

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
        self._redraw()

    def destroy(self):
        self._alive = False
        if self.feed:
            try:
                self.feed.stop()
                self.feed.set_callback(None)
            except Exception:
                pass
        super().destroy()
