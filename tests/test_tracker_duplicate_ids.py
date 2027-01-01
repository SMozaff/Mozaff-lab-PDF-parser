"""A12: never select an arbitrary row of an ambiguous existing tracker."""
import json
import re
from pathlib import Path

import pytest
from openpyxl.utils import get_column_letter

from oilapp.mapping import OIL_SAMPLES_HEADERS
from oilapp.rawdata import _existing_tracker_lab_ids, write_rawdata
from oilapp.review import build_items, merge_items
from oilapp.tracker import derive_blank_template, merge_groups, merge_selected, read_rows
from oilapp.xlsxio import Book

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx"
LAB_COL = get_column_letter(OIL_SAMPLES_HEADERS.index("Lab ID") + 1)


def _case(name="65040189"):
    case = json.loads((ROOT / "tests/golden" / f"{name}.json").read_text(encoding="utf-8"))["case"]
    case.update(_serial=name, _archive_path="Archive/x.pdf", _flags=[])
    return case


@pytest.fixture
def tracker(tmp_path):
    path = derive_blank_template(SOURCE, tmp_path / "tracker.xlsx")
    merge_selected(path, [_case()], tmp_path / "setup-backups", serial="initial")
    return path


def _set_id(path, row, value, kind="str"):
    book = Book(path)
    part = book.sheet_part("Oil samples")
    xml = book.text(part)
    prefix = re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1)
    ref = f"{LAB_COL}{row}"
    pattern = rf'<{prefix}c\b[^>]*?\br="{ref}"[^>]*?(?:/>|>.*?</{prefix}c>)'
    cell = f'<{prefix}c r="{ref}" t="{kind}"><{prefix}v>{value}</{prefix}v></{prefix}c>'
    xml, count = re.subn(pattern, lambda _: cell, xml, count=1, flags=re.S)
    assert count == 1
    book.put(part, xml)
    book.save()


@pytest.mark.parametrize("kind,value", [("str", "65040189"), ("n", "65040189"),
                                        ("n", "65040189.0"), ("n", "6.5040189E7")])
def test_duplicate_id_refused_before_backup_or_progress(tracker, tmp_path, kind, value):
    _set_id(tracker, 6, value, kind)
    before = tracker.read_bytes()
    events = []
    with pytest.raises(ValueError, match="65040189") as err:
        merge_groups(tracker, [([_case("65040191")], "new", "x")],
                     tmp_path / "rejected-backups", progress=lambda *a: events.append(a))
    msg = str(err.value)
    assert "Oil samples" in msg and f"{LAB_COL}4" in msg and f"{LAB_COL}6" in msg
    assert tracker.read_bytes() == before
    assert not (tmp_path / "rejected-backups").exists()
    assert not events


def test_all_duplicate_groups_reported_with_physical_cells(tracker, tmp_path):
    _set_id(tracker, 6, "65040189")
    _set_id(tracker, 7, "64570080")
    with pytest.raises(ValueError) as err:
        merge_groups(tracker, [], tmp_path / "rejected-backups")
    message = str(err.value)
    assert all(token in message for token in ("65040189", "64570080", *(f"{LAB_COL}{n}" for n in range(4, 8))))


@pytest.mark.parametrize("op", ["review", "rawdata", "lookup"])
def test_duplicate_tracker_refuses_read_side_without_touching_files(tracker, tmp_path, op):
    _set_id(tracker, 6, "65040189")
    before = tracker.read_bytes()
    raw = tmp_path / "RawData.xlsx"
    raw.write_bytes(b"existing RawData")
    with pytest.raises(ValueError, match="65040189"):
        if op == "review":
            build_items([_case()], tracker_path=tracker)
        elif op == "rawdata":
            write_rawdata(raw, [_case()], tracker_path=tracker)
        else:
            _existing_tracker_lab_ids(tracker)
    assert raw.read_bytes() == b"existing RawData"
    assert tracker.read_bytes() == before


def test_merge_revalidates_after_review_even_if_duplicates_exclusion_off(tracker, tmp_path):
    case = _case()
    items = build_items([case], tracker_path=tracker)
    _set_id(tracker, 6, "65040189")
    before = tracker.read_bytes()
    with pytest.raises(ValueError, match="65040189"):
        merge_items(items, [case], tracker, tmp_path / "rejected-backups",
                    exclude_duplicates=False)
    assert tracker.read_bytes() == before
    assert not (tmp_path / "rejected-backups").exists()


def test_unique_numeric_identifier_matches_literal_incoming_id(tracker, tmp_path):
    _set_id(tracker, 4, "6.5040189E7", "n")
    case = _case()
    items = build_items([case], tracker_path=tracker)
    assert items[0].already_in_tracker
    report = merge_selected(tracker, [case], tmp_path / "retry", serial="again")
    assert report.new_rows == 0
    assert len(read_rows(tracker, "Oil samples", 3)[1]) == 4


def test_repeated_import_log_ids_remain_valid(tracker, tmp_path):
    for _ in range(2):
        merge_selected(tracker, [_case()], tmp_path / "retry", serial="again")
    oil = read_rows(tracker, "Oil samples", 3)[1]
    log = read_rows(tracker, "PDF Import Log", 1)[1]
    assert len(oil) == len({str(r["Lab ID"]) for r in oil}) == 4
    assert sum(r["Lab ID"] == "65040189" for r in log) == 3


def test_blank_ids_are_not_duplicates(tracker, tmp_path):
    _set_id(tracker, 6, "")
    _set_id(tracker, 7, "")
    assert _existing_tracker_lab_ids(tracker) == {"65040189", "64570080"}
    merge_groups(tracker, [], tmp_path / "retry")
    assert len(read_rows(tracker, "Oil samples", 3)[1]) == 4


def test_schema_only_new_file_can_clear_duplicate_source_without_editing_it(tracker, tmp_path):
    _set_id(tracker, 6, "65040189")
    before = tracker.read_bytes()
    target = derive_blank_template(tracker, tmp_path / "new.xlsx")
    assert tracker.read_bytes() == before
    assert read_rows(target, "Oil samples", 3)[1] == []


def test_three_duplicate_rows_listed_and_corrected_tracker_can_retry(tracker, tmp_path):
    _set_id(tracker, 6, "65040189")
    _set_id(tracker, 7, "65040189")
    with pytest.raises(ValueError) as err:
        merge_groups(tracker, [], tmp_path / "rejected-backups")
    assert all(f"{LAB_COL}{n}" in str(err.value) for n in (4, 6, 7))
    _set_id(tracker, 6, "64290103")
    _set_id(tracker, 7, "64020083")
    report = merge_selected(tracker, [_case("65040191")], tmp_path / "retry", serial="new")
    assert report.new_rows == 4
    assert len(read_rows(tracker, "Oil samples", 3)[1]) == 8


def test_textual_leading_zero_remains_distinct(tracker, tmp_path):
    _set_id(tracker, 6, "065040189")
    assert {"65040189", "065040189"} <= _existing_tracker_lab_ids(tracker)
    merge_groups(tracker, [], tmp_path / "retry")
    assert {"65040189", "065040189"} <= {r["Lab ID"] for r in read_rows(tracker, "Oil samples", 3)[1]}


def test_failed_review_rebuild_cannot_mix_old_items_with_new_cases(tracker, tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QLineEdit
    from oilapp.ui.main_window import ReviewTab

    app = QApplication.instance() or QApplication([])
    root = tmp_path / "app"
    root.mkdir()
    tab = ReviewTab(QLineEdit(str(root)))
    try:
        tab.tracker_edit.setText(str(tracker))
        tab._build_done([_case()], root, tracker)
        assert tab.items and tab.cases
        _set_id(tracker, 6, "65040189")
        tab._build_done([_case("65040191")], root, tracker)
        assert not tab.items and not tab.cases
        assert tab.table.rowCount() == 0
        assert "65040189" in tab.result.toPlainText()
    finally:
        tab.close()
        tab.deleteLater()
        app.processEvents()
