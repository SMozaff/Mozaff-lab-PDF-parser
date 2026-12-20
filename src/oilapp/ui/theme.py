"""Design tokens and the Qt stylesheet, taken from the Mozaff PDF Parser UI
reference sheet (palette, typography, components). One place to change look
and feel; widgets pick it up automatically via apply(app).

Tokens (reference sheet):
  Primary #0A84FF (blue)      Secondary #00D1B2 (teal)   Accent #1E88E5 (cyan)
  Surface #FFFFFF             Background #F5F8FF (light)
  Text primary #0B1F44 (navy) Text secondary #64748B (slate)
  Success / Warning / Error / Info: green / amber / red / blue pills
Typography: Inter. H1 24 bold, H2 18 semibold, Body 14 regular,
Caption 12 regular, Button 14 medium.
"""

PRIMARY = "#0A84FF"
SECONDARY = "#00D1B2"
ACCENT = "#1E88E5"
SURFACE = "#FFFFFF"
BACKGROUND = "#F5F8FF"
TEXT_PRIMARY = "#0B1F44"
TEXT_SECONDARY = "#64748B"
BORDER = "#D6E2F5"
SUCCESS = "#1B9E5A"
WARNING = "#E09A00"
ERROR = "#D7372F"
INFO = "#1E88E5"

FONT_FAMILY = "Inter"
FONT_FALLBACK = "Inter, Segoe UI, Noto Sans, DejaVu Sans, sans-serif"

QSS = f"""
* {{
    font-family: {FONT_FALLBACK};
    font-size: 14px;
    color: {TEXT_PRIMARY};
}}
QWidget {{ background: {BACKGROUND}; }}
QLabel {{ background: transparent; }}
QLabel#caption {{ color: {TEXT_SECONDARY}; font-size: 12px; }}
QLabel#h1 {{ font-size: 24px; font-weight: 700; }}
QLabel#h2 {{ font-size: 18px; font-weight: 600; }}

QPushButton {{
    background: {PRIMARY};
    color: {SURFACE};
    border: none;
    border-radius: 10px;
    padding: 9px 16px;
    font-size: 14px;
    font-weight: 500;
}}
QPushButton:hover {{ background: {ACCENT}; }}
QPushButton:pressed {{ background: #0766CC; }}
QPushButton:disabled {{ background: #B9CCE6; color: {SURFACE}; }}
/* Secondary style: outlined, used for less important actions. */
QPushButton[secondary="true"] {{
    background: {SURFACE};
    color: {PRIMARY};
    border: 1.5px solid {PRIMARY};
}}
QPushButton[secondary="true"]:hover {{ background: #EAF3FF; }}

QLineEdit, QComboBox, QTextEdit {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 10px;
    padding: 7px 10px;
    color: {TEXT_PRIMARY};
    selection-background-color: {PRIMARY};
}}
QLineEdit:focus, QComboBox:focus {{ border: 1.5px solid {PRIMARY}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox QAbstractItemView {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    selection-background-color: #EAF3FF;
    selection-color: {TEXT_PRIMARY};
}}

QCheckBox, QRadioButton {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator {{
    width: 18px; height: 18px; border-radius: 5px;
    border: 1.5px solid {BORDER}; background: {SURFACE};
}}
QCheckBox::indicator:checked {{ background: {PRIMARY}; border: 1.5px solid {PRIMARY}; }}

QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 12px; background: {SURFACE}; }}
QTabBar::tab {{
    background: transparent;
    color: {TEXT_SECONDARY};
    padding: 9px 18px;
    border: none;
    font-weight: 500;
}}
QTabBar::tab:selected {{ color: {PRIMARY}; border-bottom: 2px solid {PRIMARY}; }}

QTableWidget {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 12px;
    gridline-color: #EEF3FB;
    selection-background-color: #EAF3FF;
    selection-color: {TEXT_PRIMARY};
}}
QHeaderView::section {{
    background: {BACKGROUND};
    color: {TEXT_SECONDARY};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 8px;
    font-size: 12px;
    font-weight: 600;
}}

QProgressBar {{
    background: #EAF3FF;
    border: none;
    border-radius: 6px;
    height: 10px;
    text-align: right;
}}
QProgressBar::chunk {{ background: {PRIMARY}; border-radius: 6px; }}

QSplitter::handle {{ background: {BACKGROUND}; }}
QScrollArea {{ background: {SURFACE}; border: none; }}
QToolTip {{ background: {TEXT_PRIMARY}; color: {SURFACE}; border: none; padding: 6px; }}
"""


def apply(app) -> None:
    """Apply the font and stylesheet to the whole application."""
    from PySide6.QtGui import QFont

    font = QFont(FONT_FAMILY)
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(QSS)
