"""Переиспользуемые GUI-компоненты (Tkinter) — в тёмной теме приложения."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from . import theme as T


class ScrollableFrame(ttk.Frame):
    """Фрейм с вертикальным скроллом (для длинных списков/карточек)."""

    def __init__(self, master, **kwargs):
        super().__init__(master, **kwargs)
        self.canvas = tk.Canvas(self, borderwidth=0, highlightthickness=0, bg=T.BG)
        self.vsb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas)
        self.inner.bind("<Configure>",
                        lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.vsb.pack(side="right", fill="y")

    def scroll_to_top(self):
        self.canvas.yview_moveto(0)


def demo_banner(master, text: str = None) -> tk.Label:
    """Плашка «ДЕМО / НЕ ПОДКЛЮЧЕНО», чтобы не выдавать пустоту за реальные данные."""
    txt = text or ("ДЕМО / НЕ ПОДКЛЮЧЕНО К БКС: данные не являются биржевыми. "
                   "Кнопки не открывают порты и не отправляют поручений.")
    lbl = tk.Label(master, text=txt, foreground=T.ACCENT, background=T.BG_PANEL,
                   relief="solid", borderwidth=1, padx=10, pady=6, wraplength=1000,
                   justify="left", font=("DejaVu Sans", 9, "italic"))
    lbl.pack(fill="x", padx=8, pady=(6, 6))
    return lbl


def status_pill(master, text: str, ok: bool = True) -> tk.Label:
    color = T.GREEN if ok else T.RED
    fg = "#06281c" if ok else "#2a0509"
    return tk.Label(master, text=text, foreground=fg, background=color,
                    padx=12, pady=4, font=("DejaVu Sans", 10, "bold"))


def section_title(master, text: str) -> ttk.Label:
    return ttk.Label(master, text=text, font=("DejaVu Sans", 11, "bold"))


def info_label(master, text: str) -> ttk.Label:
    return ttk.Label(master, text=text, foreground=T.TEXT_MUTED, wraplength=900,
                     font=("DejaVu Sans", 9))


def no_data_label(master, text: str = "НЕТ ДАННЫХ: live-поток БКС не подключён в этой версии (alpha).") -> tk.Label:
    return tk.Label(master, text=text, foreground=T.ACCENT, background=T.BG_PANEL,
                    relief="solid", borderwidth=1, padx=10, pady=8, wraplength=280,
                    justify="left", font=("DejaVu Sans", 8, "italic"))


def header_bar(master, title: str) -> ttk.Label:
    return ttk.Label(master, text=title, font=("DejaVu Sans", 13, "bold"),
                     foreground=T.TEXT, background=T.BG)


def text_dark(master, height=8, **kw) -> tk.Text:
    """Многострочное поле в тёмной теме (только для вывода/просмотра)."""
    txt = tk.Text(master, height=height, wrap="word", background="#0c1016",
                  foreground=T.TEXT, relief="flat", borderwidth=1,
                  insertbackground=T.TEXT, **kw)
    txt.configure(state="disabled")
    return txt
