"""Small reusable widgets: foldable text, scaling image, flag guide dialog."""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QTextCursor
from oilapp.i18n import tr
from PySide6.QtWidgets import (
    QDialog, QLabel, QLineEdit, QPushButton, QSizePolicy, QTextBrowser, QTextEdit, QToolButton, QVBoxLayout, QWidget,
)


class PlainLog(QTextEdit):
    """Show original technical details literally, not as untrusted rich text."""

    def append(self, text):
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.End)
        if not self.document().isEmpty():
            cursor.insertBlock()
        cursor.insertText(str(text))
        self.setTextCursor(cursor)
        self.ensureCursorVisible()


class Foldable(QWidget):
    """A title bar that shows or hides its explanation when clicked."""

    def __init__(self, title: str, body: str, expanded: bool = True):
        super().__init__()
        self.button = QToolButton()
        self.button.setObjectName("fold")
        self.button.setText(title)
        self.button.setCheckable(True)
        self.button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.button.toggled.connect(self._apply)
        self.body = QLabel(body)
        self.body.setWordWrap(True)
        self.body.setTextFormat(Qt.RichText)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.button)
        lay.addWidget(self.body)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self.button.setChecked(expanded)
        self._apply(expanded)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.LayoutDirectionChange and hasattr(self, "button"):
            self._apply(self.button.isChecked())

    def _apply(self, expanded: bool):
        collapsed = Qt.LeftArrow if self.isRightToLeft() else Qt.RightArrow
        self.button.setArrowType(Qt.DownArrow if expanded else collapsed)
        self.body.setVisible(expanded)


class ScaledImage(QLabel):
    """An image that follows the width of its container, keeping proportions."""

    def __init__(self, text: str = "", fit_width: bool = False):
        super().__init__(text)
        self.fit_width = fit_width  # fill the width and let a scroll area handle the height
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(120, 80)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self._source = None

    def set_image(self, pixmap):
        self._source = pixmap
        self._fit()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit()

    def _fit(self):
        if self._source is None or self._source.isNull():
            return
        if self.fit_width:
            scaled = self._source.scaledToWidth(max(1, self.width()), Qt.SmoothTransformation)
            self.setMinimumHeight(scaled.height())
            self.setPixmap(scaled)
        else:
            self.setPixmap(self._source.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))


class FlagGuideDialog(QDialog):
    def __init__(self, parent=None):
        from oilapp.flag_guide import search_markdown

        super().__init__(parent)
        self.setWindowTitle(tr("Flag guide"))
        self.setSizeGripEnabled(True)
        self.resize(720, 640)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search flags, e.g. date, duplicate, asset"))
        self.search.setClearButtonEnabled(True)
        self.view = QTextBrowser()
        self.search.textChanged.connect(lambda text: self.view.setMarkdown(search_markdown(text)))
        self.view.setMarkdown(search_markdown(""))
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.accept)
        close.setAutoDefault(False)  # Enter in the search box must not close the guide
        lay = QVBoxLayout(self)
        lay.addWidget(self.search)
        lay.addWidget(self.view)
        lay.addWidget(close, 0, Qt.AlignRight)
        self.search.setFocus()
