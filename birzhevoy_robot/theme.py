"""Тема оформления: цвета, шрифты, размеры.

Одно место, где задан вид приложения. Виджеты не задают цвета у себя —
иначе тёмная тема расползается на десяток оттенков.
"""

from __future__ import annotations

from PyQt5.QtGui import QColor, QFont

BG = "#12161c"
PANEL = "#181e26"
PANEL_ALT = "#1e2530"
BORDER = "#2a3340"
TEXT = "#e6ecf3"
TEXT_DIM = "#8b98a8"
UP = "#2ecc71"
DOWN = "#ff5c5c"
ACCENT = "#4a9eff"
WARN = "#ffb020"
SELL = DOWN
BUY = UP
CHIP_SELL_BG = "#4a1f26"
CHIP_BUY_BG = "#153a26"


def color(value: str) -> QColor:
    return QColor(value)


def mono(size: int = 10, bold: bool = False) -> QFont:
    font = QFont("DejaVu Sans Mono", size)
    font.setStyleHint(QFont.Monospace)
    font.setBold(bold)
    return font


def app_font(size: int = 10, bold: bool = False) -> QFont:
    font = QFont("DejaVu Sans", size)
    font.setBold(bold)
    return font


STYLESHEET = f"""
QWidget {{ background: {BG}; color: {TEXT}; font-family: "DejaVu Sans"; font-size: 13px; }}
QGroupBox {{ border: 1px solid {BORDER}; border-radius: 8px; margin-top: 14px;
            background: {PANEL}; padding: 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {TEXT_DIM}; }}
QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 8px; background: {PANEL}; }}
QTabBar::tab {{ background: {PANEL_ALT}; color: {TEXT_DIM}; padding: 7px 18px;
               border: 1px solid {BORDER}; border-bottom: none;
               border-top-left-radius: 6px; border-top-right-radius: 6px; }}
QTabBar::tab:selected {{ background: {PANEL}; color: {TEXT}; }}
QPushButton {{ background: {PANEL_ALT}; border: 1px solid {BORDER}; border-radius: 6px;
              padding: 7px 12px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:disabled {{ color: #5b6675; border-color: #232b36; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: #0e1319; border: 1px solid {BORDER}; border-radius: 6px;
    padding: 5px 7px; selection-background-color: {ACCENT}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border-color: {ACCENT}; }}
QTableWidget, QTableView {{ background: {PANEL}; gridline-color: {BORDER};
    border: 1px solid {BORDER}; border-radius: 6px; alternate-background-color: {PANEL_ALT}; }}
QHeaderView::section {{ background: {PANEL_ALT}; color: {TEXT_DIM}; border: none;
    border-bottom: 1px solid {BORDER}; padding: 5px; }}
QListWidget {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 6px; }}
QSplitter::handle {{ background: {BORDER}; }}
QSplitter::handle:hover {{ background: {ACCENT}; }}
QScrollBar:vertical {{ background: {PANEL}; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #35404f; border-radius: 5px; min-height: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QStatusBar {{ color: {TEXT_DIM}; border-top: 1px solid {BORDER}; }}
QLabel#title {{ font-size: 15px; font-weight: bold; }}
QLabel#dim {{ color: {TEXT_DIM}; }}
"""
