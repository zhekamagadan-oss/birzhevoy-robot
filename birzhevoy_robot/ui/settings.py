"""Экран «Настройки» (ТЗ 2.7 / 2.3 / 3 / 10.8).

Вкладки:
- Журнал работы: переключатель записи, категории, retention/quota (проектные),
  диагностика соединений и кнопка «Выгрузить журнал работы» (санитизированный ZIP).
- БКС (брокер): локальный ввод refresh-токена (только в памяти), обмен на access,
  чтение портфеля; scope read-only по умолчанию, write — отдельно.
- Автоматизация: Только сигналы / Paper trading / Реальный счёт (закрыт по умолчанию).
- О программе: версия, целевая среда, дисклеймер.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path

from .. import config
from .. import logbook as lb
from ..ui import components as C


class SettingsView(ttk.Frame):
    def __init__(self, master, ctx, **kwargs):
        super().__init__(master, **kwargs)
        self.ctx = ctx
        ttk.Label(self, text="Настройки", font=("TkDefaultFont", 12, "bold")).pack(anchor="w", padx=8, pady=(6, 2))
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=8, pady=4)
        self._log_f = ttk.Frame(nb); nb.add(self._log_f, text="Журнал работы")
        self._bcs_f = ttk.Frame(nb); nb.add(self._bcs_f, text="БКС (брокер)")
        self._auto_f = ttk.Frame(nb); nb.add(self._auto_f, text="Автоматизация")
        self._about_f = ttk.Frame(nb); nb.add(self._about_f, text="О программе")
        self._build_log()
        self._build_bcs()
        self._build_auto()
        self._build_about()

    # ---------- Журнал работы ----------
    def _build_log(self):
        f = self._log_f
        s = self.ctx.log_settings
        ttk.Label(f, text="Расширенная запись работы", font=("TkDefaultFont", 10, "bold")).pack(anchor="w", padx=8, pady=(6, 2))
        self.en_var = tk.BooleanVar(value=s.enabled)
        ttk.Checkbutton(f, text="Включить расширенную запись (рекомендуется ON)",
                        variable=self.en_var, command=self._save_log).pack(anchor="w", padx=12)
        ttk.Label(f, text="Обязательный торговый аудит (нельзя отключить при live): ВКЛ",
                  foreground="#1b7f3b").pack(anchor="w", padx=12, pady=(2, 4))

        ttk.Label(f, text="Категории диагностики:", font=("TkDefaultFont", 10)).pack(anchor="w", padx=8, pady=(4, 0))
        self.cat_vars = {}
        cats = ttk.Frame(f); cats.pack(anchor="w", padx=16, pady=2)
        for c in lb.LOG_CATEGORIES:
            v = tk.BooleanVar(value=c in s.categories)
            self.cat_vars[c] = v
            ttk.Checkbutton(cats, text=c, variable=v, command=self._save_log).pack(side="left", padx=6)

        ret = ttk.Frame(f); ret.pack(anchor="w", padx=12, pady=4)
        ttk.Label(ret, text="Хранение (дней):").pack(side="left")
        self.ret_var = tk.StringVar(value=str(s.retention_days))
        ttk.Combobox(ret, textvariable=self.ret_var, values=[7, 30, 90], width=6, state="readonly").pack(side="left", padx=4)
        ttk.Label(ret, text="Квота (GB):").pack(side="left", padx=(10, 0))
        self.quota_var = tk.StringVar(value=str(s.quota_gb))
        ttk.Entry(ret, textvariable=self.quota_var, width=6).pack(side="left", padx=4)
        ttk.Label(ret, text="(проектные значения, подтвердить)", foreground="#8a6d00").pack(side="left", padx=6)

        self.ev_count = ttk.Label(f, text="")
        self.ev_count.pack(anchor="w", padx=12, pady=2)
        ttk.Button(f, text="Выгрузить журнал работы (санитизированный ZIP)",
                   command=self._export_log).pack(anchor="w", padx=12, pady=4)
        C.info_label(f, "Экспорт исключает токены/пароли/ключи/полные account ID и показывает состав перед отправкой (ТЗ Приложение B.4/6).").pack(anchor="w", padx=12, pady=(0, 6))

    def _save_log(self):
        s = self.ctx.log_settings
        s.enabled = self.en_var.get()
        s.categories = [c for c, v in self.cat_vars.items() if v.get()]
        try:
            s.retention_days = int(self.ret_var.get())
        except Exception:
            pass
        try:
            s.quota_gb = float(self.quota_var.get())
        except Exception:
            pass
        self._update_ev_count()

    def _update_ev_count(self):
        n = self.ctx.storage.count_events()
        self.ev_count.config(text=f"Событий в локальной БД: {n}. GB-квота — предупреждение, не блокирует БД.")

    def _export_log(self):
        path = filedialog.asksaveasfilename(defaultextension=".zip", filetypes=[("ZIP", "*.zip")])
        if not path:
            return
        res = lb.export_sanitized_archive(self.ctx.storage, Path(path),
                                          categories=self.ctx.log_settings.categories)
        messagebox.showinfo("Экспорт журнала",
            f"Архив: {res['path']}\nСобытий: {res['events']}, исполнений: {res['fills']}, размер: {res['size']} байт")

    # ---------- БКС ----------
    def _build_bcs(self):
        f = self._bcs_f
        C.info_label(f, "Только авторизация и чтение портфеля. Методы ордеров отсутствуют. Токен хранится ТОЛЬКО в памяти и очищается при выходе.").pack(anchor="w", padx=8, pady=(6, 2))
        ttk.Label(f, text="Refresh-токен БКС:").pack(anchor="w", padx=8, pady=(4, 0))
        self.token_var = tk.StringVar()
        ttk.Entry(f, textvariable=self.token_var, show="*", width=60).pack(anchor="w", padx=8, pady=2)
        bf = ttk.Frame(f); bf.pack(anchor="w", padx=8, pady=2)
        ttk.Button(bf, text="Обменять на access-токен", command=self._exchange).pack(side="left", padx=4)
        ttk.Button(bf, text="Прочитать портфель", command=self._portfolio).pack(side="left", padx=4)
        ttk.Button(bf, text="Очистить секреты", command=self._clear).pack(side="left", padx=4)
        self.bcs_status = ttk.Label(f, text="")
        self.bcs_status.pack(anchor="w", padx=8, pady=2)
        ttk.Label(f, text="Портфель (без секретов):", font=("TkDefaultFont", 10)).pack(anchor="w", padx=8, pady=(6, 0))
        self.pf_txt = C.text_dark(f, height=12)
        self.pf_txt.pack(fill="both", expand=True, padx=8, pady=4)
        ttk.Button(f, text="Запросить write-scope (отдельное подтверждение)",
                   command=self._ask_write).pack(anchor="w", padx=8, pady=(0, 6))

    def _exchange(self):
        tok = self.token_var.get().strip()
        if not tok:
            messagebox.showwarning("Нет токена", "Введите refresh-токен БКС.")
            return
        self.ctx.bcs.set_refresh_token(tok)
        ok = self.ctx.bcs.exchange_token()
        if ok:
            self.bcs_status.config(text="Подключено: access-токен получен (read-only).", foreground="#1b7f3b")
            self.ctx.storage.add_audit("bcs_auth", {"action": "exchange", "ok": True})
        else:
            self.bcs_status.config(text=f"Ошибка: {self.ctx.bcs.last_error}", foreground="#b00020")
            self.ctx.storage.add_audit("bcs_auth", {"action": "exchange", "ok": False})

    def _portfolio(self):
        pf = self.ctx.bcs.get_portfolio()
        self.pf_txt.configure(state="normal"); self.pf_txt.delete("1.0", "end")
        if pf.error:
            self.pf_txt.insert("1.0", "Ошибка: " + pf.error)
            self.bcs_status.config(text="Портфель не получен.", foreground="#b00020")
        else:
            # показываем структуру без секретов
            import json
            safe = json.dumps(pf.raw, ensure_ascii=False, indent=2)[:4000]
            self.pf_txt.insert("1.0", safe + "\n\n(отображается локально; не синхронизируется в отчётную БД в alpha)")
            self.bcs_status.config(text="Портфель получен (локально).", foreground="#1b7f3b")
        self.pf_txt.configure(state="disabled")

    def _clear(self):
        self.ctx.bcs.clear_secrets()
        self.token_var.set("")
        self.pf_txt.configure(state="normal"); self.pf_txt.delete("1.0", "end"); self.pf_txt.configure(state="disabled")
        self.bcs_status.config(text="Секреты очищены из памяти.", foreground="#555")

    def _ask_write(self):
        if messagebox.askyesno("Подтверждение", "Запросить trade-api-write scope? Это расширяет права; "
                                               "реальная торговля всё равно остаётся закрытой до отдельных проверок."):
            self.ctx.bcs.set_write_scope(True)
            messagebox.showinfo("Scope", "Write-scope помечен для запроса. Методы ордеров в alpha отсутствуют.")

    # ---------- Автоматизация ----------
    def _build_auto(self):
        f = self._auto_f
        ttk.Label(f, text="Состояния автоматизации (ТЗ 2.3)", font=("TkDefaultFont", 10, "bold")).pack(anchor="w", padx=8, pady=(6, 2))
        self.auto_var = tk.StringVar(value=self.ctx.automation)
        for st in config.AUTOMATION_STATES:
            rb = ttk.Radiobutton(f, text=st, variable=self.auto_var, value=st, command=self._set_auto)
            rb.pack(anchor="w", padx=16, pady=2)
            if st == "Реальный счёт":
                ttk.Label(f, text="   (закрыт по умолчанию; открывается только после проверок, "
                                  "жёстких лимитов, сверки API и явного подтверждения)", foreground="#8a6d00").pack(anchor="w", padx=32)
        self.live_var = tk.BooleanVar(value=self.ctx.live_account_open)
        self.live_chk = ttk.Checkbutton(f, text="Открыть реальный счёт (требует подтверждения безопасности)",
                                        variable=self.live_var, command=self._toggle_live, state="disabled")
        self.live_chk.pack(anchor="w", padx=16, pady=(8, 2))
        C.info_label(f, "Автоматическая торговля не включается по умолчанию. ВКЛ стратегии = приоритетный "
                       "мониторинг, НЕ разрешение на live-ордера.").pack(anchor="w", padx=16, pady=4)

    def _set_auto(self):
        self.ctx.automation = self.auto_var.get()
        if self.ctx.automation != "Реальный счёт":
            self.ctx.live_account_open = False
            self.live_var.set(False)
            self.live_chk.config(state="disabled")

    def _toggle_live(self):
        if self.live_var.get():
            if messagebox.askyesno("Подтверждение безопасности",
                                   "Открыть реальный счёт? Требуются завершённые проверки, настройка жёстких "
                                   "лимитов, сверка API и безопасный выключатель. Продолжить?"):
                self.ctx.live_account_open = True
                self.ctx.storage.add_audit("live_open", {"confirmed": True})
            else:
                self.live_var.set(False)
                self.ctx.live_account_open = False
        else:
            self.ctx.live_account_open = False

    # ---------- О программе ----------
    def _build_about(self):
        f = self._about_f
        txt = (f"{config.APP_NAME}  v{config.APP_VERSION}\n"
               f"Сборка: {config.BUILD_DATE}\n"
               f"Целевая среда: {config.TARGET_OS}\n"
               f"Брокер/рынок: {config.BROKER_NAME} Trade API — {config.MARKET_NAME} ({config.DEFAULT_BOARD})\n\n"
               "Это проектная спецификация, а не торговая рекомендация. Никакие описанные здесь сигналы "
               "не считаются прибыльными до проверки на данных MOEX с реалистичными издержками и "
               "вневыборочными испытаниями.\n\n"
               "Статус alpha: live-котировки/стакан/лента/свечи не подключены; ордера не отправляются; "
               "UI не показывает фиктивные цены. Методы ордеров намеренно отсутствуют.")
        ttk.Label(f, text=txt, justify="left", wraplength=820, padding=12).pack(anchor="nw")

    def refresh(self):
        self._update_ev_count()
