"""Review tab layout: adjustable sections and the separate PDF review window."""
import base64
import binascii
import struct

from PySide6.QtCore import QByteArray, QPointF, QSize, Qt
from PySide6.QtPdf import QPdfDocument, QPdfSearchModel
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QDialog, QDockWidget, QGridLayout, QHBoxLayout, QLabel, QMainWindow, QToolButton,
    QScrollArea, QVBoxLayout, QWidget, QTableWidget, QTableWidgetItem, QAbstractItemView, QHeaderView,
)

from oilapp.i18n import display_number, tr
from oilapp.ui.localized import bind_dynamic, localized
from oilapp.ui.widgets import ScaledImage

STATE_VERSION = 1  # bump when the set of sections changes

# QWidget::saveGeometry() writes a Qt_4_0 QDataStream payload.  The format is
# defined in qtbase/src/widgets/kernel/qwidget.cpp: magic (quint32), major and
# minor version (quint16 each), frameGeometry and normalGeometry (QRect each),
# screen number (qint32), maximized and full-screen flags (quint8 each), then
# version 2 adds the screen width (qint32) and version 3 adds geometry (QRect).
# QDataStream writes a QRect as left, top, right, bottom (inclusive), not as
# x, y, width, height; see qtbase/src/corelib/tools/qrect.cpp.
_QT_WIDGET_GEOMETRY_MAGIC = 0x1D9D0CB
_QT_WIDGET_GEOMETRY_HEADER = struct.Struct(">IHH")
_QT_WIDGET_GEOMETRY_RECT = struct.Struct(">iiii")
_QT_WIDGET_GEOMETRY_STATE = struct.Struct(">iBB")
_QT_WIDGET_GEOMETRY_INT = struct.Struct(">i")
_QT_WIDGET_GEOMETRY_MAX_DIMENSION = 0x7FFFFFFF  # QRect dimensions are signed int
_QT_WIDGET_GEOMETRY_V1_SIZE = 46
_QT_WIDGET_GEOMETRY_V2_SIZE = 50
_QT_WIDGET_GEOMETRY_V3_SIZE = 66
_QT_WIDGET_GEOMETRY_VERSION_SIZES = {
    1: _QT_WIDGET_GEOMETRY_V1_SIZE,
    2: _QT_WIDGET_GEOMETRY_V2_SIZE,
    3: _QT_WIDGET_GEOMETRY_V3_SIZE,
}


class LayoutValidationError(ValueError):
    """Saved UI layout data is malformed or incompatible."""


def encode(data: QByteArray) -> str:
    return bytes(data.toBase64()).decode("ascii")


def decode(text) -> QByteArray | None:
    """Decode a saved Base64 layout value, rejecting malformed input.

    ``None`` (or a missing JSON field) is an absent saved value.  Every other
    value must be a non-empty ASCII Base64 string; invalid types, non-ASCII
    text and malformed Base64 raise LayoutValidationError so callers can
    recover their component without touching unrelated settings.
    """
    if text is None:
        return None
    if not isinstance(text, str):
        raise LayoutValidationError(
            f"saved layout must be a Base64 string or null, got {type(text).__name__}"
        )
    if not text:
        raise LayoutValidationError("saved layout is empty")
    try:
        encoded = text.encode("ascii")
    except UnicodeEncodeError as exc:
        raise LayoutValidationError("saved layout contains non-ASCII text") from exc
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise LayoutValidationError("saved layout is not valid Base64") from exc
    if not raw:
        raise LayoutValidationError("saved layout decoded to empty data")
    return QByteArray(raw)


def _serialized_rect_has_valid_dimensions(rect: tuple[int, int, int, int]) -> bool:
    """Check a serialized QRect, whose fields are left, top, right, bottom."""
    left, top, right, bottom = rect
    width = right - left + 1
    height = bottom - top + 1
    return (
        1 <= width <= _QT_WIDGET_GEOMETRY_MAX_DIMENSION
        and 1 <= height <= _QT_WIDGET_GEOMETRY_MAX_DIMENSION
    )


def _geometry_payload_is_valid(data: QByteArray | None) -> bool:
    """Validate the complete serialized QWidget geometry structure."""
    if not isinstance(data, QByteArray) or data.isEmpty():
        return False
    raw = bytes(data)
    if len(raw) < _QT_WIDGET_GEOMETRY_HEADER.size:
        return False
    magic, major, _minor = _QT_WIDGET_GEOMETRY_HEADER.unpack_from(raw)
    expected_size = _QT_WIDGET_GEOMETRY_VERSION_SIZES.get(major)
    if magic != _QT_WIDGET_GEOMETRY_MAGIC:
        return False
    if expected_size is None or len(raw) != expected_size:
        return False

    frame = _QT_WIDGET_GEOMETRY_RECT.unpack_from(raw, 8)
    normal = _QT_WIDGET_GEOMETRY_RECT.unpack_from(raw, 24)
    _screen_number, maximized, full_screen = _QT_WIDGET_GEOMETRY_STATE.unpack_from(raw, 40)
    if maximized not in (0, 0x2):  # Qt::WindowMaximized
        return False
    if full_screen not in (0, 0x4):  # Qt::WindowFullScreen
        return False
    if major >= 2:
        screen_width = _QT_WIDGET_GEOMETRY_INT.unpack_from(raw, 46)[0]
        if screen_width <= 0:
            return False

    rects = [frame, normal]
    if major >= 3:
        rects.append(_QT_WIDGET_GEOMETRY_RECT.unpack_from(raw, 50))
    return all(_serialized_rect_has_valid_dimensions(rect) for rect in rects)


def restore_widget_geometry(widget: QWidget, data: QByteArray | None) -> bool:
    """Restore saved Qt geometry only when it validates as useful geometry."""
    if not _geometry_payload_is_valid(data):
        return False
    try:
        restored = bool(widget.restoreGeometry(data))
    except Exception:  # noqa: BLE001 - treat any Qt restoration failure as invalid
        return False
    # Qt accepts some truncated magic-only payloads and turns the window into
    # 1x1.  Treat those as failed restorations rather than usable geometry.
    return restored and widget.width() > 1 and widget.height() > 1


def decode_geometry(text) -> QByteArray | None:
    """Decode and validate a saved QWidget geometry value."""
    data = decode(text)
    if data is None:
        return None
    if not _geometry_payload_is_valid(data):
        raise LayoutValidationError("saved Qt geometry data is invalid")
    probe = QWidget()
    try:
        valid = restore_widget_geometry(probe, data)
    finally:
        probe.deleteLater()
    if not valid:
        raise LayoutValidationError("saved Qt geometry data is invalid")
    return data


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
            area.setMinimumHeight(32)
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

    def _apply_state(self, state: QByteArray | None) -> bool:
        if not isinstance(state, QByteArray) or state.isEmpty():
            return False
        try:
            restored = bool(self.restoreState(state, STATE_VERSION))
        except Exception:  # noqa: BLE001 - treat any Qt restoration failure as invalid
            return False
        if not restored:
            return False
        # A truncated state can make restoreState() return True while leaving
        # docks detached from every area.  Require every known section to have
        # a valid dock area (hidden and floating docks still keep their area).
        return all(self.dockWidgetArea(dock) != Qt.NoDockWidgetArea for dock in self.docks)

    def restore(self, text) -> None:
        if text is None:
            return  # absent saved state: keep the current/default arrangement
        try:
            state = decode(text)
        except LayoutValidationError:
            state = None
        if not self._apply_state(state):
            self.reset()

    def reset(self) -> None:
        for dock in self.docks:
            dock.setFloating(False)
            dock.show()
        if not self._apply_state(self._default):
            # Last-resort default: never leave sections inaccessible even if a
            # corrupted state was partially applied before detection.
            for dock in self.docks:
                dock.setFloating(False)
                self.addDockWidget(Qt.TopDockWidgetArea, dock)
                dock.show()


class InspectionToolButton(QToolButton):
    """Keep a single glyph at its font's natural size, not native toolbar width."""

    def sizeHint(self):
        metrics = self.fontMetrics()
        # Match the themed border/padding while allowing wider fallback glyphs
        # and larger fonts. No text is abbreviated or clipped.
        return QSize(max(32, metrics.horizontalAdvance(self.text()) + 12),
                     max(32, metrics.height() + 12))

    def minimumSizeHint(self):
        return self.sizeHint()


class SampleInspection(QWidget):
    """Inspect the source while keeping the review table and selection available."""

    def __init__(self):
        super().__init__()
        self._sample = None
        self._path = None
        self._message = None
        self._document = QPdfDocument(self)
        self._search = QPdfSearchModel(self)
        self._search.setDocument(self._document)
        self.view = QPdfView(self)
        self.view.setMinimumHeight(100)
        self.view.setDocument(self._document)
        self.view.setSearchModel(self._search)
        self.view.setZoomMode(QPdfView.ZoomMode.FitInView)
        self.view.pageNavigator().currentPageChanged.connect(self._update_page)
        self.page_label = QLabel()
        self.source = QLabel()
        self.source.setTextFormat(Qt.PlainText)
        self.source.setWordWrap(True)
        bind_dynamic(self.page_label, "setText", self._page_text)
        bind_dynamic(self.source, "setText", self._source_text)
        self.previous = self._tool("‹", "Previous page")
        self.next = self._tool("›", "Next page")
        self.previous.clicked.connect(lambda: self._move(-1))
        self.next.clicked.connect(lambda: self._move(1))
        smaller = self._tool("−", "Zoom out")
        larger = self._tool("+", "Zoom in")
        smaller.clicked.connect(lambda: self._zoom(0.8))
        larger.clicked.connect(lambda: self._zoom(1.25))
        fit = self._tool("⛶", "Fit page")
        fit.clicked.connect(lambda: self.view.setZoomMode(QPdfView.ZoomMode.FitInView))
        self.detached = self._tool("↗", "Open separately")
        close = self._tool("×", "Close")
        close.clicked.connect(self._close)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)
        self.page_label.setWordWrap(True)
        header = QHBoxLayout()
        header.addWidget(self.source, 1)
        header.addWidget(self.page_label)
        layout.addLayout(header)
        # The inspector is a narrow splitter pane even on a wide window.
        # Keep its single-glyph tools in two predictable rows rather than a
        # width-dependent layout whose height Qt may under-allocate in docks.
        controls = self.controls_layout = QGridLayout()
        controls.setSpacing(4)
        for column, widget in enumerate((self.previous, self.next, smaller, larger, fit)):
            controls.addWidget(widget, 0, column)
        controls.addWidget(self.detached, 1, 0)
        controls.addWidget(close, 1, 1)
        layout.addLayout(controls)
        self.comparison = QTableWidget(0, 4)
        self.comparison.setMinimumHeight(48)
        self.comparison.setAlternatingRowColors(True)
        self.comparison.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.comparison.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.comparison.verticalHeader().hide()
        bind_dynamic(self.comparison, "setHorizontalHeaderLabels", lambda: [tr(key) for key in
            ("Field", "Extracted value", "Existing tracker value", "Manual correction")])
        localized(self.comparison, "Tracker values are a read-only snapshot; final merge rules still apply.", setter="setToolTip")
        self.comparison.hide()
        compare = self._tool("≡", "Compare values")
        compare.setCheckable(True)
        compare.toggled.connect(self.comparison.setVisible)
        self.undo = self._tool("↶", "Undo case corrections")
        self.undo.setEnabled(False)
        controls.addWidget(compare, 1, 2)
        controls.addWidget(self.undo, 1, 3)

        layout.addWidget(self.view, 1)
        layout.addWidget(self.comparison, 1)
        self.clear()

    @staticmethod
    def _tool(symbol, label):
        button = InspectionToolButton()
        button.setObjectName("inspectionTool")
        button.setToolButtonStyle(Qt.ToolButtonTextOnly)
        button.setText(symbol)
        localized(button, label, setter="setToolTip")
        return localized(button, label, setter="setAccessibleName")

    def set_comparison(self, rows):
        self.comparison.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                cell = QTableWidgetItem("" if value is None else str(value))
                cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                self.comparison.setItem(i, j, cell)


    def _source_text(self):
        if self._message:
            return tr(self._message)
        if self._sample:
            return tr("{lab} · {file}").format(lab=self._sample[0], file=self._path.name)
        return tr("Select a row first.")

    def _page_text(self):
        count = self._document.pageCount()
        page = self.view.pageNavigator().currentPage()
        return tr("Page {page} of {total}").format(page=display_number(page + 1), total=display_number(count)) if count else ""

    def _update_page(self):
        count = self._document.pageCount()
        page = self.view.pageNavigator().currentPage()
        self.previous.setEnabled(count > 0 and page > 0)
        self.next.setEnabled(count > 0 and page + 1 < count)
        self.page_label.setText(self._page_text())

    def _jump(self, page):
        self.view.pageNavigator().jump(page, QPointF(), self.view.zoomFactor())

    def _move(self, offset):
        page = self.view.pageNavigator().currentPage() + offset
        if 0 <= page < self._document.pageCount():
            self._jump(page)

    def _zoom(self, factor):
        self.view.setZoomFactor(min(4.0, max(0.25, self.view.zoomFactor() * factor)))
        self.view.setZoomMode(QPdfView.ZoomMode.Custom)

    def _close(self):
        self.clear()
        self.hide()

    def clear(self):
        self._sample = self._path = self._message = None
        self.set_comparison([])
        self._search.setSearchString("")
        self._document.close()
        self.source.setText(self._source_text())
        self._update_page()

    def inspect(self, root, item):
        path = (root / item.archive_path).resolve()
        key = (item.lab_id, path, item.page)
        if key == self._sample:
            return
        self._message = None
        if path != self._path:
            self._document.close()
            if (not path.is_relative_to(root.resolve()) or not path.is_file()
                    or self._document.load(str(path)) != QPdfDocument.Error.None_):
                self.clear()
                self._message = "Cannot open the archived PDF. Check that the file exists and is readable."
                self.source.setText(self._source_text())
                return
            self._path = path
        self._sample = key
        if 1 <= item.page <= self._document.pageCount():
            lab = item.lab_id
            page_text = self._document.getAllText(item.page - 1).text()
            hyphenated = f"{lab[:4]}-{lab[4:]}" if len(lab) == 8 else lab
            self._search.setSearchString(hyphenated if hyphenated in page_text else lab)
            self._jump(item.page - 1)
        else:
            self._search.setSearchString("")
            self._message = "The sample page is missing. Rebuild the review from the archived PDF."
        self.source.setText(self._source_text())
        self._update_page()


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
