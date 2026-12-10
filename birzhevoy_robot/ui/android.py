"""Экран «Связь с Android» (ТЗ 2.4 / 2.5 / Приложение A).

На компьютере Kali — кнопка «Запуск сервера» и явные состояния (выключен /
запускается / работает / ошибка), адрес подключения, счётчик сопряжённых устройств
и отзыв доступа. После запуска — QR/одноразовый код сопряжения. Телефон — отдельный
клиент управления (экран с кнопкой «Присоединиться к серверу»). Ключ БКС остаётся на
desktop и НИКОГДА не передаётся Android-клиенту.

ВНИМАНИЕ: это ДЕМО-заглушка. Кнопки не открывают порт и не передают команд. Настоящий
сервер должен работать поверх VPN с защищённым транспортом и аутентификацией (ТЗ 2.4).
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk, messagebox

from .. import config
from ..ui import components as C


class AndroidView(ttk.Frame):
    def __init__(self, master, ctx, **kwargs):
        super().__init__(master, **kwargs)
        self.ctx = ctx
        C.demo_banner(self, "ДЕМО/ЗАГЛУШКА: кнопки не открывают порт и не передают команд. "
                            "Настоящий сервер — поверх VPN с защищённым транспортом (ТЗ 2.4).")
        ttk.Label(self, text="Связь с Android", font=("TkDefaultFont", 12, "bold")).pack(anchor="w", padx=8, pady=(4, 2))

        # desktop-узел
        desktop = ttk.LabelFrame(self, text="Kali Linux — главный узел")
        desktop.pack(fill="x", padx=8, pady=4)
        self.state_lbl = C.status_pill(desktop, self.ctx.android.status_text, ok=False)
        self.state_lbl.pack(anchor="w", padx=8, pady=4)
        self.addr_lbl = ttk.Label(desktop, text=f"VPN-адрес: {self.ctx.android.vpn_address} (проектный, настроить отдельно)")
        self.addr_lbl.pack(anchor="w", padx=8)
        self.dev_lbl = ttk.Label(desktop, text="Сопряжённых устройств: 0")
        self.dev_lbl.pack(anchor="w", padx=8)

        btns = ttk.Frame(desktop)
        btns.pack(anchor="w", padx=8, pady=6)
        ttk.Button(btns, text="Запуск сервера", command=self._start).pack(side="left", padx=4)
        ttk.Button(btns, text="Остановить", command=self._stop).pack(side="left", padx=4)
        ttk.Button(btns, text="Отозвать доступ", command=self._revoke).pack(side="left", padx=4)

        self.pair_frame = ttk.LabelFrame(self, text="Сопряжение (одноразовый код + QR)")
        self.pair_frame.pack(fill="x", padx=8, pady=4)
        self.pair_lbl = ttk.Label(self.pair_frame, text="Сервер не запущен — код сопряжения недоступен.",
                                  foreground="#8a6d00")
        self.pair_lbl.pack(anchor="w", padx=8, pady=6)

        # телефон-клиент (макет)
        phone = ttk.LabelFrame(self, text="Android-клиент (макет экрана)")
        phone.pack(fill="both", expand=True, padx=8, pady=4)
        ttk.Label(phone, text="Команды телефона (макет):").pack(anchor="w", padx=8, pady=(4, 0))
        self.phone_cmds = ["Статус сервера/соединения", "Выбор инструмента/стратегии",
                           "ВКЛ/ВЫКЛ стратегии", "Просмотр сигналов и журнала",
                           "Остановка автоматизации"]
        for c in self.phone_cmds:
            ttk.Label(phone, text="• " + c, foreground="#444").pack(anchor="w", padx=16)
        ttk.Button(phone, text="Присоединиться к серверу", command=self._join_demo).pack(anchor="w", padx=16, pady=6)
        C.info_label(phone, "«Остановить торговлю»: запрет новых авто-входов, отмена входных заявок робота, "
                           "сохранение защитных стопов и открытых позиций (ТЗ 2.4).").pack(anchor="w", padx=16, pady=(0, 6))

    def _start(self):
        self.ctx.android.start_server()
        self.ctx.storage.add_audit("android_server", {"action": "start", "demo": True})
        self._update()

    def _stop(self):
        self.ctx.android.stop_server()
        self._update()

    def _revoke(self):
        if self.ctx.android.paired_devices:
            d = self.ctx.android.paired_devices.pop()
            self.ctx.android.revoke_device(d)
        self.ctx.storage.add_audit("android_revoke", {"demo": True})
        self._update()

    def _join_demo(self):
        messagebox.showinfo("Демо", "Макет: телефон сканирует QR или вводит адрес+код. "
                                    "Реальное подключение — через VPN к локальному control server (ТЗ 2.4).")

    def _update(self):
        st = self.ctx.android.status_text
        self.state_lbl.config(text=st, background="#e6f4ea" if st == "работает" else "#fdecea")
        self.dev_lbl.config(text=f"Сопряжённых устройств: {len(self.ctx.android.paired_devices)}")
        if self.ctx.android.pairing:
            p = self.ctx.android.pairing
            payload = self.ctx.android.qr_payload()
            self.pair_lbl.config(text=f"Код сопряжения: {p.code}\nQR-полезная нагрузка: {payload}\n"
                                      f"(VPN {p.vpn_address}; код одноразовый, короткоживущий)")
            # попытка отрисовать QR (если есть lib), иначе текст
            try:
                import qrcode  # type: ignore
                from PIL import ImageTk
                from .. import android_link as al
                from pathlib import Path
                path = al.render_qr(payload, out_path=str(config.LOG_DIR / "pair_qr.png"))
                if path:
                    img = ImageTk.PhotoImage(file=path)
                    if hasattr(self, "qr_img"):
                        self.qr_img.config(image=img); self.qr_img.image = img
                    else:
                        self.qr_img = ttk.Label(self.pair_frame, image=img)
                        self.qr_img.image = img
                        self.qr_img.pack(anchor="w", padx=8, pady=4)
            except Exception:
                pass
        else:
            self.pair_lbl.config(text="Сервер не запущен — код сопряжения недоступен.")

    def refresh(self):
        self._update()
