"""Review tab layout: adjustable sections and the separate PDF review window."""
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtWidgets import QDialog, QDockWidget, QMainWindow, QScrollArea, QVBoxLayout, QWidget

from oilapp.ui.widgets import ScaledImage

STATE_VERSION = 1  # bump when the set of sections changes


def encode(data: QByteArray) -> str:
    return bytes(data.toBase64()).decode("ascii")


def decode(text) -> QByteArray:
    return QByteArray.fromBase64(QByteArray(str(text or "").encode("ascii")))


class SectionArea(QMainWindow):
    """Sections the user can resize, hide, reorder and detach (Qt dock widgets)."""

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.Widget)  # embedded in the tab, not a window
        self.setDockNestingEnabled(True)
        self.docks = []
        self._default = None

    def add_section(self, name: str, title: str, content: QWidget, scroll: bool = True) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(name)  # saveState identifies sections by this
        if scroll:
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setWidget(content)
            content = area
        dock.setWidget(content)
        if self.docks:
            self.splitDockWidget(self.docks[-1], dock, Qt.Vertical)
        else:
            self.addDockWidget(Qt.TopDockWidgetArea, dock)
        self.docks.append(dock)
        return dock

    def set_default(self, heights):
        self.resizeDocks(self.docks, heights, Qt.Vertical)
        self._default = self.saveState(STATE_VERSION)

    def save(self) -> str:
        return encode(self.saveState(STATE_VERSION))

    def restore(self, text) -> None:
        if text:
            self.restoreState(decode(text), STATE_VERSION)

    def reset(self) -> None:
        for dock in self.docks:
            dock.setFloating(False)
            dock.show()
        self.restoreState(self._default, STATE_VERSION)


class PdfWindow(QDialog):
    """Non-modal window showing one PDF page."""

    DEFAULT_SIZE = (800, 900)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Window)
        self.image = ScaledImage(fit_width=True)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(self.image)
        lay = QVBoxLayout(self)
        lay.addWidget(area)
        self.resize(*self.DEFAULT_SIZE)
