"""C05: safe recovery from invalid saved UI layouts.

These tests drive real Qt geometry/dock restoration in an offscreen session and
write only temporary settings files; the user's real config/ui.json is never
touched.
"""
import base64
import json
import os
import shutil
import struct
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import (  # noqa: E402
    QByteArray,
    QDataStream,
    QIODevice,
    QRect,
    QSize,
    Qt,
)
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QLineEdit,
    QMainWindow,
    QWidget,
)

import oilapp.ui.main_window as mw  # noqa: E402
from oilapp.review import ReviewItem  # noqa: E402
from oilapp.ui import review_layout as rl  # noqa: E402
from oilapp.ui.review_layout import (  # noqa: E402
    STATE_VERSION,
    PdfWindow,
    SectionArea,
    decode,
    encode,
)

ROOT = Path(__file__).resolve().parent.parent
PDF = ROOT / "examples" / "d19-6504_261107_202710.pdf"
DEFAULT_WINDOW_SIZE = QSize(1200, 750)
SECTION_NAMES = ("guide", "output", "actions", "table", "log")

_APP = None


def _app():
    global _APP
    _APP = QApplication.instance() or QApplication([])
    return _APP


def _settings_path(root: Path) -> Path:
    return Path(root) / "config" / "ui.json"


def _write_settings(root: Path, data) -> None:
    path = _settings_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _write_raw_settings(root: Path, text: str) -> None:
    path = _settings_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _new_main_window(monkeypatch, tmp_path):
    _app()
    monkeypatch.setattr(mw, "_app_root", lambda: tmp_path)
    return mw.MainWindow()


def _assert_layout_error(fn) -> None:
    error_type = getattr(rl, "LayoutValidationError", None)
    assert error_type is not None, "review_layout must expose LayoutValidationError"
    with pytest.raises(error_type):
        fn()


def _section_area(show: bool = True) -> SectionArea:
    area = SectionArea()
    area.resize(500, 600)
    for name in SECTION_NAMES:
        area.add_section(name, name, QWidget(), scroll=False)
    area.set_default([180, 60, 100, 320, 160])
    if show:
        area.show()
        _app().processEvents()
    return area


def _make_custom_sections(area: SectionArea) -> None:
    area.docks[0].hide()
    area.docks[2].setFloating(True)
    area.addDockWidget(Qt.LeftDockWidgetArea, area.docks[3])
    area.resizeDocks([area.docks[1], area.docks[4]], [80, 260], Qt.Vertical)
    _app().processEvents()


def _custom_sections_state() -> str:
    area = _section_area()
    try:
        _make_custom_sections(area)
        return area.save()
    finally:
        area.close()


def _truncated_dock_state():
    area = _section_area()
    try:
        raw = bytes(area.saveState(STATE_VERSION))
    finally:
        area.close()
    assert len(raw) > 8
    return raw[:8]


def _assert_default_sections(area: SectionArea) -> None:
    for dock in area.docks:
        assert not dock.isHidden(), f"{dock.objectName()} should be visible by default"
        assert not dock.isFloating(), f"{dock.objectName()} should be docked by default"
        assert area.dockWidgetArea(dock) != Qt.NoDockWidgetArea, dock.objectName()


def _assert_custom_sections(area: SectionArea) -> None:
    docks = {dock.objectName(): dock for dock in area.docks}
    assert docks["guide"].isHidden()
    assert docks["actions"].isFloating()
    assert area.dockWidgetArea(docks["table"]) == Qt.LeftDockWidgetArea
    assert not docks["output"].isHidden()
    assert not docks["log"].isHidden()
    assert all(area.dockWidgetArea(d) != Qt.NoDockWidgetArea for d in area.docks)


def _valid_window_geometry(width=720, height=560):
    probe = QMainWindow()
    probe.resize(width, height)
    probe.show()
    _app().processEvents()
    expected = probe.size()
    text = encode(probe.saveGeometry())
    probe.close()
    return text, expected


def _valid_pdf_geometry():
    probe = PdfWindow()
    probe.resize(640, 600)
    probe.show()
    _app().processEvents()
    expected = probe.size()
    text = encode(probe.saveGeometry())
    probe.close()
    return text, expected


def _window_geometry_bytes(state: str = "normal") -> bytes:
    _app()
    probe = QMainWindow()
    probe.resize(720, 560)
    probe.show()
    if state == "maximized":
        probe.showMaximized()
    elif state == "fullscreen":
        probe.showFullScreen()
    _app().processEvents()
    data = bytes(probe.saveGeometry())
    probe.close()
    _app().processEvents()
    assert len(data) == 66
    assert data[:4] == b"\x01\xd9\xd0\xcb"
    assert data[4:8] == b"\x00\x03\x00\x00"
    return data


_QT_GEOMETRY_MAGIC = 0x1D9D0CB
_DEFAULT_RECT = (10, 20, 729, 579)  # left, top, right, bottom: 720 x 560


def _qt_rect(left: int, top: int, right: int, bottom: int) -> QRect:
    rect = QRect()
    rect.setCoords(left, top, right, bottom)
    return rect


def _serialized_qt_rect(coords) -> bytes:
    data = QByteArray()
    stream = QDataStream(data, QIODevice.WriteOnly)
    stream.setVersion(QDataStream.Qt_4_0)
    stream << _qt_rect(*coords)
    return bytes(data)


def _geometry_payload(
    *,
    major: int = 3,
    frame=None,
    normal=None,
    geometry=None,
    screen_width=None,
    screen_number: int = 0,
    maximized: int = 0,
    full_screen: int = 0,
) -> bytes:
    if frame is None:
        frame = _DEFAULT_RECT
    if normal is None:
        normal = _DEFAULT_RECT
    if geometry is None:
        geometry = _DEFAULT_RECT
    if screen_width is None:
        screen = _app().primaryScreen()
        assert screen is not None
        screen_width = screen.geometry().width()
    data = QByteArray()
    stream = QDataStream(data, QIODevice.WriteOnly)
    stream.setVersion(QDataStream.Qt_4_0)
    stream.writeUInt32(_QT_GEOMETRY_MAGIC)
    stream.writeUInt16(major)
    stream.writeUInt16(0)
    stream << _qt_rect(*frame) << _qt_rect(*normal)
    stream.writeInt32(screen_number)
    stream.writeUInt8(maximized)
    stream.writeUInt8(full_screen)
    if major >= 2:
        stream.writeInt32(screen_width)
    if major >= 3:
        stream << _qt_rect(*geometry)
    return bytes(data)


def _geometry_text(**kwargs) -> str:
    return encode(QByteArray(_geometry_payload(**kwargs)))


def _invalid_geometry_values():
    return [
        "not valid base64 !!!",
        "فارسی",
        "سلام دنیا",
        encode(QByteArray(b"not qt geometry")),
        encode(QByteArray(b"\x01\xd9\xd0\xcb")),  # truncated Qt geometry magic
    ]


def _assert_default_main_window(win) -> None:
    assert win.size() == DEFAULT_WINDOW_SIZE
    assert not win.isMaximized()
    _assert_default_sections(win.review.sections)
    assert win.review.pdf_geometry is None


def _preview_root(tmp_path):
    root = tmp_path / "OilApp"
    archive = root / "Archive" / "1405-08"
    archive.mkdir(parents=True)
    shutil.copy2(PDF, archive / "OA-000001.pdf")
    return root, "Archive/1405-08/OA-000001.pdf"


def _tab_with_preview(root: Path, archive_rel: str):
    tab = mw.ReviewTab(QLineEdit(str(root)))
    item = ReviewItem(
        lab_id="65040197",
        case_index=0,
        is_history=False,
        already_in_tracker=False,
        flags=[],
        selected=True,
        archive_path=archive_rel,
        page=1,
    )
    tab.items = [item]
    tab.cases = [{}]
    tab.refresh_table()
    tab.table.selectRow(0)
    return tab


# A. Valid geometry round-trip
def test_valid_geometry_round_trip():
    _app()
    source = QWidget()
    source.resize(640, 480)
    source.show()
    _app().processEvents()
    data = source.saveGeometry()

    text = encode(data)
    assert isinstance(text, str) and text
    restored_data = decode(text)
    assert isinstance(restored_data, QByteArray)
    assert restored_data == data

    target = QWidget()
    assert target.restoreGeometry(restored_data) is True
    assert target.size() == QSize(640, 480)
    source.close()
    target.close()


# B. Valid custom dock layout
def test_valid_custom_dock_layout_round_trip():
    _app()
    source = _section_area()
    try:
        _make_custom_sections(source)
        saved = source.save()
    finally:
        source.close()

    target = _section_area()
    try:
        target.restore(saved)
        _app().processEvents()
        _assert_custom_sections(target)
        assert target.save() == saved
    finally:
        target.close()


def test_valid_pdf_geometry_is_restored(tmp_path):
    _app()
    root, archive_rel = _preview_root(tmp_path)
    pdf_geometry, expected_size = _valid_pdf_geometry()
    tab = _tab_with_preview(root, archive_rel)
    try:
        tab.restore_layout({"pdf": pdf_geometry})
        assert tab.pdf_geometry == pdf_geometry
        tab.open_pdf()
        assert tab.pdf_window is not None
        assert tab.pdf_window.size() == expected_size
        assert tab.pdf_window.image._source is not None
        assert not tab.pdf_window.image._source.isNull()
        assert tab.pdf_geometry == pdf_geometry
    finally:
        if tab.pdf_window is not None:
            tab.pdf_window.close()


# C. Invalid Base64
def test_invalid_base64_is_rejected_and_app_starts_with_defaults(monkeypatch, tmp_path):
    _assert_layout_error(lambda: decode("not valid base64 !!!"))
    _assert_layout_error(lambda: decode("abc"))

    bad = "not valid base64 !!!"
    _write_settings(tmp_path, {"layout": {"window": bad, "sections": bad, "pdf": bad}})
    win = _new_main_window(monkeypatch, tmp_path)
    try:
        _assert_default_main_window(win)
    finally:
        win.close()


# D. Non-ASCII saved values
def test_non_ascii_saved_values_do_not_crash(monkeypatch, tmp_path):
    for value in ("فارسی", "سلام دنیا", "😀"):
        _assert_layout_error(lambda value=value: decode(value))

    persian = "فارسی"
    _write_settings(
        tmp_path,
        {"layout": {"window": persian, "sections": persian, "pdf": persian}},
    )
    win = _new_main_window(monkeypatch, tmp_path)
    try:
        _assert_default_main_window(win)
    finally:
        win.close()


# E. Invalid value types
def test_invalid_value_types_are_handled_safely(monkeypatch, tmp_path):
    assert decode(None) is None
    for value in (0, 7, True, False, 1.5, [], ["abc"], {}, {"x": "abc"}):
        _assert_layout_error(lambda value=value: decode(value))

    _write_settings(
        tmp_path,
        {"layout": {"window": 123, "sections": ["not", "a", "state"], "pdf": {"x": 1}}},
    )
    win = _new_main_window(monkeypatch, tmp_path)
    try:
        _assert_default_main_window(win)
    finally:
        win.close()


# F. Valid Base64, invalid Qt data
@pytest.mark.parametrize("bad_geometry", _invalid_geometry_values())
def test_invalid_qt_geometry_recovers_to_default_window(monkeypatch, tmp_path, bad_geometry):
    _write_settings(tmp_path, {"layout": {"window": bad_geometry}})
    win = _new_main_window(monkeypatch, tmp_path)
    try:
        _assert_default_main_window(win)
    finally:
        win.close()


# C05.1. Geometry serialization format and truncation validation
@pytest.mark.parametrize("major,expected_length", [(1, 46), (2, 50), (3, 66)])
def test_supported_geometry_serialization_versions_are_accepted(major, expected_length):
    _app()
    raw = bytearray(_window_geometry_bytes("normal")[:expected_length])
    raw[4:6] = major.to_bytes(2, "big")

    decoded = rl.decode_geometry(encode(QByteArray(bytes(raw))))
    assert decoded is not None
    target = QMainWindow()
    try:
        assert target.restoreGeometry(decoded) is True
        assert target.size() == QSize(720, 560)
    finally:
        target.close()


@pytest.mark.parametrize("major", [0, 4, 65535])
def test_unsupported_geometry_serialization_versions_are_rejected(major):
    _app()
    raw = bytearray(_window_geometry_bytes("normal"))
    raw[4:6] = major.to_bytes(2, "big")
    _assert_layout_error(lambda: rl.decode_geometry(encode(QByteArray(bytes(raw)))))


@pytest.mark.parametrize(
    "state,cut_lengths",
    [
        (
            "normal",
            (0, 1, 3, 4, 5, 6, 7, 8, 23, 24, 39, 40, 44, 45, 46, 49, 50, 58, 62, 65),
        ),
        ("maximized", tuple(range(44, 66))),
        ("fullscreen", tuple(range(44, 66))),
    ],
)
def test_truncated_genuine_geometry_payloads_are_rejected(state, cut_lengths):
    _app()
    full = _window_geometry_bytes(state)
    assert rl.decode_geometry(encode(QByteArray(full))) is not None
    for cut in cut_lengths:
        try:
            rl.decode_geometry(encode(QByteArray(full[:cut])))
        except rl.LayoutValidationError:
            continue
        pytest.fail(f"{state} geometry truncated to {cut} bytes was accepted")


@pytest.mark.parametrize(
    "state,cut",
    [
        ("normal", 40),
        ("normal", 65),
        ("maximized", 45),
        ("maximized", 50),
        ("maximized", 65),
        ("fullscreen", 46),
        ("fullscreen", 50),
        ("fullscreen", 65),
    ],
)
def test_truncated_genuine_geometry_recovers_to_default_window(
    monkeypatch, tmp_path, state, cut
):
    _app()
    bad_window_geometry = encode(QByteArray(_window_geometry_bytes(state)[:cut]))
    _write_settings(tmp_path, {"layout": {"window": bad_window_geometry}})
    win = _new_main_window(monkeypatch, tmp_path)
    try:
        _assert_default_main_window(win)
    finally:
        win.close()


@pytest.mark.parametrize(
    "state,cut",
    [
        ("normal", 40),
        ("normal", 65),
        ("maximized", 45),
        ("maximized", 50),
        ("maximized", 65),
        ("fullscreen", 46),
        ("fullscreen", 50),
        ("fullscreen", 65),
    ],
)
def test_truncated_genuine_pdf_geometry_recovers_and_opens_preview(
    tmp_path, state, cut
):
    _app()
    root, archive_rel = _preview_root(tmp_path)
    bad_pdf_geometry = encode(QByteArray(_window_geometry_bytes(state)[:cut]))
    tab = _tab_with_preview(root, archive_rel)
    try:
        tab.restore_layout({"pdf": bad_pdf_geometry})
        assert tab.pdf_geometry is None
        tab.open_pdf()
        assert tab.pdf_window is not None
        assert tab.pdf_window.size() == QSize(*PdfWindow.DEFAULT_SIZE)
        assert tab.pdf_window.image._source is not None
        assert not tab.pdf_window.image._source.isNull()
        assert tab.pdf_geometry is None
    finally:
        if tab.pdf_window is not None:
            tab.pdf_window.close()


@pytest.mark.parametrize("corrupt_component", ["window", "pdf"])
def test_truncated_geometry_recovery_preserves_other_components(
    monkeypatch, tmp_path, corrupt_component
):
    valid_window, expected_window = _valid_window_geometry()
    valid_sections = _custom_sections_state()
    valid_pdf, _expected_pdf = _valid_pdf_geometry()
    truncated = encode(QByteArray(_window_geometry_bytes("maximized")[:50]))
    layout = {"window": valid_window, "sections": valid_sections, "pdf": valid_pdf}
    if corrupt_component == "window":
        layout["window"] = truncated
    else:
        layout["pdf"] = truncated

    _write_settings(
        tmp_path,
        {
            "layout": layout,
            "language": "fa",
            "first_run_done": True,
            "other_preference": {"keep": 1},
        },
    )
    win = _new_main_window(monkeypatch, tmp_path)
    try:
        settings = json.loads(_settings_path(tmp_path).read_text(encoding="utf-8"))
        assert settings["language"] == "fa"
        assert settings["first_run_done"] is True
        assert settings["other_preference"] == {"keep": 1}
        if corrupt_component == "window":
            assert win.size() == DEFAULT_WINDOW_SIZE
            _assert_custom_sections(win.review.sections)
            assert win.review.pdf_geometry == valid_pdf
        else:
            assert win.size() == expected_window
            _assert_custom_sections(win.review.sections)
            assert win.review.pdf_geometry is None
    finally:
        win.close()


# C05.1a. QRect serialization is left, top, right, bottom (inclusive).
def test_qt_qrect_serialization_stores_left_top_right_bottom():
    _app()
    coords = (-1000, 100, -281, 659)
    rect = _qt_rect(*coords)
    assert rect.isValid()
    assert (rect.left(), rect.top(), rect.right(), rect.bottom()) == coords
    assert rect.size() == QSize(720, 560)

    serialized = _serialized_qt_rect(coords)
    assert len(serialized) == 16
    assert struct.unpack(">iiii", serialized) == coords


@pytest.mark.parametrize(
    "coords",
    [
        pytest.param((10, 20, 729, 579), id="positive"),
        pytest.param((-1000, 100, -281, 659), id="left_of_origin"),
        pytest.param((100, -1000, 819, -441), id="above_origin"),
        pytest.param((-100, -50, 619, 509), id="crosses_origin"),
        pytest.param((-719, 20, 0, 579), id="right_zero"),
        pytest.param((10, -559, 729, 0), id="bottom_zero"),
        pytest.param((-719, -559, 0, 0), id="right_and_bottom_zero"),
    ],
)
def test_valid_geometry_rectangles_are_accepted(coords):
    _app()
    assert _qt_rect(*coords).size() == QSize(720, 560)
    text = _geometry_text(frame=coords, normal=coords, geometry=coords)
    decoded = rl.decode_geometry(text)
    assert decoded is not None
    target = QMainWindow()
    try:
        assert target.restoreGeometry(decoded) is True
        assert target.size() == QSize(720, 560)
    finally:
        target.close()


@pytest.mark.parametrize(
    "coords",
    [
        pytest.param((500, 100, 100, 659), id="inverted_horizontal_positive"),
        pytest.param((100, 500, 819, 100), id="inverted_vertical_positive"),
        pytest.param((100, 100, 99, 659), id="zero_width"),
        pytest.param((100, 100, 729, 99), id="zero_height"),
    ],
)
@pytest.mark.parametrize("role", ["frame", "normal", "geometry"])
def test_invalid_rectangles_are_rejected_independently(coords, role):
    _app()
    kwargs = {"major": 3}
    kwargs[role] = coords
    payload = encode(QByteArray(_geometry_payload(**kwargs)))
    _assert_layout_error(lambda: rl.decode_geometry(payload))


@pytest.mark.parametrize(
    "coords",
    [
        pytest.param((-2147483648, 20, 1, 579), id="unrepresentable_width"),
        pytest.param((10, -2147483648, 729, 1), id="unrepresentable_height"),
    ],
)
def test_unrepresentable_rectangle_dimensions_are_rejected(coords):
    _app()
    raw = _geometry_payload(major=3, frame=coords)
    _assert_layout_error(lambda: rl.decode_geometry(encode(QByteArray(raw))))


@pytest.mark.parametrize(
    "major,expected_length", [(1, 46), (2, 50), (3, 66)]
)
def test_negative_coordinate_geometry_is_accepted_for_supported_versions(
    major, expected_length
):
    _app()
    coords = (-1000, 100, -281, 659)
    raw = _geometry_payload(
        major=major, frame=coords, normal=coords, geometry=coords
    )
    assert len(raw) == expected_length
    decoded = rl.decode_geometry(encode(QByteArray(raw)))
    assert decoded is not None
    target = QMainWindow()
    try:
        assert target.restoreGeometry(decoded) is True
        assert target.size() == QSize(720, 560)
    finally:
        target.close()


@pytest.mark.parametrize(
    "major,role",
    [
        (1, "frame"),
        (1, "normal"),
        (2, "frame"),
        (2, "normal"),
        (3, "frame"),
        (3, "normal"),
        (3, "geometry"),
    ],
)
def test_invalid_rectangles_are_rejected_for_supported_versions(major, role):
    _app()
    invalid = (500, 100, 100, 659)  # both corners positive, but inverted
    kwargs = {"major": major}
    kwargs[role] = invalid
    raw = _geometry_payload(**kwargs)
    _assert_layout_error(lambda: rl.decode_geometry(encode(QByteArray(raw))))


@pytest.mark.parametrize(
    "coords",
    [
        pytest.param((-1000, 100, -281, 659), id="left_of_origin"),
        pytest.param((100, -1000, 819, -441), id="above_origin"),
    ],
)
def test_main_window_restores_valid_negative_coordinate_geometry(
    monkeypatch, tmp_path, coords
):
    _app()
    text = _geometry_text(frame=coords, normal=coords, geometry=coords)
    _write_settings(tmp_path, {"layout": {"window": text}})
    win = _new_main_window(monkeypatch, tmp_path)
    try:
        # Qt may move an off-screen saved position into the available screen;
        # the serialized structure and restored size remain deterministic.
        assert win.size() == QSize(720, 560)
        assert not win.isMaximized()
    finally:
        win.close()


@pytest.mark.parametrize(
    "coords",
    [
        pytest.param((-1000, 100, -281, 659), id="left_of_origin"),
        pytest.param((100, -1000, 819, -441), id="above_origin"),
    ],
)
def test_pdf_preview_restores_valid_negative_coordinate_geometry(tmp_path, coords):
    _app()
    root, archive_rel = _preview_root(tmp_path)
    text = _geometry_text(frame=coords, normal=coords, geometry=coords)
    tab = _tab_with_preview(root, archive_rel)
    try:
        tab.restore_layout({"pdf": text})
        assert tab.pdf_geometry == text
        tab.open_pdf()
        assert tab.pdf_window is not None
        # Qt may adjust the saved screen position, but the size is preserved.
        assert tab.pdf_window.size() == QSize(720, 560)
        assert tab.pdf_window.image._source is not None
        assert not tab.pdf_window.image._source.isNull()
        assert tab.pdf_geometry == text
    finally:
        if tab.pdf_window is not None:
            tab.pdf_window.close()


def test_invalid_rectangle_pdf_geometry_opens_preview_with_default_size(tmp_path):
    _app()
    root, archive_rel = _preview_root(tmp_path)
    invalid = _geometry_text(frame=(500, 100, 100, 659))
    tab = _tab_with_preview(root, archive_rel)
    try:
        tab.restore_layout({"pdf": invalid})
        assert tab.pdf_geometry is None
        tab.open_pdf()
        assert tab.pdf_window is not None
        assert tab.pdf_window.size() == QSize(*PdfWindow.DEFAULT_SIZE)
        assert tab.pdf_window.image._source is not None
        assert not tab.pdf_window.image._source.isNull()
        assert tab.pdf_geometry is None
    finally:
        if tab.pdf_window is not None:
            tab.pdf_window.close()


@pytest.mark.parametrize("corrupt_component", ["window", "pdf"])
def test_invalid_rectangle_recovery_preserves_other_components(
    monkeypatch, tmp_path, corrupt_component
):
    _app()
    valid_window, expected_window = _valid_window_geometry()
    valid_sections = _custom_sections_state()
    valid_pdf, _expected_pdf = _valid_pdf_geometry()
    invalid_rectangle = _geometry_text(
        frame=(500, 100, 100, 659),
        normal=_DEFAULT_RECT,
        geometry=_DEFAULT_RECT,
    )
    layout = {"window": valid_window, "sections": valid_sections, "pdf": valid_pdf}
    if corrupt_component == "window":
        layout["window"] = invalid_rectangle
    else:
        layout["pdf"] = invalid_rectangle
    _write_settings(
        tmp_path,
        {
            "layout": layout,
            "language": "fa",
            "first_run_done": True,
            "other_preference": {"keep": 1},
        },
    )
    win = _new_main_window(monkeypatch, tmp_path)
    try:
        settings = json.loads(_settings_path(tmp_path).read_text(encoding="utf-8"))
        assert settings["language"] == "fa"
        assert settings["first_run_done"] is True
        assert settings["other_preference"] == {"keep": 1}
        if corrupt_component == "window":
            assert win.size() == DEFAULT_WINDOW_SIZE
            _assert_custom_sections(win.review.sections)
            assert win.review.pdf_geometry == valid_pdf
        else:
            assert win.size() == expected_window
            _assert_custom_sections(win.review.sections)
            assert win.review.pdf_geometry is None
    finally:
        win.close()


# G. Failed dock-state restoration
def test_failed_dock_state_restoration_restores_default_sections():
    _app()
    area = _section_area()
    try:
        _make_custom_sections(area)
        assert area.docks[0].isHidden() and area.docks[2].isFloating()

        corrupt_state = base64.b64encode(b"not a Qt dock state").decode("ascii")
        area.restore(corrupt_state)
        _app().processEvents()
        _assert_default_sections(area)
    finally:
        area.close()


# H. State-version incompatibility
def test_incompatible_dock_state_version_restores_default_sections():
    _app()
    area = _section_area()
    try:
        default_state = area.saveState(STATE_VERSION)
        assert default_state
        _make_custom_sections(area)
        assert area.docks[0].isHidden() and area.docks[2].isFloating()

        # Valid Qt state, but saved under a different state version.
        incompatible = encode(area.saveState(STATE_VERSION + 1))
        area.restore(incompatible)
        _app().processEvents()

        # The current custom arrangement must not survive a failed restore.
        _assert_default_sections(area)
    finally:
        area.close()


# C05.2. Eight-byte truncated dock state
def test_eight_byte_truncated_dock_state_restores_default_sections():
    _app()
    truncated = _truncated_dock_state()
    assert len(truncated) == 8

    area = _section_area()
    try:
        expected_names = [dock.objectName() for dock in area.docks]
        _make_custom_sections(area)
        assert area.docks[0].isHidden()
        assert area.docks[2].isFloating()

        area.restore(encode(QByteArray(truncated)))
        _app().processEvents()

        assert [dock.objectName() for dock in area.docks] == expected_names
        assert set(expected_names) == set(SECTION_NAMES)
        _assert_default_sections(area)
    finally:
        area.close()


def test_eight_byte_truncated_dock_state_preserves_other_components(monkeypatch, tmp_path):
    _app()
    valid_window, expected_window = _valid_window_geometry(760, 700)
    valid_pdf, expected_pdf = _valid_pdf_geometry()
    truncated_sections = encode(QByteArray(_truncated_dock_state()))
    _write_settings(
        tmp_path,
        {
            "layout": {
                "window": valid_window,
                "sections": truncated_sections,
                "pdf": valid_pdf,
            },
            "language": "fa",
            "first_run_done": True,
            "other_preference": "keep me",
        },
    )
    archive = tmp_path / "Archive" / "1405-08"
    archive.mkdir(parents=True)
    shutil.copy2(PDF, archive / "OA-000001.pdf")

    win = _new_main_window(monkeypatch, tmp_path)
    try:
        win.show()
        _app().processEvents()
        assert win.size() == expected_window
        _assert_default_sections(win.review.sections)
        assert win.review.pdf_geometry == valid_pdf
        settings = json.loads(_settings_path(tmp_path).read_text(encoding="utf-8"))
        assert settings["language"] == "fa"
        assert settings["first_run_done"] is True
        assert settings["other_preference"] == "keep me"

        item = ReviewItem(
            lab_id="65040197",
            case_index=0,
            is_history=False,
            already_in_tracker=False,
            flags=[],
            selected=True,
            archive_path="Archive/1405-08/OA-000001.pdf",
            page=1,
        )
        win.review.items = [item]
        win.review.cases = [{}]
        win.review.refresh_table()
        win.review.table.selectRow(0)
        win.review.open_pdf()
        assert win.review.pdf_window is not None
        assert win.review.pdf_window.size() == expected_pdf
    finally:
        if win.review.pdf_window is not None:
            win.review.pdf_window.close()
        win.close()


# I. Invalid PDF preview geometry
@pytest.mark.parametrize("bad_pdf_geometry", _invalid_geometry_values())
def test_invalid_pdf_geometry_still_opens_preview(tmp_path, bad_pdf_geometry):
    _app()
    root, archive_rel = _preview_root(tmp_path)
    tab = _tab_with_preview(root, archive_rel)
    try:
        tab.restore_layout({"pdf": bad_pdf_geometry})
        assert tab.pdf_geometry is None
        tab.open_pdf()
        assert tab.pdf_window is not None
        assert tab.pdf_window.size() == QSize(*PdfWindow.DEFAULT_SIZE)
        assert tab.pdf_window.image._source is not None
        assert not tab.pdf_window.image._source.isNull()
        assert tab.pdf_geometry is None
    finally:
        if tab.pdf_window is not None:
            tab.pdf_window.close()


# J. Independent component recovery
@pytest.mark.parametrize(
    "corrupt_component",
    ["window", "sections", "pdf"],
)
def test_component_recovery_is_independent(monkeypatch, tmp_path, corrupt_component):
    valid_window, expected_window = _valid_window_geometry()
    valid_sections = _custom_sections_state()
    valid_pdf, expected_pdf = _valid_pdf_geometry()
    layout = {"window": valid_window, "sections": valid_sections, "pdf": valid_pdf}
    if corrupt_component == "window":
        layout["window"] = encode(QByteArray(b"\x01\xd9\xd0\xcb"))
    elif corrupt_component == "sections":
        layout["sections"] = encode(QByteArray(b"corrupt dock state"))
    else:
        layout["pdf"] = "فارسی"

    _write_settings(
        tmp_path,
        {
            "layout": layout,
            "language": "fa",
            "first_run_done": True,
            "other_preference": {"keep": 1},
        },
    )
    win = _new_main_window(monkeypatch, tmp_path)
    try:
        # Unrelated preferences are never modified just by starting up.
        settings = json.loads(_settings_path(tmp_path).read_text(encoding="utf-8"))
        assert settings["language"] == "fa"
        assert settings["first_run_done"] is True
        assert settings["other_preference"] == {"keep": 1}

        if corrupt_component == "window":
            assert win.size() == DEFAULT_WINDOW_SIZE
            _assert_custom_sections(win.review.sections)
            assert win.review.pdf_geometry == valid_pdf
        elif corrupt_component == "sections":
            assert win.size() == expected_window
            _assert_default_sections(win.review.sections)
            assert win.review.pdf_geometry == valid_pdf
        else:
            assert win.size() == expected_window
            _assert_custom_sections(win.review.sections)
            assert win.review.pdf_geometry is None
    finally:
        win.close()


# K. Missing or malformed settings
@pytest.mark.parametrize(
    "settings_text",
    [
        None,
        "{definitely not json",
        "[]",
        '{"layout": "not a dictionary"}',
        '{"layout": {}}',
        '{"language": "fa", "first_run_done": true}',
    ],
)
def test_missing_or_malformed_settings_start_with_defaults(monkeypatch, tmp_path, settings_text):
    if settings_text is not None:
        _write_raw_settings(tmp_path, settings_text)
    win = _new_main_window(monkeypatch, tmp_path)
    try:
        _assert_default_main_window(win)
    finally:
        win.close()


# L. Settings preservation
def test_settings_preserved_when_recovered_layout_is_saved(monkeypatch, tmp_path):
    _write_settings(
        tmp_path,
        {
            "language": "fa",
            "first_run_done": True,
            "other_preference": "keep me",
            "layout": {
                "window": encode(QByteArray(b"\x01\xd9\xd0\xcb")),
                "sections": "فارسی",
                "pdf": "not base64 !!!",
            },
        },
    )
    win = _new_main_window(monkeypatch, tmp_path)
    try:
        _assert_default_main_window(win)
        win.show()
        _app().processEvents()
        win.close()
        _app().processEvents()
    finally:
        win.close()

    saved = json.loads(_settings_path(tmp_path).read_text(encoding="utf-8"))
    assert saved["language"] == "fa"
    assert saved["first_run_done"] is True
    assert saved["other_preference"] == "keep me"
    assert isinstance(saved["layout"], dict)
    assert isinstance(decode(saved["layout"]["window"]), QByteArray)
    assert isinstance(decode(saved["layout"]["sections"]), QByteArray)
    assert list(_settings_path(tmp_path).parent.glob("*.tmp")) == []


# M. Persistence after recovery
def test_recovered_layout_persists_to_next_startup(monkeypatch, tmp_path):
    _write_settings(
        tmp_path,
        {
            "language": "fa",
            "first_run_done": True,
            "layout": {
                "window": "فارسی",
                "sections": "فارسی",
                "pdf": "فارسی",
            },
        },
    )
    first = _new_main_window(monkeypatch, tmp_path)
    try:
        _assert_default_main_window(first)
        first.show()
        first.resize(760, 700)
        _app().processEvents()
        saved_size = first.size()
        assert saved_size.width() == 760
        first.review.sections.docks[-1].hide()  # a valid custom change after recovery
        _app().processEvents()
        first.close()
        _app().processEvents()
    finally:
        first.close()

    saved = json.loads(_settings_path(tmp_path).read_text(encoding="utf-8"))
    assert saved["language"] == "fa"
    assert saved["first_run_done"] is True
    assert saved["layout"]["pdf"] is None
    assert decode(saved["layout"]["window"]) is not None
    assert decode(saved["layout"]["sections"]) is not None

    second = _new_main_window(monkeypatch, tmp_path)
    try:
        assert second.size() == saved_size
        assert second.review.sections.docks[-1].isHidden()
        assert not second.review.sections.docks[0].isHidden()
    finally:
        second.close()


# N. Reset layout
def test_reset_layout_restores_defaults_and_keeps_preferences(monkeypatch, tmp_path):
    valid_window, expected_window = _valid_window_geometry()
    valid_sections = _custom_sections_state()
    valid_pdf, expected_pdf = _valid_pdf_geometry()
    _write_settings(
        tmp_path,
        {
            "language": "fa",
            "first_run_done": True,
            "other_preference": 42,
            "layout": {
                "window": valid_window,
                "sections": valid_sections,
                "pdf": valid_pdf,
            },
        },
    )
    win = _new_main_window(monkeypatch, tmp_path)
    try:
        win.show()
        _app().processEvents()
        assert win.size() == expected_window
        _assert_custom_sections(win.review.sections)
        assert win.review.pdf_geometry == valid_pdf

        # Open a real preview so its geometry is restored and can be reset.
        archive = tmp_path / "Archive" / "1405-08"
        archive.mkdir(parents=True)
        shutil.copy2(PDF, archive / "OA-000001.pdf")
        item = ReviewItem(
            lab_id="65040197",
            case_index=0,
            is_history=False,
            already_in_tracker=False,
            flags=[],
            selected=True,
            archive_path="Archive/1405-08/OA-000001.pdf",
            page=1,
        )
        win.review.items = [item]
        win.review.cases = [{}]
        win.review.refresh_table()
        win.review.table.selectRow(0)
        win.review.open_pdf()
        assert win.review.pdf_window is not None
        assert win.review.pdf_window.size() == expected_pdf

        win.review.reset_btn.click()
        _app().processEvents()

        assert win.size() == DEFAULT_WINDOW_SIZE
        assert not win.isMaximized()
        _assert_default_sections(win.review.sections)
        assert win.review.pdf_geometry is None
        assert win.review.pdf_window.size() == QSize(*PdfWindow.DEFAULT_SIZE)

        current = json.loads(_settings_path(tmp_path).read_text(encoding="utf-8"))
        assert current["language"] == "fa"
        assert current["first_run_done"] is True
        assert current["other_preference"] == 42
    finally:
        if win.review.pdf_window is not None:
            win.review.pdf_window.close()
        win.close()
