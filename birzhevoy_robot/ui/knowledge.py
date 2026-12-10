"""Экран «Библиотека знаний» (ТЗ 2.2 / раздел 4).

Список вопросов с раскрывающейся стрелкой и подробным ответом: что измеряет робот,
как строится гипотеза, какие данные нужны, в каких случаях признак нестабилен, что
проверено исследованиями и где вывод нельзя переносить на MOEX без теста. У каждой
записи — источники, дата/версия и маркировка уровня доказательности. Раскрытие
мышью и клавиатурой (ТЗ 8)."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .. import knowledge as kn
from ..ui import components as C

_EVIDENCE_RU = {
    "research": "исследование (ограниченная выборка, перенос на MOEX не доказан)",
    "concept": "концепт (нужна вневыборочная проверка на MOEX)",
    "conflicting": "противоречивые источники (поддержка не установлена)",
}


class KnowledgeView(ttk.Frame):
    def __init__(self, master, ctx, **kwargs):
        super().__init__(master, **kwargs)
        self.ctx = ctx
        ttk.Label(self, text="Библиотека знаний / гипотез", font=("TkDefaultFont", 12, "bold")).pack(anchor="w", padx=8, pady=(6, 2))
        C.info_label(self, "Карточки — будущие признаки, не автоматические обещания прибыли. Раскройте карточку кликом или Enter/Space.").pack(anchor="w", padx=8)
        self.scroll = C.ScrollableFrame(self)
        self.scroll.pack(fill="both", expand=True, padx=8, pady=4)
        self._cards = []
        self._build_cards()

    def _build_cards(self):
        for card in kn.get_cards():
            var = tk.BooleanVar()
            f = ttk.LabelFrame(self.scroll.inner, text=card.title)
            f.pack(fill="x", padx=4, pady=4)
            hdr = ttk.Frame(f)
            hdr.pack(fill="x", padx=6, pady=2)
            arrow = ttk.Label(hdr, text="▶", width=3, cursor="hand2")
            arrow.pack(side="left")
            ttk.Label(hdr, text=card.title, font=("TkDefaultFont", 10, "bold")).pack(side="left", padx=4)
            ev = _EVIDENCE_RU.get(card.evidence, card.evidence)
            ttk.Label(hdr, text=f"[{ev}]", foreground="#8a6d00").pack(side="right")
            summ = ttk.Label(f, text=card.summary, wraplength=860, justify="left")
            summ.pack(anchor="w", padx=6, pady=2)
            detail = ttk.Frame(f)
            # контент деталей
            d = tk.Text(detail, height=10, wrap="word", state="disabled", background="#0c1016",
                        foreground="#e6e9ef", relief="flat", insertbackground="#e6e9ef")
            d.insert("1.0",
                     f"{card.detail}\n\n"
                     f"Уровень доказательности: {ev}\n"
                     f"Версия карточки: {card.version}\n"
                     f"Оговорка о переносимости: {card.transfer_caveat}\n\n"
                     f"Источники:\n" + "\n".join(f"  • {kn.SOURCES.get(s, s)}" for s in card.sources))
            d.configure(state="disabled")
            d.pack(fill="both", expand=True, padx=6, pady=4)

            def toggle(*_e, v=var, det=detail, ar=arrow):
                v.set(not v.get())
                if v.get():
                    det.pack(fill="both", expand=True, padx=6, pady=2)
                    ar.config(text="▼")
                else:
                    det.forget()
                    ar.config(text="▶")

            arrow.bind("<Button-1>", toggle)
            summ.bind("<Button-1>", toggle)
            f.bind("<Enter>", lambda e: f.focus_set())
            f.bind("<KeyPress-Return>", toggle)
            f.bind("<KeyPress-space>", toggle)
            f.config(takefocus=1)
            self._cards.append((f, var, detail, arrow))

    def refresh(self):
        pass
