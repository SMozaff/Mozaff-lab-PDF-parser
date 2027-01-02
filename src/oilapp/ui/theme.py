"""Shared light design system for the application (splash branding excepted).

The original blue/teal/navy identity is retained; interactive and semantic
foregrounds use darker variants for legibility on light surfaces.
"""

BRAND_BLUE = "#0A84FF"
PRIMARY = "#0664C5"
PRIMARY_HOVER = "#0755A7"
PRIMARY_PRESSED = "#064484"
SECONDARY = "#00D1B2"
ACCENT = "#1E88E5"
SURFACE = "#FFFFFF"
BACKGROUND = "#F5F8FF"
TEXT_PRIMARY = "#0B1F44"
TEXT_SECONDARY = "#475569"
BORDER = "#D6E2F5"
CONTROL_BORDER = "#7789A3"
FOCUS = "#064484"
SELECTED = "#DCEAFF"
HOVER = "#EAF3FF"
DISABLED_BG = "#E5EBF3"
DISABLED_TEXT = "#526174"
SUCCESS = "#126B40"
WARNING = "#865300"
ERROR = "#A92828"
INFO = "#0755A7"
STATUS_COLORS = {
    "info": (INFO, "#EAF3FF"),
    "success": (SUCCESS, "#EAF7EF"),
    "warning": (WARNING, "#FFF3D6"),
    "error": (ERROR, "#FDEBEC"),
}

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
    border: 1px solid {PRIMARY};
    border-radius: 8px;
    padding: 8px 14px;
    font-size: 14px;
    font-weight: 600;
}}
QPushButton:hover {{ background: {PRIMARY_HOVER}; }}
QPushButton:pressed {{ background: {PRIMARY_PRESSED}; }}
QPushButton:focus, QPushButton:default {{ border-color: {SURFACE}; }}
QPushButton:disabled {{ background: {DISABLED_BG}; color: {DISABLED_TEXT}; border-color: {BORDER}; }}
/* Secondary style: outlined, used for less important actions. */
QPushButton[secondary="true"] {{
    background: {SURFACE};
    color: {PRIMARY};
    border: 1px solid {PRIMARY};
}}
QPushButton[secondary="true"]:hover {{ background: {HOVER}; }}
QPushButton[secondary="true"]:pressed {{ background: {SELECTED}; }}
QPushButton[secondary="true"]:focus {{ border-color: {FOCUS}; }}
QPushButton[secondary="true"]:disabled {{ background: {DISABLED_BG}; color: {DISABLED_TEXT}; border-color: {BORDER}; }}
QWidget#reviewTools QPushButton {{ padding: 5px 12px; }}

QLineEdit, QComboBox, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {{
    background: {SURFACE};
    border: 1px solid {CONTROL_BORDER};
    border-radius: 8px;
    padding: 6px 9px;
    color: {TEXT_PRIMARY};
    selection-background-color: {SELECTED};
    selection-color: {TEXT_PRIMARY};
}}
QLineEdit:focus, QComboBox:focus, QTextEdit:focus, QPlainTextEdit:focus,
QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {FOCUS}; }}
QLineEdit:disabled, QComboBox:disabled, QTextEdit:disabled, QPlainTextEdit:disabled,
QSpinBox:disabled, QDoubleSpinBox:disabled {{ background: {DISABLED_BG}; color: {DISABLED_TEXT}; }}
QLineEdit {{ placeholder-text-color: {TEXT_SECONDARY}; }}
QLineEdit:read-only:enabled {{ background: {BACKGROUND}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox QAbstractItemView {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    selection-background-color: {SELECTED};
    selection-color: {TEXT_PRIMARY};
}}

QCheckBox, QRadioButton {{ spacing: 8px; background: transparent; }}
/* Keep native check/radio marks (including partial and disabled states).
   A solid square is not a recognizable checkmark. */
QCheckBox:disabled, QRadioButton:disabled {{ color: {DISABLED_TEXT}; }}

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
    padding: 10px 24px;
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

QToolButton#fold {{ background: {HOVER}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 6px 10px; font-weight: 600; text-align: left; }}
/* Single-glyph inspection controls: avoid platform toolbar padding that
   makes the panel need four rows at 150% scaling on Windows. */
QToolButton#inspectionTool {{
    background: {SURFACE}; border: 1px solid {CONTROL_BORDER}; border-radius: 5px;
    padding: 3px; min-width: 24px; min-height: 24px;
}}
QToolButton#inspectionTool:hover, QToolButton#fold:hover {{ background: {HOVER}; }}
QToolButton#inspectionTool:checked, QToolButton#inspectionTool:pressed {{ background: {SELECTED}; border-color: {PRIMARY}; }}
QToolButton#inspectionTool:focus {{ border-color: {PRIMARY}; }}
QToolButton#inspectionTool:disabled {{ color: {DISABLED_TEXT}; background: {DISABLED_BG}; }}
QSplitter::handle:vertical {{ height: 7px; }}
QSplitter::handle:horizontal {{ width: 7px; }}

QTableView {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 12px;
    gridline-color: {BORDER};
    alternate-background-color: {BACKGROUND};
    selection-background-color: {SELECTED};
    selection-color: {TEXT_PRIMARY};
}}
QHeaderView::section {{
    background: {BACKGROUND};
    color: {TEXT_SECONDARY};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 6px;
    font-size: 13px;
    font-weight: 600;
}}

QProgressBar {{
    background: {SELECTED};
    border: 1px solid {BORDER};
    border-radius: 6px;
    min-height: 10px;
    text-align: center;
}}
QProgressBar::chunk {{ background: {PRIMARY}; border-radius: 6px; }}

QMenuBar, QToolBar {{ background: {SURFACE}; spacing: 4px; }}
QMenu {{ background: {SURFACE}; border: 1px solid {CONTROL_BORDER}; padding: 4px; }}
QMenu::item {{ padding: 5px 12px; }}
QMenu::item:selected, QMenuBar::item:selected {{ background: {SELECTED}; color: {TEXT_PRIMARY}; }}
QMenu::item:disabled {{ color: {DISABLED_TEXT}; }}
QDockWidget::title {{ background: {HOVER}; padding: 2px; color: {TEXT_PRIMARY}; }}
QStatusBar {{ background: {SURFACE}; }}
QLabel[counter="true"] {{ font-weight: 600; }}
QSplitter::handle {{ background: {BORDER}; }}
QScrollArea {{ background: {SURFACE}; border: none; }}
QToolTip {{ background: {TEXT_PRIMARY}; color: {SURFACE}; border: none; padding: 6px; }}
"""
# Status is expressed as text by the caller as well as color, including in FA.
for _state, (_fg, _bg) in STATUS_COLORS.items():
    QSS += f"""
QLabel[status="{_state}"] {{
    color: {_fg}; background: {_bg}; border: 1px solid {BORDER};
    border-radius: 6px; padding: 4px 8px; font-weight: 600;
}}
"""


def set_status(widget, state: str) -> None:
    """Refresh a dynamic status selector without changing its text or state."""
    if state not in STATUS_COLORS:
        raise ValueError(f"Unknown visual status: {state}")
    if widget.property("status") != state:
        widget.setProperty("status", state)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()


def light_palette():
    """Cover native controls, including checkmarks, placeholders and dialogs."""
    from PySide6.QtGui import QColor, QPalette

    palette = QPalette()
    roles = {
        "Window": BACKGROUND, "WindowText": TEXT_PRIMARY, "Base": SURFACE,
        "AlternateBase": BACKGROUND, "Text": TEXT_PRIMARY, "Button": SURFACE,
        "ButtonText": TEXT_PRIMARY, "Highlight": PRIMARY,
        "HighlightedText": SURFACE, "PlaceholderText": TEXT_SECONDARY,
        "ToolTipBase": TEXT_PRIMARY, "ToolTipText": SURFACE, "Link": PRIMARY,
        "LinkVisited": PRIMARY, "BrightText": SURFACE,
    }
    for role, color in roles.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(color))
    for role in ("WindowText", "Text", "ButtonText", "PlaceholderText"):
        palette.setColor(QPalette.Disabled, getattr(QPalette.ColorRole, role), QColor(DISABLED_TEXT))
    return palette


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
    if app.style().objectName().lower() != "fusion":
        app.setStyle("Fusion")
    app.setPalette(light_palette())
    app.setLayoutDirection(Qt.RightToLeft if language == "fa" else Qt.LeftToRight)
    font = QFont(family)
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(qss)
