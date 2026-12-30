"""Smoke tests: page preview renders, and the Review tab fills from real archived PDFs.

The Qt test runs offscreen and is skipped when PySide6 is not installed.
"""
import os
import shutil
from pathlib import Path

import pytest

from oilapp.organizer import organize
from oilapp.review import render_page

PDF_A = Path(__file__).resolve().parent.parent / "examples" / "d19-6504_261107_202710.pdf"


def _real_tracker():
    path = Path(__file__).resolve().parent.parent / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx"
    return path if path.exists() else None


def _organized_root(tmp_path):
    root = tmp_path / "OilApp"
    (root / "Inbox").mkdir(parents=True)
    shutil.copy(PDF_A, root / "Inbox" / "a.pdf")
    organize(root)
    return root


def test_render_page_returns_png(tmp_path):
    root = _organized_root(tmp_path)
    png = render_page(root, "Archive/1405-08/OA-000001.pdf", 1)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


def test_review_tab_loads_remembered_tracker_path(tmp_path):
    """Once an output path is set via Memory (as pick_new_output/
    pick_existing_output do), a freshly-opened ReviewTab fills it in as a
    DEFAULT on its own -- but this is only a convenience starting point, not
    a forced choice; the user still picks New/Existing explicitly each run."""
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QLineEdit

    from oilapp.review import Memory
    from oilapp.ui.main_window import ReviewTab

    QApplication.instance() or QApplication([])
    root = _organized_root(tmp_path)
    tracker = _real_tracker()
    if tracker is None:
        pytest.skip("real tracker not available")

    Memory(root).set_tracker_path(tracker)

    root_edit = QLineEdit(str(root))
    tab = ReviewTab(root_edit)
    assert tab.tracker_edit.text() == str(tracker)


def test_pick_new_output_derives_blank_schema_and_remembers_path(tmp_path, monkeypatch):
    """pick_new_output should not pop a real file dialog in tests -- patch
    QFileDialog.getSaveFileName to return a fixed path, then check the
    derived file has the real schema and Memory remembers it as the
    default for next time."""
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QFileDialog, QLineEdit

    from oilapp.review import Memory
    from oilapp.ui.main_window import ReviewTab

    QApplication.instance() or QApplication([])
    tracker = _real_tracker()
    if tracker is None:
        pytest.skip("real tracker not available")

    root = tmp_path / "app"
    root.mkdir()
    dest = tmp_path / "chosen" / "my_new_output.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(dest), "")))

    root_edit = QLineEdit(str(root))
    tab = ReviewTab(root_edit)
    tab.pick_new_output()

    assert dest.exists()
    assert tab.tracker_edit.text() == str(dest)
    assert Memory(root).tracker_path() == dest

    from openpyxl import load_workbook
    wb = load_workbook(dest, read_only=True, data_only=True)
    assert "Oil samples" in wb.sheetnames
    rows = [r for r in wb["Oil samples"].iter_rows(min_row=4, values_only=True) if any(v not in (None, "") for v in r)]
    assert rows == []  # blank, no data rows copied from the real tracker


def test_pick_schema_source_persists_and_is_used_by_new_output(tmp_path, monkeypatch):
    """Changing the schema source (settings-level) should make the NEXT
    'New file' derive from that file instead of the bundled default."""
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QFileDialog, QLineEdit

    from oilapp.review import Memory
    from oilapp.ui.main_window import ReviewTab

    QApplication.instance() or QApplication([])
    tracker = _real_tracker()
    if tracker is None:
        pytest.skip("real tracker not available")

    root = tmp_path / "app"
    root.mkdir()

    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(tracker), "")))
    root_edit = QLineEdit(str(root))
    tab = ReviewTab(root_edit)
    tab.pick_schema_source()

    assert Memory(root).schema_source() == tracker

    dest = tmp_path / "out.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(dest), "")))
    tab.pick_new_output()
    assert dest.exists()


def test_review_tab_fills_from_archived_pdfs(tmp_path):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QLineEdit

    from oilapp.ui.main_window import ReviewTab

    app = QApplication.instance() or QApplication([])
    root = _organized_root(tmp_path)
    root_edit = QLineEdit(str(root))
    tab = ReviewTab(root_edit)

    # Build without a tracker set yet: refuses with a message, builds nothing.
    tab.build()
    assert tab.items == []
    assert "output file" in tab.result.toPlainText().lower()

    tracker = _real_tracker()
    if tracker is None:
        pytest.skip("real tracker not available")
    tab.tracker_edit.setText(str(tracker))
    _timer = _auto_close_progress_dialogs()
    tab.build()
    _timer.stop()
    assert tab.table.rowCount() == len(tab.items) > 0
    assert tab.table.rowCount() == len(tab._row_items)
    assert app is not None


def test_review_item_override_is_actually_applied_on_merge(tmp_path):
    """Confirms the real gap this fixes: an override set on a ReviewItem (the
    same thing Edit field/Resolve text write to -- see main_window.py) is
    not just recorded, it changes what gets written to the tracker."""
    import shutil

    from oilapp.review import Memory, build_items, extract, merge_items

    REPO = Path(__file__).resolve().parent.parent
    TRACKER = REPO / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx"
    if not TRACKER.exists():
        pytest.skip("real tracker not available")

    root = _organized_root(tmp_path)
    cases = extract(root, tracker_path=TRACKER)
    items = build_items(cases, tracker_path=TRACKER, memory=Memory(root))
    # History records have device_name blanked, so only a current record can
    # show an override landing in a written cell.
    current = next(it for it in items if not it.is_history)

    overridden_name = "UI override smoke test value"
    current.selected = True
    current.overrides["device_name"] = overridden_name

    tracker_copy = tmp_path / "tracker_copy.xlsx"
    shutil.copy(TRACKER, tracker_copy)
    merge_items(items, cases, tracker_copy, tmp_path / "Backups")

    from openpyxl import load_workbook

    wb = load_workbook(tracker_copy, data_only=True)
    ws = wb["Oil samples"]
    header = [c.value for c in ws[3]]
    lab_col = header.index("Lab ID")
    device_col = header.index("Equipment description")
    row = next(r for r in ws.iter_rows(min_row=4) if r[lab_col].value == current.lab_id)
    assert overridden_name in str(row[device_col].value)


def test_splash_image_is_bundled_and_loads():
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QApplication

    from oilapp.config import ROOT

    QApplication.instance() or QApplication([])
    splash = ROOT / "assets" / "splash.png"
    assert splash.exists()
    pix = QPixmap(str(splash))
    assert not pix.isNull()
    assert pix.width() >= 960 and pix.width() > pix.height()


def test_splash_display_size_fits_available_screen():
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QSize

    from oilapp.ui.main_window import _splash_display_size

    image = QSize(1536, 1024)
    desktop = _splash_display_size(image, QSize(1920, 1080), 40)
    assert desktop == QSize(960, 640)
    compact = _splash_display_size(image, QSize(800, 600), 40)
    assert compact.width() <= 680 and compact.height() + 40 <= 510
    assert abs(compact.width() / compact.height() - 1.5) < 0.01
    assert _splash_display_size(QSize(320, 200), QSize(1920, 1080), 40) == QSize(320, 200)


def test_in_app_icons_render_and_app_icon_files_exist():
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QApplication

    from oilapp.config import ROOT
    from oilapp.ui import icons

    QApplication.instance() or QApplication([])
    for fn in (icons.import_pdf, icons.extract_data, icons.validate, icons.export_excel):
        assert not fn().isNull()
    png = ROOT / "assets" / "icon.png"
    ico = ROOT / "assets" / "icon.ico"
    assert QPixmap(str(png)).size().width() == 512
    assert not QPixmap(str(ico)).isNull()
    # Read the ICO directory rather than relying on platform-specific icon engines.
    data = ico.read_bytes()
    assert data[:4] == b"\x00\x00\x01\x00"
    count = int.from_bytes(data[4:6], "little")
    assert {16, 24, 32, 48, 64, 128, 256} <= {
        data[6 + 16 * i] or 256 for i in range(count)
    }



def _auto_close_progress_dialogs():
    """Modal progress dialogs wait for the user's Close click; tests close them."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from oilapp.ui.progress_dialog import ProgressDialog

    def tick():
        for w in QApplication.topLevelWidgets():
            if isinstance(w, ProgressDialog) and not w._running and w.isVisible():
                w.accept()

    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(50)
    return timer


def test_first_run_opens_maximized_then_normal(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    import oilapp.ui.main_window as mw

    QApplication.instance() or QApplication([])
    monkeypatch.setattr(mw, "_app_root", lambda: tmp_path)

    first = mw.MainWindow()
    mw._show_main_window(first)
    assert first.isMaximized()
    assert (tmp_path / "config" / "ui.json").exists()

    second = mw.MainWindow()
    mw._show_main_window(second)
    assert not second.isMaximized()


def test_about_dialog_builds_with_credits_and_version():
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QLabel

    from oilapp.config import APP_NAME, APP_VERSION
    from oilapp.ui.about import AboutDialog

    QApplication.instance() or QApplication([])
    dlg = AboutDialog()
    assert dlg.isModal()
    texts = " ".join(lbl.text() for lbl in dlg.findChildren(QLabel))
    assert APP_NAME in texts and APP_VERSION in texts and "PySide6" in texts


def test_progress_dialog_counts_outcomes_and_reports_result():
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from oilapp.progress import Event
    from oilapp.ui.progress_dialog import ProgressDialog

    QApplication.instance() or QApplication([])
    dlg = ProgressDialog("test")
    got = {}

    def job(emit):
        emit(Event("organize", "Checking a.pdf", index=1, total=3))
        emit(Event("organize", "moved: a.pdf", index=1, total=3, level="ok", outcome="moved"))
        emit(Event("organize", "error: b.pdf", index=2, total=3, level="error", outcome="error"))
        emit(Event("organize", "duplicate: c.pdf", index=3, total=3, level="warn", outcome="duplicate"))
        return "ok-result"

    _timer = _auto_close_progress_dialogs()
    dlg.run(job, lambda r: got.setdefault("done", r), lambda m: got.setdefault("fail", m))
    assert got == {"done": "ok-result"}
    assert dlg._labels["total"].text() == "3"
    assert dlg._labels["completed"].text() == "3"
    assert dlg._labels["successful"].text() == "1"
    assert dlg._labels["failed"].text() == "1"
    assert dlg._labels["skipped"].text() == "1"
    assert dlg.close_btn.isEnabled()
    _timer.stop()


def test_splash_window_cannot_close_until_ready_and_min_time():
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QCloseEvent, QPixmap
    from PySide6.QtWidgets import QApplication

    import oilapp.ui.main_window as mw
    from oilapp.config import ROOT

    QApplication.instance() or QApplication([])
    pix = QPixmap(str(ROOT / "assets" / "splash.png")).scaledToWidth(480)
    splash = mw.SplashWindow(pix, min_ms=10_000)
    assert splash.windowFlags() & mw.Qt.WindowStaysOnTopHint

    ev = QCloseEvent()
    splash.closeEvent(ev)
    assert not ev.isAccepted()  # not ready and not yet 3 s
    splash.mark_ready()
    splash._min_done = True
    ev = QCloseEvent()
    splash.closeEvent(ev)
    assert ev.isAccepted()


def test_flag_guide_search_and_help_menu_shortcut():
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    import oilapp.ui.main_window as mw
    from oilapp.ui.widgets import FlagGuideDialog

    QApplication.instance() or QApplication([])
    dlg = FlagGuideDialog()
    dlg.search.setText("date order")
    text = dlg.view.toPlainText()
    assert "DATE_ORDER" in text and "SITE_UNKNOWN" not in text
    dlg.search.setText("zzzz")
    assert "Nothing matches" in dlg.view.toPlainText()
    dlg.search.setText("")
    assert "SITE_UNKNOWN" in dlg.view.toPlainText()

    win = mw.MainWindow()
    actions = [a for m in win.menuBar().actions() for a in m.menu().actions()]
    guide = next(a for a in actions if a.text() == "Flag guide")
    assert guide.shortcut().toString() == "F1"


def test_windows_icon_is_complete():
    """A cut-off .ico once reached main: every listed image must be fully present."""
    import struct

    from oilapp.config import ROOT

    data = (ROOT / "assets" / "icon.ico").read_bytes()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1)
    sizes = set()
    for i in range(count):
        width, _, _, _, _, _, size, offset = struct.unpack("<BBBBHHII", data[6 + 16 * i:22 + 16 * i])
        blob = data[offset:offset + size]
        assert len(blob) == size
        if blob.startswith(b"\x89PNG"):
            assert blob[-8:-4] == b"IEND"
        else:  # classic bitmap entry: 40-byte header, 32-bit pixels, 1-bit mask
            side = width or 256
            assert struct.unpack("<I", blob[:4])[0] == 40
            assert size == 40 + side * side * 4 + (side + 31) // 32 * 4 * side
        sizes.add(width or 256)
    assert {16, 32, 48, 256} <= sizes


def test_review_rows_are_dropped_when_the_output_file_changes(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QFileDialog, QLineEdit

    from oilapp.ui.main_window import ReviewTab

    QApplication.instance() or QApplication([])
    tab = ReviewTab(QLineEdit(str(tmp_path)))
    target = str(tmp_path / "out.xlsx")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (target, ""))
    tab.items, tab.cases = ["stale"], ["stale"]
    tab.refresh_table = lambda: None
    tab.pick_new_output()
    assert tab.items == [] and tab.tracker_edit.text() == target
    tab.pick_new_output()  # same name again: refused, and nothing stays selected
    assert tab.tracker_edit.text() == ""


def test_cancel_stops_the_job_and_reports_it():
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import time

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from oilapp.progress import Event
    from oilapp.ui.progress_dialog import ProgressDialog

    QApplication.instance() or QApplication([])
    dialog = ProgressDialog("t")
    failed, done = [], []

    def job(emit):
        for i in range(500):
            emit(Event("extract", f"file {i}"))
            time.sleep(0.01)

    QTimer.singleShot(100, dialog.cancel)
    QTimer.singleShot(600, dialog.accept)
    dialog.run(job, done.append, failed.append)
    assert done == [] and failed and failed[0].startswith("cancelled")


def test_splash_start_button_opens_the_app_only_when_ready():
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QApplication

    import oilapp.ui.main_window as mw
    from oilapp.config import ROOT

    QApplication.instance() or QApplication([])
    splash = mw.SplashWindow(QPixmap(str(ROOT / "assets" / "splash.png")), min_ms=10_000)
    opened = []
    splash.startup_closed.connect(lambda: opened.append(1))
    splash.show()
    assert not splash.start_btn.isEnabled()
    splash.mark_ready()
    splash._mark_min_done()
    assert splash.start_btn.isEnabled()
    splash.start_btn.click()
    assert opened == [1] and not splash.isVisible()


def test_persian_field_picker_displays_labels_and_returns_parser_key(monkeypatch):
    pytest.importorskip("PySide6")
    from oilapp import i18n
    from oilapp.ui import main_window

    def choose(_parent, _title, _prompt, labels, _index, _editable):
        assert len(labels) == len(set(labels)) == len(main_window.EDITABLE_FIELDS)
        assert "ساعت کارکرد دستگاه" in labels
        assert "device_hours" not in labels
        return "ساعت کارکرد دستگاه", True

    monkeypatch.setattr(main_window.QInputDialog, "getItem", choose)
    previous = i18n.language()
    try:
        i18n.set_language("fa")
        assert main_window._choose_editable_field(None, "اصلاح اطلاعات", "") == "device_hours"
    finally:
        i18n.set_language(previous)
