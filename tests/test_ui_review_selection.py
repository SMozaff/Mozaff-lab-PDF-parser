"""C03: ReviewItem.selected is the single source of truth for review checks.

These tests drive real QTableWidget checkbox state and filter signals in an
offscreen PySide6 session. They must not rely on assigning ReviewItem.selected
directly when simulating a reviewer's checkbox action.
"""
import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit  # noqa: E402

from oilapp.review import Memory, ReviewItem, build_items  # noqa: E402
from oilapp.tracker import derive_blank_template, read_rows  # noqa: E402
from oilapp.ui.main_window import ReviewTab  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TRACKER = ROOT / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx"
GOLDEN = ROOT / "tests" / "golden" / "65040189.json"


def _app():
    global _APP
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    _APP = app
    return app


def _item(
    lab_id,
    *,
    case_index=0,
    sample_index=0,
    is_history=False,
    selected=None,
    flags=(),
    already_in_tracker=False,
    is_duplicate=False,
    needs_text=False,
    overrides=None,
):
    if selected is None:
        selected = not is_history and not is_duplicate
    return ReviewItem(
        lab_id=lab_id,
        case_index=case_index,
        sample_index=sample_index,
        is_history=is_history,
        already_in_tracker=already_in_tracker,
        flags=list(flags),
        selected=selected,
        needs_text=needs_text,
        overrides=dict(overrides or {}),
        is_duplicate=is_duplicate,
    )


def _tab(tmp_path, items=None, cases=None):
    _app()
    root = tmp_path / "review-root"
    root.mkdir(parents=True, exist_ok=True)
    tab = ReviewTab(QLineEdit(str(root)))
    if items is not None:
        tab.items = list(items)
        tab.cases = list(cases or [])
        tab.refresh_table()
    return tab


def _row(tab, item):
    return next(i for i, candidate in enumerate(tab._row_items)
                if candidate is item)


def _checkbox(tab, item):
    return tab.table.item(_row(tab, item), 0)


def _set_checked(tab, item, checked):
    _checkbox(tab, item).setCheckState(Qt.Checked if checked else Qt.Unchecked)


def _visible_lab_ids(tab):
    return [it.lab_id for it in tab._row_items]


def test_search_and_sort_keep_checkbox_and_focus_on_the_correct_sample(tmp_path):
    first = _item("9001", selected=True)
    second = _item("2001", case_index=1, selected=False)
    tab = _tab(tmp_path, [first, second])
    tab.table.selectRow(0)

    tab._sort_table(1)
    assert _visible_lab_ids(tab) == ["9001", "2001"]
    tab._sort_table(1)
    assert _visible_lab_ids(tab) == ["2001", "9001"]
    assert tab._selected_item() is first

    tab.search.setText("2001")
    assert _visible_lab_ids(tab) == ["2001"]
    assert tab._selected_item() is None
    tab.set_all_shown(True)
    assert first.selected and second.selected
    tab.search.clear()
    assert _checkbox(tab, first).checkState() == Qt.Checked
    assert _checkbox(tab, second).checkState() == Qt.Checked


@pytest.mark.parametrize("width,height,orientation,wide_text", [
    (720, 700, Qt.Vertical, False),
    (800, 600, Qt.Horizontal, False),
    (1280, 800, Qt.Horizontal, False),
    # Wider translated/platform font metrics must reflow rather than dictate
    # the minimum width of the entire window.
    (720, 700, Qt.Vertical, True),
    (800, 600, Qt.Horizontal, True),
])
def test_review_inspection_follows_selection_and_fits_available_width(tmp_path, width, height, orientation, wide_text):
    import fitz
    from oilapp.ui.theme import QSS

    first = _item("12340001")
    second = _item("12340002", sample_index=1)
    first.archive_path = second.archive_path = "Archive/report.pdf"
    second.page = 2
    tab = _tab(tmp_path, [first, second])
    archive = tab.root() / first.archive_path
    archive.parent.mkdir()
    with fitz.open() as pdf:
        for lab in ("1234-0001", "1234-0002"):
            pdf.new_page().insert_text((40, 40), lab)
        pdf.save(archive)

    app = _app()
    previous_style = app.styleSheet()
    try:
        app.setStyleSheet(QSS.replace('14px', '22px') if wide_text else QSS)
        tab.resize(width, height)
        tab.show()
        tab.table.selectRow(0)
        tab._inspect_pdf()
        app.processEvents()
        assert tab.width() <= width and tab.height() <= height, {
            "window": tab.size().toTuple(), "minimum": tab.minimumSizeHint().toTuple(),
            "docks": {dock.objectName(): dock.minimumSizeHint().toTuple() for dock in tab.sections.docks},
            "splitter": tab.samples_splitter.minimumSizeHint().toTuple(),
        }
        assert tab.build_btn.isVisible() and tab.merge_btn.isVisible()
        assert tab.samples_splitter.orientation() == orientation
        assert tab.inspection.view.height() >= 100
        assert tab.inspection.controls_layout.rowCount() == 2
        assert tab.inspection.rect().contains(tab.inspection.page_label.geometry())
        assert not tab.inspection.page_label.geometry().intersects(tab.inspection.source.geometry())
        # Controls must fit their own allocated layout, not merely remain
        # nominally visible while clipped or overlaid by the next section.
        for controls in (tab.layout().itemAt(0).layout(), tab.inspection.controls_layout):
            visible = [controls.itemAt(i) for i in range(controls.count())
                       if controls.itemAt(i).widget() is not None and not controls.itemAt(i).isEmpty()]
            for i, item in enumerate(visible):
                assert controls.geometry().contains(item.geometry())
                assert item.geometry().width() >= item.minimumSize().width()
                assert all(not item.geometry().intersects(other.geometry()) for other in visible[i + 1:])
        assert tab.inspection.view.pageNavigator().currentPage() == 0
        assert tab.inspection.view.searchModel().searchString() == "1234-0001"
        assert tab.inspection.next.isEnabled()
        tab.table.selectRow(1)
        assert tab.inspection.view.pageNavigator().currentPage() == 1
        assert not tab.inspection.next.isEnabled()
        tab.inspection.previous.click()
        assert tab.inspection.view.pageNavigator().currentPage() == 0
        tab.reset_review()
        assert tab.inspection.isHidden()
        assert tab.inspection.view.document().pageCount() == 0
    finally:
        tab.close()
        app.setStyleSheet(previous_style)


@pytest.mark.parametrize("code", ["en", "fa"])
def test_main_window_and_inspection_fit_in_both_languages(tmp_path, monkeypatch, code):
    from oilapp.i18n import language, set_language
    from oilapp.ui import main_window, theme

    monkeypatch.chdir(tmp_path)
    app = _app()
    previous_language = language()
    previous_style, previous_font, previous_direction = app.styleSheet(), app.font(), app.layoutDirection()
    set_language(code)
    theme.apply(app, code)
    window = main_window.MainWindow()
    try:
        window.tabs.setCurrentIndex(1)
        window.resize(800, 600)
        window.show()
        window.review.inspection.show()
        app.processEvents()
        assert window.width() <= 800 and window.height() <= 600, {
            "window": window.size().toTuple(), "minimum": window.minimumSizeHint().toTuple(),
            "review": window.review.minimumSizeHint().toTuple(),
            "inspector": window.review.inspection.minimumSizeHint().toTuple(),
            "docks": {dock.objectName(): dock.minimumSizeHint().toTuple()
                      for dock in window.review.sections.docks},
        }
        assert window.review.table.isVisible()
        assert window.review.inspection.view.height() >= 100
        controls = window.review.inspection.controls_layout
        assert controls.geometry().height() >= max(controls.minimumSize().height(), controls.heightForWidth(controls.geometry().width()))
        for i in range(controls.count()):
            item = controls.itemAt(i)
            if not item.isEmpty():
                assert controls.geometry().contains(item.geometry())
        assert window.review.build_btn.isVisible() and window.review.merge_btn.isVisible()
    finally:
        window.hide()
        window.deleteLater()
        app.processEvents()
        set_language(previous_language)
        theme.apply(app, previous_language)
        app.setStyleSheet(previous_style)
        app.setFont(previous_font)
        app.setLayoutDirection(previous_direction)


def test_review_inspection_at_high_dpi():
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q",
         f"{__file__}::test_review_inspection_follows_selection_and_fits_available_width",
         f"{__file__}::test_main_window_and_inspection_fit_in_both_languages"],
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_SCALE_FACTOR": "1.5"},
        capture_output=True, text=True, timeout=45, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_progress_distinguishes_held_files_from_success(tmp_path):
    from oilapp.progress import Event
    from oilapp.ui.progress_dialog import ProgressDialog

    _app()
    dialog = ProgressDialog("Organize")
    dialog._discard_cancelled_result = False
    dialog._on_done = list
    dialog.handle(Event("organize", "Checking first file", index=1, total=2))
    assert dialog.progress.value() == 0
    dialog.handle(Event("organize", "Moved", index=1, total=2, outcome="moved"))
    dialog.handle(Event("organize", "Held", index=2, total=2, outcome="held"))
    dialog._ok([])
    assert dialog.progress.value() == dialog.progress.maximum() == 2
    assert "held or skipped" in dialog.status.text()


def _all_controls(tab):
    """Map item identity -> (model selected, checkbox state, checkable/enabled)."""
    result = {}
    for row, it in enumerate(tab._row_items):
        cell = tab.table.item(row, 0)
        result[id(it)] = (
            it.selected,
            cell.checkState() == Qt.Checked,
            bool(cell.flags() & Qt.ItemIsUserCheckable),
            bool(cell.flags() & Qt.ItemIsEnabled),
        )
    return result


def _case(labs=("1234-0001", "1234-0002"), *, serial="OA-000001",
          archive="Archive/1405-08/OA-000001.pdf", flags=None):
    case = copy.deepcopy(json.loads(GOLDEN.read_text(encoding="utf-8"))["case"])
    case["samples"] = case["samples"][:len(labs)]
    for sample, lab in zip(case["samples"], labs):
        sample["lab_id_hyphenated"] = lab
    for measurement in case["meas"]:
        vals = list(measurement.get("vals") or [])
        measurement["vals"] = vals[:len(labs)] + [""] * max(0, len(labs) - len(vals))
    case["_serial"] = serial
    case["_archive_path"] = archive
    case["_source_file"] = Path(archive).name
    case["_flags"] = list(flags or [])
    case["_index_duplicate"] = False
    return case


def _auto_close_progress_dialogs():
    from PySide6.QtCore import QTimer
    from oilapp.ui.progress_dialog import ProgressDialog

    def tick():
        from PySide6.QtWidgets import QMessageBox

        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, QMessageBox) and widget.isVisible():
                widget.button(QMessageBox.Yes).click()
            if isinstance(widget, ProgressDialog) and not widget._running and widget.isVisible():
                widget.accept()

    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(50)
    return timer


# A. Immediate model synchronization
def test_checkbox_changes_update_model_immediately(tmp_path):
    current = _item("11111111", sample_index=0, selected=True)
    history = _item("11111112", sample_index=1, is_history=True, selected=False)
    tab = _tab(tmp_path, [current, history], [{}])

    assert _checkbox(tab, current).checkState() == Qt.Checked
    _set_checked(tab, current, False)
    assert current.selected is False
    assert history.selected is False

    _set_checked(tab, current, True)
    assert current.selected is True
    assert history.selected is False

    _set_checked(tab, history, True)
    assert history.selected is True
    assert current.selected is True


# B. Current sample exclusion survives filtering
def test_unchecked_current_sample_stays_unchecked_across_filters(tmp_path):
    current = _item("11111111", sample_index=0, selected=True)
    history = _item("11111112", sample_index=1, is_history=True, selected=False)
    tab = _tab(tmp_path, [current, history], [{}])

    _set_checked(tab, current, False)
    assert current.selected is False

    tab.filter.setCurrentIndex(2)  # History only hides the current sample
    assert _visible_lab_ids(tab) == ["11111112"]
    assert current.selected is False

    tab.filter.setCurrentIndex(0)
    assert _visible_lab_ids(tab) == ["11111111", "11111112"]
    assert _checkbox(tab, current).checkState() == Qt.Unchecked
    assert current.selected is False

    # Repeated transitions must not resurrect the excluded current sample.
    for mode in (2, 0, 2, 0):
        tab.filter.setCurrentIndex(mode)
    assert _checkbox(tab, current).checkState() == Qt.Unchecked
    assert current.selected is False


# C. History sample approval survives filtering
def test_checked_history_sample_stays_checked_across_filters(tmp_path):
    current = _item("11111111", sample_index=0, selected=True)
    history = _item("11111112", sample_index=1, is_history=True, selected=False)
    flagged = _item("11111113", sample_index=2, flags=["UNMAPPED_GLYPH"],
                    selected=True)
    tab = _tab(tmp_path, [current, history, flagged], [{}])

    _set_checked(tab, history, True)
    assert history.selected is True

    tab.filter.setCurrentIndex(1)  # Only flagged hides unflagged history
    assert _visible_lab_ids(tab) == ["11111113"]
    assert history.selected is True

    tab.filter.setCurrentIndex(0)
    assert _checkbox(tab, history).checkState() == Qt.Checked
    assert history.selected is True


# D. All filter modes preserve each selection
def test_all_filter_modes_preserve_individual_selections(tmp_path):
    cur_plain = _item("11111111", sample_index=0, selected=True)
    hist_plain = _item("11111112", sample_index=1, is_history=True, selected=False)
    cur_flagged = _item("11111113", sample_index=2,
                        flags=["UNMAPPED_GLYPH"], selected=True)
    hist_flagged_tracked = _item(
        "11111114", sample_index=3, is_history=True,
        flags=["UNMAPPED_GLYPH"], already_in_tracker=True, selected=False)
    tab = _tab(tmp_path, [cur_plain, hist_plain, cur_flagged, hist_flagged_tracked], [{}])

    _set_checked(tab, cur_plain, False)
    _set_checked(tab, hist_plain, True)
    _set_checked(tab, cur_flagged, False)
    _set_checked(tab, hist_flagged_tracked, True)
    expected = [
        (cur_plain, False),
        (hist_plain, True),
        (cur_flagged, False),
        (hist_flagged_tracked, True),
    ]
    assert [(it.lab_id, it.selected) for it, _want in expected] == [
        ("11111111", False),
        ("11111112", True),
        ("11111113", False),
        ("11111114", True),
    ]
    expected_map = {id(it): want for it, want in expected}

    expected_visible = {
        0: ["11111111", "11111112", "11111113", "11111114"],
        1: ["11111113", "11111114"],
        2: ["11111112", "11111114"],
        3: ["11111111", "11111112", "11111113"],
    }
    for mode in (1, 2, 3, 0, 2, 1, 3, 0, 1, 2, 3, 0):
        tab.filter.setCurrentIndex(mode)
        assert _visible_lab_ids(tab) == expected_visible[mode]
        for it, want in expected:
            assert it.selected is want
        for it in tab._row_items:
            cell = _checkbox(tab, it)
            assert (cell.checkState() == Qt.Checked) is expected_map[id(it)]
        for it, want in expected:
            if all(it is not visible for visible in tab._row_items):
                assert it.selected is want


# E. Bulk selection is scoped to shown rows
def test_bulk_selection_affects_only_shown_rows(tmp_path):
    shown_a = _item("11111111", sample_index=0, flags=["UNMAPPED_GLYPH"],
                    selected=True)
    shown_b = _item("11111112", sample_index=1, flags=["UNMAPPED_GLYPH"],
                    selected=True)
    hidden_hist = _item("11111113", sample_index=2, is_history=True,
                        selected=False)
    hidden_current = _item("11111114", sample_index=3, selected=True)
    tab = _tab(tmp_path, [shown_a, shown_b, hidden_hist, hidden_current], [{}])

    _set_checked(tab, shown_b, False)
    _set_checked(tab, hidden_hist, True)
    _set_checked(tab, hidden_current, False)
    tab.filter.setCurrentIndex(1)  # Only flagged
    assert _visible_lab_ids(tab) == ["11111111", "11111112"]

    tab.set_all_shown(False)
    assert shown_a.selected is False
    assert shown_b.selected is False
    assert hidden_hist.selected is True
    assert hidden_current.selected is False
    assert _visible_lab_ids(tab) == ["11111111", "11111112"]
    for row in range(tab.table.rowCount()):
        assert tab.table.item(row, 0).checkState() == Qt.Unchecked

    tab.set_all_shown(True)
    assert shown_a.selected is True
    assert shown_b.selected is True
    assert hidden_hist.selected is True
    assert hidden_current.selected is False
    for row in range(tab.table.rowCount()):
        assert tab.table.item(row, 0).checkState() == Qt.Checked

    # Deterministic repeated bulk actions, including an empty filter result.
    tab.set_all_shown(False)
    tab.set_all_shown(False)
    assert [it.selected for it in (shown_a, shown_b, hidden_hist, hidden_current)] == [
        False, False, True, False]
    tab.filter.setCurrentIndex(2)  # History only: hidden_hist is visible
    assert _visible_lab_ids(tab) == ["11111113"]
    tab.set_all_shown(False)
    assert hidden_hist.selected is False
    assert shown_a.selected is False and shown_b.selected is False
    assert hidden_current.selected is False


# F. Duplicate policy and checkbox eligibility
def test_duplicate_policy_toggle_preserves_unrelated_selection(tmp_path):
    duplicate = _item("11111114", case_index=1, is_duplicate=True,
                      selected=False)
    duplicate2 = _item("11111115", case_index=2, is_duplicate=True,
                       selected=False)
    current = _item("11111111", selected=True)
    history = _item("11111112", sample_index=1, is_history=True, selected=False)
    tab = _tab(tmp_path, [current, history, duplicate, duplicate2], [{}])

    assert tab.exclude_dups.isChecked()
    dup_cell = _checkbox(tab, duplicate)
    assert dup_cell.checkState() == Qt.Unchecked
    assert not (dup_cell.flags() & Qt.ItemIsUserCheckable)
    assert not (dup_cell.flags() & Qt.ItemIsEnabled)

    # Select all shown must not select excluded duplicates.
    tab.set_all_shown(True)
    assert current.selected is True
    assert history.selected is True
    assert duplicate.selected is False
    assert duplicate2.selected is False
    assert _checkbox(tab, duplicate).checkState() == Qt.Unchecked
    assert _checkbox(tab, history).checkState() == Qt.Checked

    # Disabling exclusion makes duplicate checkboxes interactive, but does
    # not automatically select previously unchecked duplicates.
    tab.exclude_dups.setChecked(False)
    assert duplicate.selected is False
    assert duplicate2.selected is False
    assert current.selected is True
    assert history.selected is True
    for dup in (duplicate, duplicate2):
        cell = _checkbox(tab, dup)
        assert cell.flags() & Qt.ItemIsUserCheckable
        assert cell.flags() & Qt.ItemIsEnabled
        assert cell.checkState() == Qt.Unchecked

    _set_checked(tab, duplicate, True)
    assert duplicate.selected is True
    assert duplicate2.selected is False
    assert current.selected is True
    assert history.selected is True

    # Re-enabling exclusion clears duplicate selections only.
    tab.exclude_dups.setChecked(True)
    assert duplicate.selected is False
    assert duplicate2.selected is False
    assert current.selected is True
    assert history.selected is True
    dup_cell = _checkbox(tab, duplicate)
    assert dup_cell.checkState() == Qt.Unchecked
    assert not (dup_cell.flags() & Qt.ItemIsUserCheckable)
    assert not (dup_cell.flags() & Qt.ItemIsEnabled)

    # Turning exclusion off then on again without touching unrelated rows
    # leaves their deliberate selection intact.
    _set_checked(tab, history, False)
    assert history.selected is False
    tab.exclude_dups.setChecked(False)
    assert current.selected is True
    assert history.selected is False
    assert duplicate.selected is False
    assert history.selected is False
    tab.exclude_dups.setChecked(True)
    assert current.selected is True
    assert history.selected is False
    assert duplicate.selected is False


# G. Redraw after field edit and text resolution keeps selections
def test_selection_survives_edit_and_text_resolution_refresh(tmp_path, monkeypatch):
    import oilapp.ui.main_window as mw

    current = _item("11111111", selected=True)
    history = _item("11111112", sample_index=1, is_history=True, selected=False)
    flagged = _item("11111113", case_index=1, sample_index=0,
                    flags=["UNMAPPED_GLYPH"], needs_text=True, selected=True)
    tab = _tab(tmp_path, [current, history, flagged],
               [{"device_name": "Old machine"}, {"device_name": "Old flagged"}])

    _set_checked(tab, current, False)
    _set_checked(tab, history, True)
    _set_checked(tab, flagged, False)
    assert current.selected is False
    assert history.selected is True
    assert flagged.selected is False

    monkeypatch.setattr(
        mw.QInputDialog, "getItem",
        staticmethod(lambda *a, **k: (mw.tr("device_name"), True)))
    monkeypatch.setattr(
        mw.QInputDialog, "getText",
        staticmethod(lambda *a, **k: ("Corrected machine", True)))

    tab.table.selectRow(_row(tab, current))
    tab.edit_field()
    assert current.overrides["device_name"] == "Corrected machine"
    assert current.selected is False
    assert history.selected is True
    assert flagged.selected is False
    assert _visible_lab_ids(tab) == ["11111111", "11111112", "11111113"]
    assert _checkbox(tab, current).checkState() == Qt.Unchecked
    assert _checkbox(tab, history).checkState() == Qt.Checked
    assert _checkbox(tab, flagged).checkState() == Qt.Unchecked

    tab.table.selectRow(_row(tab, flagged))
    tab.resolve_text()
    assert flagged.overrides["device_name"] == "Corrected machine"
    assert flagged.selected is False
    assert history.selected is True
    assert current.selected is False
    assert _checkbox(tab, current).checkState() == Qt.Unchecked
    assert _checkbox(tab, history).checkState() == Qt.Checked
    assert _checkbox(tab, flagged).checkState() == Qt.Unchecked


# H. Signal isolation and non-selection column edits
def test_refresh_and_non_selection_edits_do_not_change_model(tmp_path):
    current = _item("11111111", selected=True)
    history = _item("11111112", sample_index=1, is_history=True, selected=False)
    flagged = _item("11111113", case_index=1,
                    flags=["UNMAPPED_GLYPH"], selected=True)
    tab = _tab(tmp_path, [current, history, flagged], [{}])

    _set_checked(tab, current, False)
    _set_checked(tab, history, True)
    before = {id(it): it.selected for it in tab.items}
    assert before[id(current)] is False
    assert before[id(history)] is True

    tab.refresh_table()
    assert {id(it): it.selected for it in tab.items} == before
    assert _checkbox(tab, current).checkState() == Qt.Unchecked
    assert _checkbox(tab, history).checkState() == Qt.Checked
    assert _checkbox(tab, flagged).checkState() == Qt.Checked

    # Editing a non-selection cell emits itemChanged but must not touch selection.
    row = _row(tab, current)
    tab.table.item(row, 1).setText("edited display cell")
    assert current.selected is False
    assert history.selected is True
    assert _checkbox(tab, current).checkState() == Qt.Unchecked
    assert _checkbox(tab, history).checkState() == Qt.Checked

    # A stale widget from the previous table generation must not map onto
    # the replacement row mapping.
    old_checkbox = tab.table.takeItem(row, 0)
    tab.refresh_table()
    selected_before = {id(it): it.selected for it in tab.items}
    old_checkbox.setCheckState(Qt.Checked)
    assert {id(it): it.selected for it in tab.items} == selected_before


# I. Exact identity with repeated Lab IDs and distinct sample indexes
def test_repeated_lab_ids_keep_independent_selection(tmp_path):
    first = _item("12340001", case_index=0, sample_index=0, selected=True)
    second = _item("12340001", case_index=0, sample_index=1, is_history=True,
                   is_duplicate=True, selected=False)
    tab = _tab(tmp_path, [first, second], [{}])

    assert first.lab_id == second.lab_id
    assert first.sample_index != second.sample_index
    tab.exclude_dups.setChecked(False)

    _set_checked(tab, first, False)
    assert first.selected is False
    assert second.selected is False

    _set_checked(tab, second, True)
    assert second.selected is True
    assert first.selected is False

    _set_checked(tab, first, True)
    assert first.selected is True
    assert second.selected is True

    _set_checked(tab, second, False)
    assert second.selected is False
    assert first.selected is True

    # Filtering must preserve the independent states of both rows.
    tab.filter.setCurrentIndex(2)
    assert _visible_lab_ids(tab) == ["12340001"]
    assert tab._row_items == [second]
    assert _checkbox(tab, second).checkState() == Qt.Unchecked
    tab.filter.setCurrentIndex(0)
    assert tab._row_items == [first, second]
    assert _checkbox(tab, first).checkState() == Qt.Checked
    assert _checkbox(tab, second).checkState() == Qt.Unchecked


# J. Intentional resets discard old state; a genuinely new build gets defaults
def test_reset_and_tracker_change_discard_old_selection(tmp_path, monkeypatch):
    import oilapp.ui.main_window as mw

    old_current = _item("11111111", selected=True)
    old_history = _item("11111112", sample_index=1, is_history=True, selected=False)
    tab = _tab(tmp_path, [old_current, old_history], [{}])
    _set_checked(tab, old_current, False)
    _set_checked(tab, old_history, True)

    tab.reset_review()
    assert tab.items == []
    assert tab.cases == []
    assert tab.table.rowCount() == 0
    assert tab._row_items == []

    root = Path(tab.root_edit.text())
    out = derive_blank_template(TRACKER, tmp_path / "new-output.xlsx")
    case = _case()
    tab.tracker_edit.setText(str(out))
    tab._build_done([case], root, out)
    current = next(it for it in tab.items if not it.is_history)
    history = next(it for it in tab.items if it.is_history)
    assert current.selected is True
    assert history.selected is False
    assert _checkbox(tab, current).checkState() == Qt.Checked
    assert _checkbox(tab, history).checkState() == Qt.Unchecked

    # Explicitly change selection, then selecting another output invalidates it.
    _set_checked(tab, current, False)
    _set_checked(tab, history, True)
    other = derive_blank_template(TRACKER, tmp_path / "other-output.xlsx")
    monkeypatch.setattr(
        mw.QFileDialog, "getOpenFileName",
        staticmethod(lambda *a, **k: (str(other), "")))
    tab.pick_existing_output()
    assert tab.items == []
    assert tab.cases == []
    assert tab.table.rowCount() == 0
    assert tab._row_items == []
    assert tab.tracker_edit.text() == str(other)


# K. Empty and invalid states do not crash or leave stale mappings
def test_empty_filter_and_removed_rows_leave_no_stale_mapping(tmp_path):
    tab = _tab(tmp_path)
    assert tab.table.rowCount() == 0
    assert tab._row_items == []
    tab.refresh_table()
    assert tab.table.rowCount() == 0
    assert tab._row_items == []

    current = _item("11111111", selected=True)
    history = _item("11111112", sample_index=1, is_history=True, selected=False)
    tab.items = [current, history]
    tab.cases = [{}]
    tab.refresh_table()
    _set_checked(tab, current, False)
    _set_checked(tab, history, True)

    tab.filter.setCurrentIndex(1)  # Only flagged: no rows at all
    assert tab.table.rowCount() == 0
    assert tab._row_items == []
    assert current.selected is False
    assert history.selected is True

    tab.filter.setCurrentIndex(0)
    assert [it is current for it in tab._row_items] == [True, False]

    # Remove an item from the model and rebuild the view: no stale row maps
    # back to the removed item, and the surviving checkbox still works.
    tab.items = [history]
    tab.refresh_table()
    assert tab.table.rowCount() == 1
    assert tab._row_items == [history]
    _set_checked(tab, history, False)
    assert history.selected is False
    assert current.selected is False  # removed item is untouched

    # Emptying the model and refreshing leaves old widgets harmless.
    stale = tab.table.takeItem(0, 0)
    tab.items = []
    tab.refresh_table()
    assert tab.table.rowCount() == 0
    assert tab._row_items == []
    if stale is not None:
        stale.setCheckState(Qt.Checked)
    assert history.selected is False


# L. End-to-end merge uses model selection including hidden rows
def test_merge_uses_authoritative_selection_for_hidden_and_visible_rows(tmp_path):
    _app()
    root = tmp_path / "app-root"
    root.mkdir()
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    case1 = _case(("1234-0001", "1234-0002"), serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    case2 = _case(("5678-0001", "5678-0002"), serial="OA-000002",
                  archive="Archive/1405-08/OA-000002.pdf")
    cases = [case1, case2]
    items = build_items(cases, tracker_path=out)
    by_key = {(it.case_index, it.sample_index): it for it in items}
    case1_current = by_key[(0, 0)]
    case1_history = by_key[(0, 1)]
    case2_current = by_key[(1, 0)]
    case2_history = by_key[(1, 1)]
    assert case1_current.selected is True
    assert case1_history.selected is False
    assert case2_current.selected is True
    assert case2_history.selected is False

    tab = ReviewTab(QLineEdit(str(root)))
    tab.tracker_edit.setText(str(out))
    tab._build_done(cases, root, out)
    by_key = {(it.case_index, it.sample_index): it for it in tab.items}
    case1_current, case1_history = by_key[(0, 0)], by_key[(0, 1)]
    case2_current, case2_history = by_key[(1, 0)], by_key[(1, 1)]

    _set_checked(tab, case1_current, False)  # deliberate exclusion
    _set_checked(tab, case1_history, True)   # deliberate history approval
    # Leave case2_current checked and case2_history unchecked.

    tab.filter.setCurrentIndex(2)  # History only: both current rows are hidden
    assert _visible_lab_ids(tab) == ["12340002", "56780002"]
    assert case1_current.selected is False
    assert case2_current.selected is True
    assert case1_history.selected is True
    assert case2_history.selected is False

    timer = _auto_close_progress_dialogs()
    try:
        tab.merge()
    finally:
        timer.stop()
    assert "MERGE STOPPED" not in tab.result.toPlainText()

    _, oil = read_rows(out, "Oil samples", 3)
    _, log = read_rows(out, "PDF Import Log", 1)
    assert {row["Lab ID"] for row in oil} == {"12340002", "56780001"}
    assert {row["Lab ID"] for row in log} == {"12340002", "56780001"}
    assert "12340001" not in {row["Lab ID"] for row in oil}
    assert "56780002" not in {row["Lab ID"] for row in oil}


# P0 workflow invariants (drive actual widgets and production completion paths).
def _ready_tab(tmp_path, *, flags=None):
    tab = _tab(tmp_path)
    root = tab.root()
    out = derive_blank_template(TRACKER, tmp_path / "p0.xlsx")
    tab.tracker_edit.setText(str(out))
    tab._build_done([_case(flags=flags)], root, out)
    assert tab.merge_btn.isEnabled()
    return tab, out


def test_p0_workspace_switch_clears_review_preview_memory_and_output(tmp_path, monkeypatch):
    import oilapp.ui.main_window as mw

    tab, out = _ready_tab(tmp_path)
    old_root = tab.root()
    Memory(old_root).set_tracker_path(out)
    other_root = tmp_path / "other"
    other_root.mkdir()
    other_out = derive_blank_template(TRACKER, tmp_path / "other.xlsx")
    Memory(other_root).set_tracker_path(other_out)
    tab.result.append("old workspace log")
    monkeypatch.setattr(mw, "render_page", lambda *a: (ROOT / "assets/icon.png").read_bytes())
    tab.table.selectRow(0)
    tab.open_pdf()
    preview = tab.pdf_window
    assert preview is not None
    old_generation = tab._generation
    tab.root_edit.setText(str(other_root))
    assert tab.tracker_edit.text() == str(other_out)
    assert tab.items == tab.cases == tab._row_items == []
    assert tab.memory is None and tab.pdf_window is None
    assert not preview.isVisible() and preview.image._source is None
    assert not tab.merge_btn.isEnabled()
    assert "old workspace log" not in tab.result.toPlainText()
    tab._build_done([_case()], old_root, out, old_generation)
    assert not tab.items
    tab.root_edit.setText(str(tmp_path / "no-memory"))
    assert not tab.tracker_edit.text()
    assert not tab.build_btn.isEnabled()


@pytest.mark.parametrize("outcome", ["failure", "cancelled", "late_success"])
def test_p0_rebuild_invalidates_before_worker_and_never_restores_stale_rows(tmp_path, monkeypatch, outcome):
    from oilapp.ui.progress_dialog import ProgressDialog

    tab, out = _ready_tab(tmp_path)

    def run(dialog, fn, done, fail, **kwargs):
        assert kwargs["discard_cancelled_result"]
        assert not tab.items and tab.memory is None
        assert not tab.merge_btn.isEnabled() and not tab.build_btn.isEnabled()
        if outcome == "late_success":
            # Change output during a pending build; reject the old callback.
            tab.tracker_edit.clear()
            done([_case()])
        else:
            fail(outcome)

    monkeypatch.setattr(ProgressDialog, "run", run)
    tab.build()
    assert tab.items == tab.cases == tab._row_items == []
    assert tab.memory is None and not tab.merge_btn.isEnabled()
    before = out.read_bytes()
    tab.merge()
    assert out.read_bytes() == before


def test_p0_case_edit_propagates_to_hidden_sibling_and_preserves_selection(tmp_path, monkeypatch):
    import oilapp.ui.main_window as mw

    tab, out = _ready_tab(tmp_path, flags=["UNMAPPED_GLYPH"])
    current, history = tab.items
    tab.filter.setCurrentIndex(2)
    tab.table.selectRow(0)
    monkeypatch.setattr(mw.QInputDialog, "getItem", lambda *a, **k: (mw.tr("device_name"), True))
    monkeypatch.setattr(mw.QInputDialog, "getText", lambda *a, **k: ("Case correction", True))
    tab.resolve_text()
    assert current.overrides == history.overrides == {"device_name": "Case correction"}
    assert current.selected and not history.selected
    timer = _auto_close_progress_dialogs()
    try:
        tab.merge()
    finally:
        timer.stop()
    oil = read_rows(out, "Oil samples", 3)[1]
    assert [row["Lab ID"] for row in oil] == [current.lab_id]
    assert oil[0]["Equipment description"].startswith("Case correction")
    assert not tab.items and not tab.merge_btn.isEnabled()


def test_p0_conflict_confirmation_and_merge_gating(tmp_path, monkeypatch):
    import oilapp.ui.main_window as mw
    from oilapp.ui.progress_dialog import ProgressDialog

    tab, out = _ready_tab(tmp_path)
    current, history = tab.items
    current.overrides["device_name"] = "A"
    history.overrides["device_name"] = "B"
    before = out.read_bytes()
    monkeypatch.setattr(ProgressDialog, "run", lambda *a, **k: pytest.fail("Unexpected write"))
    tab.merge()
    assert "Conflicting corrections" in tab.result.toPlainText()
    assert out.read_bytes() == before
    tab.table.selectRow(0)
    monkeypatch.setattr(mw.QInputDialog, "getItem", lambda *a, **k: (mw.tr("device_name"), True))
    monkeypatch.setattr(mw.QInputDialog, "getText", lambda *a, **k: ("C", True))
    monkeypatch.setattr(mw.QMessageBox, "question", lambda *a, **k: mw.QMessageBox.No)
    tab.edit_field()
    assert current.overrides["device_name"] == "A" and history.overrides["device_name"] == "B"
    monkeypatch.setattr(mw.QMessageBox, "question", lambda *a, **k: mw.QMessageBox.Yes)
    tab.edit_field()
    assert current.overrides == history.overrides == {"device_name": "C"}
    tab.filter.setCurrentIndex(0)
    tab.set_all_shown(False)
    assert not tab.merge_btn.isEnabled()
    tab.merge()
    assert out.read_bytes() == before
    tab.filter.setCurrentIndex(2)
    _set_checked(tab, history, True)
    tab.filter.setCurrentIndex(1)  # empty visible table, history still selected
    assert tab.merge_btn.isEnabled()
    tab.tracker_edit.clear()
    assert not tab.merge_btn.isEnabled() and not tab.items


def test_p0_archive_mutation_invalidates_review_even_when_organize_fails(tmp_path, monkeypatch):
    from oilapp.ui.main_window import OrganizeTab
    from oilapp.ui.progress_dialog import ProgressDialog

    tab, _ = _ready_tab(tmp_path)
    organize = OrganizeTab(tab.root_edit)
    organize.archive_changing.connect(tab.reset_review)
    def run(dialog, fn, done, fail):
        assert not tab.items and not tab.merge_btn.isEnabled()
        fail("partial archive operation")
    monkeypatch.setattr(ProgressDialog, "run", run)
    organize.run_organize()
    assert tab.memory is None and not tab.cases
    assert "partial archive operation" in organize.log.toPlainText()


def test_p0_cancel_requested_before_success_delivery_discards_build_result(tmp_path):
    from types import SimpleNamespace
    from oilapp.ui.progress_dialog import ProgressDialog

    _app()
    dialog = ProgressDialog("Build review")
    dialog._discard_cancelled_result = True
    dialog._worker = SimpleNamespace(cancel_requested=True)
    results, failures = [], []
    dialog._on_done = results.append
    dialog._on_fail = failures.append
    dialog._ok([_case()])
    assert results == [] and len(failures) == 1


def test_p0_merge_failure_disables_retry_until_rebuilt(tmp_path, monkeypatch):
    from oilapp.ui.progress_dialog import ProgressDialog

    tab, out = _ready_tab(tmp_path)
    monkeypatch.setattr(tab, "_confirm_merge", lambda *args: True)
    def run(dialog, fn, done, fail):
        assert not tab.merge_btn.isEnabled() and not tab.build_btn.isEnabled()
        assert not tab.new_output_btn.isEnabled()
        fail("write stopped")
    monkeypatch.setattr(ProgressDialog, "run", run)
    before = out.read_bytes()
    tab.merge()
    assert not tab.items and not tab.merge_btn.isEnabled()
    assert tab.build_btn.isEnabled() and tab.new_output_btn.isEnabled()
    assert out.read_bytes() == before


def test_merge_confirmation_can_cancel_with_hidden_selection(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from oilapp.ui.progress_dialog import ProgressDialog

    tab, out = _ready_tab(tmp_path)
    tab.search.setText("no visible samples")
    before = out.read_bytes()

    def cancel(dialog):
        assert "1 hidden" in dialog.text()
        assert str(out) in dialog.informativeText()
        assert dialog.defaultButton() is dialog.button(QMessageBox.Cancel)
        return QMessageBox.Cancel

    monkeypatch.setattr(QMessageBox, "exec", cancel)
    monkeypatch.setattr(ProgressDialog, "run", lambda *args, **kwargs: pytest.fail("Unexpected write"))
    tab.merge()
    assert out.read_bytes() == before
    assert tab.merge_btn.isEnabled()

def test_progress_validation_failure_does_not_report_finished():
    from types import SimpleNamespace
    from oilapp.ui.progress_dialog import ProgressDialog
    _app()
    dialog = ProgressDialog("Build")
    dialog._worker = SimpleNamespace(cancel_requested=False)
    dialog._discard_cancelled_result = True
    dialog._running = True
    seen = []
    def validate(result):
        assert dialog._running
        assert dialog.status.text() == "Validating results..."
        return False
    dialog._on_done = validate
    dialog._on_fail = seen.append
    dialog._ok([])
    assert seen and dialog.status.text().startswith("Stopped:")


def test_intake_progress_does_not_report_no_files_processed():
    from oilapp.progress import Event
    from oilapp.ui.progress_dialog import ProgressDialog
    _app()
    dialog = ProgressDialog("Intake")
    dialog._discard_cancelled_result = False
    dialog._on_done = lambda result: None
    dialog.handle(Event("intake", "Copied", outcome="added"))
    dialog.handle(Event("intake", "Skipped", outcome="skipped"))
    dialog._ok(None)
    assert dialog._counts == {"total": 2, "completed": 2, "successful": 1, "skipped": 1, "failed": 0}
    assert "held or skipped" in dialog.status.text()


def test_inspection_comparison_and_case_correction_undo(tmp_path, monkeypatch):
    import oilapp.ui.main_window as mw
    tab, _ = _ready_tab(tmp_path)
    tab.table.selectRow(0)
    item = tab._selected_item()
    tab._refresh_comparison(item)
    assert tab.inspection.comparison.rowCount() > 0
    assert tab.table.columnCount() == 10
    for row in tab.items:
        row.overrides["device_name"] = "alternate"
    tab._refresh_comparison(item)
    assert any(tab.inspection.comparison.item(r, 3).text() for r in range(tab.inspection.comparison.rowCount()))
    monkeypatch.setattr(mw.QMessageBox, "question", lambda *a: mw.QMessageBox.Yes)
    tab._undo_case_corrections()
    assert not any(row.overrides for row in tab.items)
    tab.reset_review()
    assert tab.inspection.comparison.rowCount() == 0
