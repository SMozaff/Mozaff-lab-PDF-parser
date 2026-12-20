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
    tab.build()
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
    # A current (non-history) sample already in the tracker: history records
    # have device_name blanked by mapping.py regardless of any override
    # (blueprint Sec. 8 -- current-sample-only metadata), so only a current
    # record can show an override actually landing in a written cell. The
    # real tracker's "Equipment description" is empty for this Lab ID, so
    # this also exercises the ordinary fill-empty path, not a new row.
    current_in_tracker = next(
        it for it in items if not it.is_history and it.already_in_tracker
    )

    overridden_name = "UI override smoke test value"
    current_in_tracker.selected = True
    current_in_tracker.overrides["device_name"] = overridden_name

    tracker_copy = tmp_path / "tracker_copy.xlsx"
    shutil.copy(TRACKER, tracker_copy)
    merge_items(items, cases, tracker_copy, tmp_path / "Backups")

    from openpyxl import load_workbook

    wb = load_workbook(tracker_copy, data_only=True)
    ws = wb["Oil samples"]
    header = [c.value for c in ws[3]]
    lab_col = header.index("Lab ID")
    device_col = header.index("Equipment description")
    row = next(r for r in ws.iter_rows(min_row=4) if r[lab_col].value == current_in_tracker.lab_id)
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
    assert not QPixmap(str(splash)).isNull()


def test_in_app_icons_render_and_app_icon_files_exist():
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from oilapp.config import ROOT
    from oilapp.ui import icons

    QApplication.instance() or QApplication([])
    for fn in (icons.import_pdf, icons.extract_data, icons.validate, icons.export_excel):
        assert not fn().isNull()
    assert (ROOT / "assets" / "icon.png").exists()
    assert (ROOT / "assets" / "icon.ico").exists()


def test_first_run_opens_fullscreen_then_normal(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    import oilapp.ui.main_window as mw

    QApplication.instance() or QApplication([])
    monkeypatch.setattr(mw, "_app_root", lambda: tmp_path)

    first = mw.MainWindow()
    mw._show_main_window(first)
    assert first.isFullScreen()
    assert (tmp_path / "config" / "ui.json").exists()

    second = mw.MainWindow()
    mw._show_main_window(second)
    assert not second.isFullScreen()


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
