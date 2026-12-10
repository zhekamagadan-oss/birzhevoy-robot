"""Тёмная «терминальная» тема Tkinter (clam) для «Биржевой робот».

Единая палитра и настройка стилей виджетов, чтобы приложение выглядело как
полноценная настольная торговая программа, а не пустой макет.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

# Палитра (тёмный терминал)
BG = "#11151c"
BG_PANEL = "#1b212b"
BG_HEADER = "#0d1117"
BG_SIDEBAR = "#0d1117"
BORDER = "#2a3340"
TEXT = "#e6e9ef"
TEXT_MUTED = "#8b98a9"
ACCENT = "#f0b90b"          # янтарный (режим read-only / акцент)
GREEN = "#2ebd85"          # рост / buy
RED = "#f6465d"            # падение / sell
BLUE = "#4a90d9"
HOVER = "#222b38"
SELECTED = "#1f2a3a"

FONT = ("DejaVu Sans", 10) if True else None  # Tk сам выберет доступный


def apply_theme(root: tk.Tk) -> ttk.Style:
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass

    style.configure(".", background=BG, foreground=TEXT, font=FONT)
    style.configure("TFrame", background=BG)
    style.configure("TLabel", background=BG, foreground=TEXT)
    style.configure("TCheckbutton", background=BG, foreground=TEXT, font=FONT)
    style.configure("TRadiobutton", background=BG, foreground=TEXT, font=FONT)

    style.configure("TNotebook", background=BG, borderwidth=0)
    style.configure("TNotebook.Tab", background=BG_PANEL, foreground=TEXT_MUTED,
                    padding=(12, 7), font=("DejaVu Sans", 9, "bold"))
    style.map("TNotebook.Tab", background=[("selected", BG_PANEL)],
              foreground=[("selected", TEXT)])

    style.configure("TLabelframe", background=BG, foreground=TEXT,
                    bordercolor=BORDER, relief="groove")
    style.configure("TLabelframe.Label", background=BG, foreground=TEXT,
                    font=("DejaVu Sans", 10, "bold"))

    style.configure("TButton", background=BG_PANEL, foreground=TEXT,
                    bordercolor=BORDER, relief="flat", padding=(12, 6),
                    font=("DejaVu Sans", 9, "bold"))
    style.map("TButton", background=[("active", HOVER), ("pressed", BG_HEADER)],
              foreground=[("active", TEXT)])

    style.configure("TEntry", fieldbackground=BG_PANEL, foreground=TEXT,
                    bordercolor=BORDER, insertcolor=TEXT, padding=4)
    style.configure("TCombobox", fieldbackground=BG_PANEL, foreground=TEXT,
                    bordercolor=BORDER, arrowcolor=TEXT, padding=4)
    style.map("TCombobox", fieldbackground=[("readonly", BG_PANEL)])

    style.configure("Treeview", background=BG_PANEL, foreground=TEXT,
                    fieldbackground=BG_PANEL, bordercolor=BORDER, rowheight=24,
                    font=("DejaVu Sans", 9))
    style.configure("Treeview.Heading", background=BG_HEADER, foreground=TEXT,
                    font=("DejaVu Sans", 9, "bold"))
    style.map("Treeview", background=[("selected", SELECTED)],
              foreground=[("selected", TEXT)])

    style.configure("TScrollbar", background=BG_PANEL, troughcolor=BG, bordercolor=BG)
    style.configure("Vertical.TScrollbar", background=BG_PANEL, troughcolor=BG)
    style.configure("Horizontal.TScrollbar", background=BG_PANEL, troughcolor=BG)

    # боковая навигация
    style.configure("Nav.TButton", background=BG_SIDEBAR, foreground=TEXT_MUTED,
                    anchor="w", padding=(16, 11), borderwidth=0,
                    font=("DejaVu Sans", 10, "bold"))
    style.map("Nav.TButton", background=[("active", HOVER)],
              foreground=[("active", TEXT)])

    style.configure("Primary.TButton", background=GREEN, foreground="#06281c",
                    borderwidth=0, padding=(14, 7), font=("DejaVu Sans", 10, "bold"))
    style.map("Primary.TButton", background=[("active", "#36d89a"),
                                             ("pressed", "#1f9e6e")])

    style.configure("Danger.TButton", background=RED, foreground="#2a0509",
                    borderwidth=0, padding=(12, 6), font=("DejaVu Sans", 9, "bold"))

    root.configure(bg=BG)
    return style
