"""Remaining FA audit items: actual widgets, settings and untranslated diagnostics."""
import logging
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton, QTabWidget, QToolButton

from oilapp import i18n
from oilapp.fa import FA
from oilapp.flags import FLAGS
from oilapp.review import ReviewItem
from oilapp.safeio import ReplacementDurabilityError
from oilapp.ui import main_window as mw, theme
from oilapp.ui.widgets import Foldable


@pytest.fixture
def ui(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    old = i18n.language()
    old_font, old_style, old_direction = app.font(), app.styleSheet(), app.layoutDirection()
    existing = set(app.topLevelWidgets())
    monkeypatch.setattr(mw, "_app_root", lambda: tmp_path)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    i18n.set_language("en")
    theme.apply(app, "en")
    yield app
    for w in app.topLevelWidgets():
        if isinstance(w, mw.MainWindow) and w not in existing:
            w.close()
            w.deleteLater()
    app.processEvents()
    i18n.set_language(old)
    theme.apply(app, old)
    app.setFont(old_font)
    app.setStyleSheet(old_style)
    app.setLayoutDirection(old_direction)


def test_missing_translation_is_diagnosed_once_and_keeps_original(caplog):
    old = i18n.language()
    try:
        i18n.set_language("fa")
        with caplog.at_level(logging.WARNING):
            assert i18n.tr("FA unknown test string") == "FA unknown test string"
            assert i18n.tr("FA unknown test string") == "FA unknown test string"
        assert sum("FA unknown test string" in r.message for r in caplog.records) == 1
    finally:
        i18n.set_language(old)


def test_all_manifest_flags_have_labels():
    assert not set(FLAGS) - FA.keys()


@pytest.mark.parametrize("settings,locale,expected", [
    ({}, "fa_IR", "fa"), ({}, "en_US", "en"), ({}, "de_DE", "en"),
    ({"language": "en"}, "fa_IR", "en"), ({"language": "fa"}, "en_US", "fa"),
    ({"language": []}, "fa_IR", "fa"), ({"language": "unknown"}, "en_US", "en"),
])
def test_startup_language(settings, locale, expected):
    assert i18n.startup_language(settings, locale) == expected


def test_theme_reverses_layout_and_updates_existing_fold(ui):
    fold = Foldable("title", "body", expanded=False)
    try:
        theme.apply(ui, "fa")
        assert ui.layoutDirection() == Qt.RightToLeft
        assert fold.button.arrowType() == Qt.LeftArrow
        assert "margin-left: 4px" in ui.styleSheet()
        theme.apply(ui, "en")
        assert ui.layoutDirection() == Qt.LeftToRight
        assert fold.button.arrowType() == Qt.RightArrow
        assert "margin-right: 4px" in ui.styleSheet()
    finally:
        fold.close()


def test_live_switch_preserves_review_and_localizes_widgets(ui, tmp_path, monkeypatch):
    win = mw.MainWindow()
    win.show()
    tab = win.review
    win.root_edit.setText(str(tmp_path / "work-پروژه"))
    tab.tracker_edit.setText(str(tmp_path / "oil.xlsx"))
    item = ReviewItem(lab_id="65040189", case_index=0, sample_index=0,
                      is_history=False, already_in_tracker=False, selected=True,
                      flags=["DATE_INVALID"], needs_text=False, overrides={"code": "A-123"})
    tab.items = [item]
    tab.cases = [{"code": "original"}]
    tab.filter.setCurrentIndex(1)
    tab.exclude_dups.setChecked(False)
    tab.refresh_table()
    tab.table.selectRow(0)
    tab.result.append("Prior log")
    tab.sections.docks[0].hide()
    win.findChild(QTabWidget).setCurrentIndex(1)
    monkeypatch.setattr(mw, "render_page", lambda *a: (Path(__file__).resolve().parents[1] / "assets/icon.png").read_bytes())
    tab.open_pdf()
    pdf = tab.pdf_window
    assert pdf is not None
    i18n.save_setting(mw._first_run_marker(), "unrelated", 42)
    win.choose_language("fa")
    assert i18n.language() == "fa"
    assert ui.layoutDirection() == Qt.RightToLeft
    assert tab.table.horizontalHeaderItem(1).text() == FA["Lab ID"]
    assert tab.table.item(0, 2).text() == "جاری"
    assert tab.table.item(0, 1).text() == "65040189"
    assert tab.table.item(0, 0).checkState() == Qt.Checked
    assert tab.items[0] is item and item.overrides == {"code": "A-123"}
    assert tab.filter.currentIndex() == 1 and tab.filter.itemText(1) == FA["Only flagged"]
    assert not tab.exclude_dups.isChecked()
    assert win.findChild(QTabWidget).currentIndex() == 1
    assert tab.sections.docks[0].isHidden()
    assert tab.sections.docks[0].windowTitle() == FA["Instructions"]
    assert tab.pdf_window is pdf and FA["Review PDF"] in pdf.windowTitle()
    assert tab.result.toPlainText() == "Prior log"
    assert win.root_edit.text().endswith("work-پروژه")
    assert tab.tracker_edit.text().endswith("oil.xlsx")
    assert win.root_edit.layoutDirection() == Qt.LeftToRight
    assert tab.new_output_btn.text() == FA["New file..."]
    assert i18n.read_settings(mw._first_run_marker())["unrelated"] == 42
    win.choose_language("en")
    assert i18n.language() == "en"
    assert ui.layoutDirection() == Qt.LeftToRight
    assert tab.table.item(0, 2).text() == "current"
    assert tab.new_output_btn.text() == "New file..."
    assert tab.pdf_window is pdf and "Review PDF" in pdf.windowTitle()
    pdf.close()


def test_persian_exception_details_are_actionable_and_preserved(ui):
    i18n.set_language("fa")
    err = PermissionError("denied: C:/data/oil.xlsx")
    result = i18n.explain_error(err)
    assert "دسترسی" in result and "denied: C:/data/oil.xlsx" in result
    durable = i18n.explain_error(ReplacementDurabilityError("replacement completed; verify"))
    assert "پیش از" in durable and "replacement completed; verify" in durable
    unknown = i18n.explain_error(ValueError("unexpected detail"))
    assert "جزئیات فنی" in unknown and "unexpected detail" in unknown


def test_static_and_dynamic_translation_catalogs_cover_ui():
    import ast
    from oilapp import flag_guide
    from oilapp.ui.about import CREDITS
    from oilapp.ui.progress_dialog import COUNTER_LABELS, FAILED, SKIPPED, SUCCESS
    source = Path(__file__).resolve().parents[1] / "src/oilapp"
    keys = set(FLAGS) | set(mw.COLUMNS + mw.EDITABLE_FIELDS + mw.FILTER_LABELS + mw.TAB_LABELS)
    keys.update(CREDITS)
    keys.update(caption for _, caption in COUNTER_LABELS)
    keys.update(FAILED | SKIPPED | SUCCESS | {"INFO", "OK", "WARN", "ERROR"})
    for title, rows in flag_guide.GROUPS:
        keys.add(title)
        keys.update(key for row in rows for key in row)
    keys.update(key for row in flag_guide.FILE_OUTCOMES for key in row)
    keys.add(flag_guide.NOT_SHOWN)
    for path in source.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            indexes = {"tr": [0], "localized": [1], "_step_label": [1, 2], "_intro_fold": [0, 1]}
            for i in indexes.get(node.func.id, []):
                if len(node.args) > i and isinstance(node.args[i], ast.Constant):
                    keys.add(node.args[i].value)
    assert not keys - FA.keys()
    assert all(FA[key].strip() for key in keys)
    # Reject silently overwritten duplicate dictionary entries.
    catalog = ast.parse((source / "fa.py").read_text(encoding="utf-8"))
    assignments = [n.value for n in catalog.body if isinstance(n, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == "FA" for t in n.targets)]
    raw_keys = [n.value for n in assignments[0].keys]
    assert len(raw_keys) == len(set(raw_keys))


def test_standard_qt_buttons_switch_back_to_english(ui):
    from PySide6.QtWidgets import QDialogButtonBox
    theme.apply(ui, "fa")
    first = QDialogButtonBox(QDialogButtonBox.Cancel)
    assert first.button(QDialogButtonBox.Cancel).text() != "Cancel"
    theme.apply(ui, "en")
    second = QDialogButtonBox(QDialogButtonBox.Cancel)
    assert second.button(QDialogButtonBox.Cancel).text() == "Cancel"


def test_failed_language_save_keeps_current_language_and_checked_action(ui, monkeypatch):
    win = mw.MainWindow()
    def fail(*args):
        raise PermissionError("denied")
    monkeypatch.setattr(mw, "save_setting", fail)
    win.language_actions["fa"].trigger()
    assert i18n.language() == "en"
    assert win.language_actions["en"].isChecked()
    assert win.review.new_output_btn.text() == "New file..."


def test_error_monitor_retains_raw_detail_in_log(ui):
    from oilapp.ui.progress_dialog import ProgressDialog
    i18n.set_language("fa")
    dialog = ProgressDialog("test")
    failures = []
    dialog._on_fail = failures.append
    message = i18n.explain_error(PermissionError("denied <f> xlsx"))
    dialog._bad(message)
    assert "دسترسی" in dialog.status.text()
    assert "denied <f>" not in dialog.status.text()
    assert "denied <f>" in dialog.log.toPlainText()
    assert failures == [message]
    log = mw.PlainLog()
    log.append(message)
    assert log.toPlainText() == message
