import copy
import hashlib
import json
import pathlib
import shutil
import zipfile

import pytest
from openpyxl import load_workbook

from oilapp.mapping import OIL_SAMPLES_HEADERS
from oilapp.tracker import (TrackerLockedError, derive_blank_template, merge_groups,
                            merge_selected, read_rows)
from oilapp.views import HISTORY_HEADERS
from oilapp.xlsxio import Book

TRACKER = pathlib.Path(__file__).parent.parent / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx"
OLD_LAYOUT = pathlib.Path(__file__).parent / "fixtures" / "tracker_1405_old_layout.xlsx"
GOLDEN_DIR = pathlib.Path(__file__).parent / "golden"


def _case(name="65040189.json"):
    return json.loads((GOLDEN_DIR / name).read_text(encoding="utf-8"))["case"]


def _new(tmp_path, name="tracker.xlsx"):
    return derive_blank_template(TRACKER, tmp_path / name)


def _merge(tracker, tmp_path, *cases):
    return merge_selected(tracker, list(cases) or [_case()], tmp_path / "Backups",
                          serial="OA-000001", archive_path="x")


def _oil(tracker):
    return read_rows(tracker, "Oil samples", 3)[1]


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_committed_tracker_is_empty_and_has_only_the_wanted_sheets():
    wb = load_workbook(TRACKER, read_only=True)
    assert wb.sheetnames == ["Overview", "Oil samples", "Sample report", "Site dashboard",
                             "Machine index", "Machine history", "PDF Import Log"]
    header = [c.value for c in next(wb["Oil samples"].iter_rows(min_row=3, max_row=3))]
    assert header == OIL_SAMPLES_HEADERS
    assert header[header.index("Asset code") + 1] == "Equipment description"
    assert not any("Archive" in h or "Report Date" in h for h in header)
    wb.close()
    assert _oil(TRACKER) == []


def test_no_formula_points_at_a_removed_sheet():
    with zipfile.ZipFile(TRACKER) as z:
        for name in z.namelist():
            if name.startswith(("xl/worksheets/", "xl/drawings/")):
                data = z.read(name).decode("utf-8-sig")
                for gone in ("Projects!", "System dashboard", "PDF Measurements"):
                    assert gone not in data, f"{name}: {gone}"


def test_merge_writes_one_row_per_lab_id_with_elements_across(tmp_path):
    case = _case()
    tracker = _new(tmp_path)
    report = _merge(tracker, tmp_path, case)
    rows = _oil(tracker)
    assert report.new_rows == len(rows) == len(case["samples"])
    assert len({r["Lab ID"] for r in rows}) == len(rows)
    iron = next(m for m in case["meas"] if m["label"] == "Iron")["vals"]
    assert [float(r["Fe (ppm)"]) for r in rows] == [float(v) for v in iron]
    assert isinstance(rows[0]["Fe (ppm)"], (int, float))
    assert {r["Asset code"] for r in rows} == {case["code"]}


def test_machine_history_and_index_follow_oil_samples(tmp_path):
    case = _case()
    tracker = _new(tmp_path)
    _merge(tracker, tmp_path, case)
    headers, history = read_rows(tracker, "Machine history", 7)
    history = [{h: r for h, r in row.items()} for row in history]
    assert headers == HISTORY_HEADERS
    assert len(history) == len(case["samples"])
    dates = [r["Sample date (Jalali)"] for r in history]
    assert dates == sorted(dates)
    _, index = read_rows(tracker, "Machine index", 7)
    assert [(r["Asset code"], r["Samples"]) for r in index] == [(case["code"], len(history))]


def test_filled_cells_are_never_overwritten(tmp_path):
    tracker = _new(tmp_path)
    _merge(tracker, tmp_path)
    before = _oil(tracker)
    changed = _case()
    next(m for m in changed["meas"] if m["label"] == "Iron")["vals"][0] = "999"
    report = _merge(tracker, tmp_path, changed)
    assert _oil(tracker) == before
    assert [(c[0], c[1]) for c in report.contradictions] == [(before[0]["Lab ID"], "Fe (ppm)")]


def test_history_sample_already_in_tracker_is_skipped(tmp_path):
    case = _case()
    tracker = _new(tmp_path)
    _merge(tracker, tmp_path, case)
    report = _merge(tracker, tmp_path, copy.deepcopy(case))
    assert report.new_rows == 0
    assert len(report.history_skipped) == len(case["samples"]) - 1


def test_merge_still_works_after_excel_style_resave(tmp_path):
    """Excel and LibreOffice move text into shared strings and may rename the
    XML prefix; rows must still be found, not duplicated."""
    tracker = _new(tmp_path)
    _merge(tracker, tmp_path)
    count = len(_oil(tracker))
    book = Book(tracker)
    for part in [p for p in book.parts if p.startswith(("xl/worksheets/s", "xl/tables/"))]:
        text = book.text(part).replace("<x:", "<").replace("</x:", "</").replace("xmlns:x=", "xmlns=")
        book.put(part, text)
    book.save()
    report = _merge(tracker, tmp_path)
    assert report.new_rows == 0
    assert len(_oil(tracker)) == count


def test_file_is_written_only_after_every_group(tmp_path):
    tracker = _new(tmp_path)
    before = _sha(tracker)
    seen = []
    merge_groups(tracker, [([_case()], "A", "a"), ([_case("65040191.json")], "B", "b")],
                 tmp_path / "Backups", progress=lambda *a: seen.append(_sha(tracker)))
    assert seen == [before, before] and _sha(tracker) != before
    assert len(list((tmp_path / "Backups").glob("*.xlsx"))) == 1


def test_a_failing_group_leaves_the_file_untouched(tmp_path):
    tracker = _new(tmp_path)
    before = _sha(tracker)
    with pytest.raises(Exception):
        merge_groups(tracker, [([_case()], "A", "a"), ([None], "B", "b")], tmp_path / "Backups")
    assert _sha(tracker) == before


def test_older_layout_is_refused(tmp_path):
    tracker = tmp_path / "old.xlsx"
    shutil.copy2(OLD_LAYOUT, tracker)
    with pytest.raises(ValueError, match="older or unknown"):
        _merge(tracker, tmp_path)


def test_blank_copy_of_a_filled_file_has_no_samples(tmp_path):
    tracker = _new(tmp_path)
    _merge(tracker, tmp_path)
    blank = derive_blank_template(tracker, tmp_path / "blank.xlsx")
    assert _oil(blank) == [] and read_rows(blank, "Machine index", 7)[1] == []
    with pytest.raises(FileExistsError):
        derive_blank_template(tracker, blank)


def test_committed_file_is_never_modified(tmp_path):
    before = _sha(TRACKER)
    _merge(_new(tmp_path), tmp_path)
    assert _sha(TRACKER) == before


def test_lock_file_blocks_merge(tmp_path):
    tracker = _new(tmp_path)
    before = _sha(tracker)
    tracker.with_name(f"~${tracker.name}").write_text("lock")
    with pytest.raises(TrackerLockedError):
        _merge(tracker, tmp_path)
    assert _sha(tracker) == before
