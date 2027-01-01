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

/* Section tabs: folder-style, the selected one joins its page. */
QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 0 10px 10px 10px; top: -1px;
    background: {BACKGROUND}; }}
QTabWidget#sections > QTabBar::tab {{
    background: #E3ECFA;
    color: {TEXT_SECONDARY};
    border: 1px solid {BORDER};
    border-bottom: none;
    border-top-left-radius: 10px;
    border-top-right-radius: 10px;
    padding: 11px 28px;
    margin-right: 4px;
    margin-top: 5px;
    min-width: 160px;
    font-weight: 600;
}}
QTabWidget#sections > QTabBar::tab:hover:!selected {{ background: #D5E5FB; }}
QTabWidget#sections > QTabBar::tab:selected {{
    background: {BACKGROUND};
    color: {PRIMARY};
    border-top: 3px solid {PRIMARY};
    margin-top: 0;
}}

QToolButton#fold {{ background: #EAF3FF; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 6px 10px; font-weight: 600; text-align: left; }}
/* Single-glyph inspection controls: avoid platform toolbar padding that
   makes the panel need four rows at 150% scaling on Windows. */
QToolButton#inspectionTool {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 5px;
    padding: 3px; min-width: 24px; min-height: 24px;
}}
QToolButton#inspectionTool:hover, QToolButton#inspectionTool:checked {{ background: #EAF3FF; }}
QToolButton#inspectionTool:focus {{ border-color: {PRIMARY}; }}
QToolButton#inspectionTool:disabled {{ color: {TEXT_SECONDARY}; }}
QSplitter::handle:vertical {{ height: 7px; }}
QSplitter::handle:horizontal {{ width: 7px; }}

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

QSplitter::handle {{ background: {BORDER}; }}
QScrollArea {{ background: {SURFACE}; border: none; }}
QToolTip {{ background: {TEXT_PRIMARY}; color: {SURFACE}; border: none; padding: 6px; }}
"""


def apply(app, language: str = "en") -> None:
    """Apply the font, stylesheet and text direction to the whole application."""
    from PySide6.QtCore import QLibraryInfo, Qt, QTranslator
    from PySide6.QtGui import QFont, QFontDatabase

    from oilapp.config import ROOT

    # A translator must be removed on switching back to English; keep a
    # strong reference to the installed translator and reuse the bundled font.
    previous = getattr(app, "_oilapp_translator", None)
    if previous is not None:
        app.removeTranslator(previous)
        previous.deleteLater()
        app._oilapp_translator = None
    family, qss = FONT_FAMILY, QSS
    if language == "fa":
        if not hasattr(app, "_oilapp_farsi_font"):
            font_id = QFontDatabase.addApplicationFont(str(ROOT / "assets" / "fonts" / "Yekan.ttf"))
            families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
            app._oilapp_farsi_font = families[0] if families else None
        if app._oilapp_farsi_font:
            family = app._oilapp_farsi_font
            qss = qss.replace(FONT_FALLBACK, f'"{family}", {FONT_FALLBACK}')
        qss = (qss.replace("text-align: left", "text-align: right")
               .replace("margin-right: 4px", "margin-left: 4px")
               .replace("border-radius: 0 10px 10px 10px", "border-radius: 10px 0 10px 10px"))
        translator = QTranslator(app)
        if translator.load("qtbase_fa", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
            app.installTranslator(translator)
            app._oilapp_translator = translator
        else:
            translator.deleteLater()
    app.setLayoutDirection(Qt.RightToLeft if language == "fa" else Qt.LeftToRight)
    font = QFont(family)
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(qss)
