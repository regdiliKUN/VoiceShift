ACCENT = "#8B5CF6"
ACCENT2 = "#06B6D4"
BG = "#0E1016"
PANEL = "#161922"
PANEL2 = "#1D212D"
BORDER = "#2A2F3D"
TEXT = "#E7E9EE"
MUTED = "#8E95A6"
OK = "#34D399"
WARN = "#FBBF24"
ERR = "#F87171"

QSS = f"""
* {{ font-family: "Microsoft YaHei UI", "Segoe UI"; font-size: 13px; color: {TEXT}; }}
QMainWindow, QWidget#root {{ background: {BG}; }}
QWidget#page {{ background: {BG}; }}
QLabel#h1 {{ font-size: 20px; font-weight: 700; }}
QLabel#h2 {{ font-size: 14px; font-weight: 600; color: {TEXT}; }}
QLabel#muted, QLabel[muted="true"] {{ color: {MUTED}; }}
QLabel#brand {{ font-size: 17px; font-weight: 800; }}
QFrame#card {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 12px; }}
QFrame#sidebar {{ background: #11131A; border-right: 1px solid {BORDER}; }}

QListWidget#nav {{ background: transparent; border: none; outline: none; }}
QListWidget#nav::item {{ padding: 11px 14px; margin: 2px 8px; border-radius: 8px; color: {MUTED}; }}
QListWidget#nav::item:hover {{ background: {PANEL2}; color: {TEXT}; }}
QListWidget#nav::item:selected {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #3B2A6E, stop:1 #173B4A);
    color: white; font-weight: 600; }}

QPushButton {{ background: {PANEL2}; border: 1px solid {BORDER}; border-radius: 8px; padding: 7px 14px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background: #262B3A; }}
QPushButton:disabled {{ color: #5B6070; border-color: #232733; }}
QPushButton#primary {{ border: none; color: white; font-weight: 700; font-size: 15px; padding: 12px 22px;
    background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {ACCENT}, stop:1 {ACCENT2}); border-radius: 10px; }}
QPushButton#primary:hover {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #9D74FF, stop:1 #22CCE6); }}
QPushButton#primary[active="true"] {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #EF4444, stop:1 #F97316); }}

QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{ background: {PANEL2}; border: 1px solid {BORDER};
    border-radius: 7px; padding: 6px 9px; selection-background-color: {ACCENT}; }}
QComboBox:hover, QLineEdit:focus, QSpinBox:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {PANEL2}; border: 1px solid {BORDER}; selection-background-color: #3B2A6E; outline: none; }}

QSlider::groove:horizontal {{ height: 6px; background: #2A2F3D; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {ACCENT}, stop:1 {ACCENT2}); border-radius: 3px; }}
QSlider::handle:horizontal {{ background: white; width: 16px; height: 16px; margin: -5px 0; border-radius: 8px; }}

QCheckBox::indicator, QRadioButton::indicator {{ width: 16px; height: 16px; }}
QCheckBox::indicator {{ border: 1px solid {BORDER}; border-radius: 4px; background: {PANEL2}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}

QProgressBar {{ background: {PANEL2}; border: none; border-radius: 5px; height: 10px; text-align: center; font-size: 11px; }}
QProgressBar::chunk {{ border-radius: 5px; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {ACCENT}, stop:1 {ACCENT2}); }}

QTableWidget {{ background: {PANEL}; border: none; gridline-color: {BORDER}; }}
QHeaderView::section {{ background: {PANEL2}; border: none; padding: 6px; color: {MUTED}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: #2E3342; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QToolTip {{ background: {PANEL2}; color: {TEXT}; border: 1px solid {BORDER}; padding: 5px; }}
QMessageBox {{ background: {PANEL}; }}
"""
