"""Small modal About dialog: app icon, name and version, the four feature
icons from the reference sheet, and credits for the libraries it uses."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from oilapp.config import APP_NAME, APP_VERSION, ROOT
from oilapp.i18n import tr
from oilapp.ui import icons, theme

CREDITS = (
    "PySide6 (Qt for Python) - user interface",
    "PyMuPDF - PDF page rendering",
    "pdfminer.six and fontTools - PDF text and font decoding",
    "pdfplumber - PDF layout reading",
    "openpyxl - Excel reading and writing",
    "PyInstaller - packaging",
)


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("About {app}").format(app=APP_NAME))
        self.setModal(True)
        self.setMinimumWidth(420)
        self.setSizeGripEnabled(True)

        header = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(_icon_pixmap(ROOT / "assets" / "icon.png", 72))
        title = QLabel(
            f"<div style='font-size:18px;font-weight:600'>{APP_NAME}</div>"
            f"<div style='color:{theme.TEXT_SECONDARY}'>{tr("Version")} {APP_VERSION}</div>"
            f"<div>{tr('Extract. Validate. Track.')}</div>")
        title.setTextFormat(Qt.RichText)
        header.addWidget(logo)
        header.addWidget(title, 1)

        feature_row = QHBoxLayout()
        for name, fn in (("Import PDF", icons.import_pdf), ("Extract Data", icons.extract_data),
                         ("Validate", icons.validate), ("Export to Excel", icons.export_excel)):
            cell = QVBoxLayout()
            pic = QLabel()
            pic.setPixmap(fn().pixmap(32, 32))
            pic.setAlignment(Qt.AlignCenter)
            label = QLabel(tr(name))
            label.setObjectName("caption")
            label.setAlignment(Qt.AlignCenter)
            cell.addWidget(pic)
            cell.addWidget(label)
            feature_row.addLayout(cell)

        credits_title = QLabel(tr("<b>Built with</b>"))
        credits = QLabel("<br>".join(tr(c) for c in CREDITS))
        credits.setWordWrap(True)
        credits.setObjectName("caption")

        close = QPushButton(tr("Close"))
        close.clicked.connect(self.accept)
        footer = QHBoxLayout()
        footer.addStretch(1)
        footer.addWidget(close)

        lay = QVBoxLayout(self)
        lay.addLayout(header)
        lay.addLayout(feature_row)
        lay.addWidget(credits_title)
        lay.addWidget(credits)
        lay.addLayout(footer)


def _icon_pixmap(path, size):
    from PySide6.QtGui import QPixmap
    return QPixmap(str(path)).scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
