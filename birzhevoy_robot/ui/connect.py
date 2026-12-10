"""Диалог подключения к БКС (ТЗ 2.2/3/10.8).

Локальный ввод refresh-токена (хранится только в памяти), обмен на access по HTTPS и
чтение портфеля. Клиент НЕ содержит методов ордеров. Диалог делает запрос токена
очевидным и показывает статус подключения.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk, messagebox

from ..ui import theme as T


class ConnectDialog(tk.Toplevel):
    def __init__(self, parent, ctx, on_connected=None):
        super().__init__(parent)
        self.ctx = ctx
        self.on_connected = on_connected
        self.title("Подключение к БКС Trade API")
        self.geometry("520x300")
        self.configure(bg=T.BG)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        ttk.Label(self, text="Подключение к брокеру (БКС Trade API)",
                  font=("DejaVu Sans", 12, "bold")).pack(anchor="w", padx=16, pady=(14, 4))
        ttk.Label(self,
                  text="Введите refresh-токен. Он хранится ТОЛЬКО в памяти и очищается при выходе. "
                       "Приложение не содержит методов ордеров — только авторизация и чтение портфеля.",
                  foreground=T.TEXT_MUTED, wraplength=470).pack(anchor="w", padx=16, pady=(0, 8))

        f = ttk.Frame(self); f.pack(fill="x", padx=16)
        ttk.Label(f, text="Refresh-токен:").pack(anchor="w")
        self.token = tk.StringVar()
        ttk.Entry(f, textvariable=self.token, show="*", width=60).pack(fill="x", pady=4)

        f2 = ttk.Frame(self); f2.pack(fill="x", padx=16, pady=4)
        ttk.Label(f2, text="Client ID (опц.):").pack(side="left")
        self.cid = tk.StringVar(); ttk.Entry(f2, textvariable=self.cid, width=22).pack(side="left", padx=4)
        ttk.Label(f2, text="Client secret (опц.):").pack(side="left", padx=(10, 0))
        self.csec = tk.StringVar(); ttk.Entry(f2, textvariable=self.csec, show="*", width=22).pack(side="left", padx=4)

        self.status = ttk.Label(self, text="", foreground=T.TEXT_MUTED)
        self.status.pack(anchor="w", padx=16, pady=(8, 4))

        btns = ttk.Frame(self); btns.pack(anchor="e", padx=16, pady=(4, 12))
        ttk.Button(btns, text="Отмена", command=self.destroy).pack(side="left", padx=6)
        ttk.Button(btns, text="Подключить", style="Primary.TButton",
                   command=self._connect).pack(side="left")

    def _connect(self):
        tok = self.token.get().strip()
        if not tok:
            self.status.config(text="Введите refresh-токен.", foreground=T.RED)
            return
        self.status.config(text="Обмен токенов…", foreground=T.TEXT_MUTED)
        self.update_idletasks()
        self.ctx.bcs.set_refresh_token(tok)
        ok = self.ctx.bcs.exchange_token()
        if ok:
            self.ctx.storage.add_audit("bcs_auth", {"action": "exchange", "ok": True})
            self.status.config(text="Подключено (read-only).", foreground=T.GREEN)
            if self.on_connected:
                self.on_connected()
            self.after(800, self.destroy)
        else:
            self.ctx.storage.add_audit("bcs_auth", {"action": "exchange", "ok": False})
            self.status.config(text=f"Ошибка: {self.ctx.bcs.last_error}", foreground=T.RED)
            messagebox.showerror("Не удалось подключиться", self.ctx.bcs.last_error or "неизвестная ошибка")
