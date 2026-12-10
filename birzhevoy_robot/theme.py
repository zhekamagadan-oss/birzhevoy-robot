"""Тёмная тема приложения (Qt Style Sheets)."""

from __future__ import annotations

from PyQt5.QtGui import QColor, QFont, QPalette
from PyQt5.QtCore import Qt

BG = "#12151c"
PANEL = "#1a1f29"
PANEL_ALT = "#212836"
BORDER = "#2b3444"
TEXT = "#dbe3ef"
MUTED = "#8896ab"
ACCENT = "#3b82f6"
BUY = "#16c784"
SELL = "#f6465d"
WARN = "#f0b90b"
GRID = "#232b39"

QSS = f"""
* {{
    font-family: "DejaVu Sans", "Noto Sans", "Segoe UI", sans-serif;
    font-size: 13px;
    color: {TEXT};
}}
QWidget {{ background-color: transparent; }}
QMainWindow, QDialog, QWidget#Root {{ background-color: {BG}; }}
QLabel {{ color: {TEXT}; background: transparent; }}
QCheckBox, QRadioButton {{ color: {TEXT}; spacing: 8px; }}

QFrame#Card, QFrame#Panel {{
    background-color: {PANEL};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QLabel#CardTitle {{
    color: {MUTED};
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 1px;
}}
QLabel#PageTitle {{ font-size: 19px; font-weight: 700; }}
QLabel#Muted {{ color: {MUTED}; }}
QLabel#Big {{ font-size: 26px; font-weight: 700; }}
QLabel#Buy {{ color: {BUY}; font-weight: 700; }}
QLabel#Sell {{ color: {SELL}; font-weight: 700; }}
QLabel#Warn {{ color: {WARN}; }}
QLabel#Chip {{
    color: {MUTED};
    background: {PANEL_ALT};
    border: 1px solid {BORDER};
    border-radius: 10px;
    padding: 2px 10px;
}}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {{
    background-color: {PANEL_ALT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 6px 8px;
    selection-background-color: {ACCENT};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1px solid {ACCENT};
}}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{
    color: {MUTED};
    background-color: #1a1f28;
}}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background: {PANEL};
    border: 1px solid {BORDER};
    selection-background-color: {ACCENT};
    outline: none;
}}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    width: 16px; background: {BORDER}; border: none;
}}

QPushButton {{
    background-color: {PANEL_ALT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 7px 14px;
}}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background-color: #2a3446; }}
QPushButton:disabled {{ color: #5c687c; border-color: #232a38; }}
QPushButton#BuyButton {{
    background-color: {BUY}; color: #06220f; border: none; font-weight: 700;
}}
QPushButton#BuyButton:disabled {{ background-color: #1d3a2c; color: #6f9182; }}
QPushButton#SellButton {{
    background-color: {SELL}; color: #2a0507; border: none; font-weight: 700;
}}
QPushButton#SellButton:disabled {{ background-color: #3d1b22; color: #a38188; }}
/* направление, выбранное сейчас: активная кнопка ярче, вторая приглушена */
QPushButton#BuyButtonActive {{
    background-color: {BUY}; color: #06220f; border: 2px solid #7ef0bd; border-radius: 6px;
    font-weight: 800;
}}
QPushButton#SellButtonActive {{
    background-color: {SELL}; color: #2a0507; border: 2px solid #ff9aa7; border-radius: 6px;
    font-weight: 800;
}}
QPushButton#Primary {{
    background-color: {ACCENT}; color: #ffffff; border: none; font-weight: 600;
}}
QPushButton#Primary:disabled {{ background-color: #22344f; color: #7f92ad; }}
QPushButton#Link {{ border: none; background: transparent; color: {ACCENT}; padding: 2px; }}
QPushButton#Link:hover {{ text-decoration: underline; }}

QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 8px; background: {PANEL}; top: -1px; }}
QTabBar::tab {{
    background: transparent; color: {MUTED}; padding: 8px 16px;
    border-bottom: 2px solid transparent;
}}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover {{ color: {TEXT}; }}

QTableView, QTreeView, QListWidget {{
    background-color: {PANEL};
    alternate-background-color: {PANEL_ALT};
    border: 1px solid {BORDER};
    border-radius: 8px;
    gridline-color: {GRID};
    selection-background-color: {PANEL_ALT};
    selection-color: {TEXT};
    outline: none;
}}
QListWidget::item {{ padding: 6px 8px; border-bottom: 1px solid #1e2431; }}
QListWidget::item:selected {{ background: {PANEL_ALT}; border-left: 3px solid {ACCENT}; }}
QHeaderView::section {{
    background-color: {PANEL_ALT};
    color: {MUTED};
    padding: 6px 8px;
    border: none;
    border-bottom: 1px solid {BORDER};
    font-size: 11px;
    font-weight: 600;
}}
QTableCornerButton::section {{ background: {PANEL_ALT}; border: none; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 5px; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: #3a465a; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 5px; min-width: 24px; }}

QSplitter::handle {{ background: transparent; }}
QStatusBar {{ background: {PANEL}; border-top: 1px solid {BORDER}; color: {MUTED}; }}
QStatusBar QLabel {{ color: {MUTED}; }}
QToolTip {{
    background-color: {PANEL_ALT}; color: {TEXT};
    border: 1px solid {BORDER}; padding: 4px 6px;
}}
QCheckBox::indicator {{
    width: 15px; height: 15px; border-radius: 4px;
    border: 1px solid {BORDER}; background: {PANEL_ALT};
}}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QMenu {{ background: {PANEL}; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 4px; }}
QMenu::item:selected {{ background: {ACCENT}; }}
"""


def apply_theme(app) -> None:
    app.setStyle("Fusion")
    palette = QPalette()
    # Красим все группы (активная/неактивная/отключённая), иначе при неактивном
    # окне Qt берёт светлые цвета из стандартной палитры Fusion.
    for group in (QPalette.Active, QPalette.Inactive, QPalette.Disabled):
        disabled = group is QPalette.Disabled
        text_color = QColor(MUTED) if disabled else QColor(TEXT)
        palette.setColor(group, QPalette.Window, QColor(BG))
        palette.setColor(group, QPalette.WindowText, text_color)
        palette.setColor(group, QPalette.Base, QColor(PANEL_ALT))
        palette.setColor(group, QPalette.AlternateBase, QColor(PANEL))
        palette.setColor(group, QPalette.Text, text_color)
        palette.setColor(group, QPalette.Button, QColor(PANEL_ALT))
        palette.setColor(group, QPalette.ButtonText, text_color)
        palette.setColor(group, QPalette.Highlight, QColor(ACCENT))
        palette.setColor(group, QPalette.HighlightedText, QColor("#ffffff"))
        palette.setColor(group, QPalette.ToolTipBase, QColor(PANEL_ALT))
        palette.setColor(group, QPalette.ToolTipText, QColor(TEXT))
        palette.setColor(group, QPalette.PlaceholderText, QColor(MUTED))
        palette.setColor(group, QPalette.BrightText, QColor("#ffffff"))
    app.setPalette(palette)
    app.setStyleSheet(QSS)

    font = QFont("DejaVu Sans", 10)
    app.setFont(font)


def mono_font(size: int = 10, bold: bool = False) -> QFont:
    font = QFont("DejaVu Sans Mono", size)
    if bold:
        font.setBold(True)
    font.setStyleHint(QFont.Monospace)
    return font


ALIGN_RIGHT = Qt.AlignRight | Qt.AlignVCenter
ALIGN_LEFT = Qt.AlignLeft | Qt.AlignVCenter
