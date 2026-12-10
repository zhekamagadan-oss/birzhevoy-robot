"""Тема терминала: спокойный графит, чёткие уровни и контрастные стороны."""

APP_QSS = r"""
* { font-family: "Inter", "Noto Sans", "Segoe UI", sans-serif; font-size: 12px; }
QMainWindow, QWidget { background: #10141d; color: #e7edf6; }
QWidget#Root { background: #0d1118; }
QFrame#Card, QFrame.Card { background: #151b27; border: 1px solid #252d3d; border-radius: 9px; }
QFrame#PanelHeader { background: transparent; border: none; }
QLabel { background: transparent; }
QLabel[class="muted"] { color: #8f9bad; }
QLabel[class="eyebrow"] { color: #8591a4; font-size: 10px; font-weight: 700; letter-spacing: 1px; }
QLabel[class="metric"] { color: #f4f7fb; font-size: 16px; font-weight: 700; }
QLabel.green { color: #26c695; }
QLabel.red { color: #f15d75; }
QLabel.blue { color: #68a2ff; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
  background: #202836; border: 1px solid #2c3648; border-radius: 6px;
  padding: 7px 9px; color: #e7edf6; selection-background-color: #336ee8;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus { border: 1px solid #4e8cff; }
QLineEdit::placeholder { color: #687588; }
QComboBox::drop-down { border: 0; width: 22px; }
QComboBox QAbstractItemView { background: #202836; border: 1px solid #334055; selection-background-color: #2b3c58; }
QPushButton {
  background: #242d3c; color: #d9e1eb; border: 1px solid #303b4e;
  border-radius: 6px; padding: 7px 12px; font-weight: 600;
}
QPushButton:hover { background: #2b3749; border-color: #44536a; }
QPushButton:pressed { background: #1c2532; }
QPushButton:disabled { background: #202631; color: #667182; border-color: #2a303a; }
QPushButton#PrimaryButton { background: #256ee8; border-color: #357df1; color: white; }
QPushButton#PrimaryButton:hover { background: #347cf0; }
QPushButton#BuyButton { background: #14b883; border-color: #1ac892; color: #071710; font-size: 13px; font-weight: 800; }
QPushButton#BuyButton:hover { background: #29cf9c; }
QPushButton#SellButton { background: #e94e68; border-color: #ff647b; color: white; font-size: 13px; font-weight: 800; }
QPushButton#SellButton:hover { background: #f45c75; }
QPushButton#SideBuy { color: #26c695; }
QPushButton#SideSell { color: #f15d75; }
QPushButton#ActiveBuy { background: #123c36; color: #43ddb0; border-color: #24866d; }
QPushButton#ActiveSell { background: #45232e; color: #ff7b8f; border-color: #9d4054; }
QPushButton#TabButton { background: transparent; border: 0; border-radius: 0; color: #8994a5; padding: 11px 14px; }
QPushButton#TabButton:checked { color: #edf3fb; border-bottom: 2px solid #458aff; }
QPushButton#TimeframeButton { min-width: 36px; padding: 5px 7px; background: #1d2532; color: #aeb9c8; }
QPushButton#TimeframeActive { min-width: 36px; padding: 5px 7px; background: #243858; color: #8fb8ff; border-color: #426aa6; }
QCheckBox { spacing: 7px; color: #b7c0cf; }
QCheckBox::indicator { width: 14px; height: 14px; }
QCheckBox::indicator:unchecked { background: #202836; border: 1px solid #435066; border-radius: 3px; }
QCheckBox::indicator:checked { background: #347cf0; border: 1px solid #347cf0; border-radius: 3px; }
QTableWidget, QTreeWidget, QListWidget {
  background: #151b27; alternate-background-color: #171e2b; border: 0; gridline-color: #202838;
  selection-background-color: #263852; selection-color: #f3f7fc; outline: none;
}
QHeaderView::section { background: #171e2a; color: #8592a5; border: 0; border-bottom: 1px solid #293244; padding: 8px 7px; font-size: 10px; font-weight: 700; }
QTableWidget::item { padding: 5px 7px; border-bottom: 1px solid #202734; }
QScrollBar:vertical { width: 8px; background: transparent; margin: 0; }
QScrollBar::handle:vertical { background: #354054; border-radius: 4px; min-height: 25px; }
QScrollBar::handle:vertical:hover { background: #506079; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QTabWidget::pane { border: 1px solid #252d3d; border-radius: 7px; top: -1px; background: #151b27; }
QTabBar::tab { background: transparent; color: #8592a5; border: 0; padding: 8px 14px; margin-right: 4px; }
QTabBar::tab:selected { color: #eef4fb; border-bottom: 2px solid #458aff; }
QSplitter::handle { background: #0d1118; }
QSplitter::handle:horizontal { width: 5px; }
QSplitter::handle:vertical { height: 5px; }
QStatusBar { background: #111722; color: #9ba6b6; border-top: 1px solid #252d3d; }
QToolTip { background: #242d3b; color: #f3f7fc; border: 1px solid #4b596d; padding: 5px; }
"""
