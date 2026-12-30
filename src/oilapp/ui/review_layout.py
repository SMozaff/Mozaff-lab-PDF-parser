"""Review tab layout: adjustable sections and the separate PDF review window."""
import base64
import binascii
import struct

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtWidgets import QDialog, QDockWidget, QMainWindow, QScrollArea, QVBoxLayout, QWidget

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
