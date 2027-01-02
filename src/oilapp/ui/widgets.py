"""Small reusable widgets: foldable text, scaling image, flag guide dialog."""
from PySide6.QtCore import QEvent, QRect, QSize, Qt
from PySide6.QtGui import QTextCursor
from oilapp.i18n import tr
from PySide6.QtWidgets import (
    QDialog, QLabel, QLayout, QLineEdit, QPushButton, QSizePolicy, QStyle, QTextBrowser, QTextEdit, QToolButton, QVBoxLayout, QWidget,
)


class WrappingLayout(QLayout):
    """Keep controls at their natural size, wrapping when space is limited.

    Unlike a horizontal box, the sum of all control widths is not a minimum
    window width. Qt can therefore resize down before the layout reflows.
    """

    def __init__(self):
        super().__init__()
        self._items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(6)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, width, 0), test=True)

    def minimumHeightForWidth(self, width):
        # A wrapped row must not be compressed below its actual content height.
        return self.heightForWidth(width)

    def minimumSize(self):
        size = QSize(0, 0)
        for item in self._items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        return size

    def sizeHint(self):
        return self.minimumSize()

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect)

    def _arrange(self, rect, test=False):
        x, y, row_height = rect.x(), rect.y(), 0
        end = rect.x() + rect.width()
        spacing = self.spacing()
        parent = self.parentWidget()
        direction = parent.layoutDirection() if parent else Qt.LeftToRight
        for item in self._items:
            if item.isEmpty():
                continue
            hint = item.sizeHint().expandedTo(item.minimumSize())
            if x > rect.x() and x + hint.width() > end:
                x, y, row_height = rect.x(), y + row_height + spacing, 0
            if not test:
                geometry = QRect(x, y, hint.width(), hint.height())
                item.setGeometry(QStyle.visualRect(direction, rect, geometry))
            x += hint.width() + spacing
            row_height = max(row_height, hint.height())
        return y + row_height - rect.y()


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
