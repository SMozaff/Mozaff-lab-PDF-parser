"""C01: review checkbox selection is the write boundary for sample rows.

A case can fan out into current + historical samples.  Only the exact sample
positions ticked in review may reach the tracker, never an unchecked sibling
sample from the same case.
"""
import copy
import json
import re
import zipfile
from pathlib import Path

from oilapp.mapping import OIL_SAMPLES_HEADERS
from oilapp.review import build_items, merge_items
from oilapp.tracker import derive_blank_template, read_rows

ROOT = Path(__file__).resolve().parent.parent
TRACKER = ROOT / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx"
GOLDEN = ROOT / "tests" / "golden" / "65040189.json"


def _case(labs=("1234-0001", "1234-0002"), *, serial="OA-000001",
          archive="Archive/1405-08/OA-000001.pdf"):
    case = copy.deepcopy(json.loads(GOLDEN.read_text(encoding="utf-8"))["case"])
    case["samples"] = case["samples"][:len(labs)]
    for sample, lab in zip(case["samples"], labs):
        sample["lab_id_hyphenated"] = lab
    for m in case["meas"]:
        vals = list(m.get("vals") or [])
        m["vals"] = vals[:len(labs)] + [""] * max(0, len(labs) - len(vals))
    case["_serial"] = serial
    case["_archive_path"] = archive
    case["_source_file"] = Path(archive).name
    case["_flags"] = []
    case["_index_duplicate"] = False
    return case


def _blank_cell(tracker: Path, ref: str):
    """Empty one Oil-samples cell without rewriting the workbook via openpyxl."""
    part = "xl/worksheets/sheet2.xml"
    tmp = tracker.with_suffix(".tmp")
    with zipfile.ZipFile(tracker) as zi, zipfile.ZipFile(tmp, "w") as zo:
        for info in zi.infolist():
            data = zi.read(info.filename)
            if info.filename == part:
                data, n = re.subn(
                    rf'<x:c r="{ref}"[^>]*?(?<!/)>.*?</x:c>',
                    f'<x:c r="{ref}" />',
                    data.decode("utf-8"),
                    count=1,
                )
                assert n == 1
                data = data.encode("utf-8")
            zo.writestr(info, data)
    tmp.replace(tracker)


def _oil_and_log(tracker: Path):
    oil = read_rows(tracker, "Oil samples", 3)[1]
    log = read_rows(tracker, "PDF Import Log", 1)[1]
    return oil, log


def _merge(tracker: Path, items, cases, tmp_path, **kwargs):
    return merge_items(items, cases, tracker, tmp_path / "Backups", **kwargs)


def test_only_checked_current_sample_is_written(tmp_path):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    items = build_items([case], tracker_path=out)
    for it in items:
        it.selected = it.lab_id == "12340001"

    _merge(out, items, [case], tmp_path)

    oil, log = _oil_and_log(out)
    assert [r["Lab ID"] for r in oil] == ["12340001"]
    assert [r["Lab ID"] for r in log] == ["12340001"]


def test_only_checked_history_sample_is_written(tmp_path):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    items = build_items([case], tracker_path=out)
    for it in items:
        it.selected = it.lab_id == "12340002"

    reports = _merge(out, items, [case], tmp_path)

    oil, log = _oil_and_log(out)
    assert [r["Lab ID"] for r in oil] == ["12340002"]
    assert [r["Lab ID"] for r in log] == ["12340002"]
    assert [h for _, _, rep in reports for h in rep.history_new] == ["12340002"]


def test_both_samples_are_written_when_both_are_checked(tmp_path):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    items = build_items([case], tracker_path=out)
    for it in items:
        it.selected = True

    _merge(out, items, [case], tmp_path)

    oil, log = _oil_and_log(out)
    assert [r["Lab ID"] for r in oil] == ["12340001", "12340002"]
    assert [r["Lab ID"] for r in log] == ["12340001", "12340002"]


def test_same_case_duplicate_lab_id_only_writes_checked_position(tmp_path):
    """(case_index, Lab ID) is not unique: selection is by exact sample position."""
    case = _case(("1234-0001", "1234-0001"))
    iron = next(m for m in case["meas"] if m["label"] == "Iron")
    iron["vals"] = ["", "999"]  # unchecked second position must not fill this
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    items = build_items([case], tracker_path=out)
    assert len(items) == 2
    first, second = items
    assert first.lab_id == second.lab_id == "12340001"
    assert not first.is_history and second.is_history and second.is_duplicate
    for it in items:
        it.selected = it is first

    _merge(out, items, [case], tmp_path)

    oil, log = _oil_and_log(out)
    assert [r["Lab ID"] for r in oil] == ["12340001"]
    assert [r["Lab ID"] for r in log] == ["12340001"]
    assert oil[0]["Fe (ppm)"] in ("", None)


def test_unchecked_duplicate_copy_never_wins_or_writes(tmp_path):
    first = _case(serial="OA-000101", archive="Archive/1405-08/OA-000101.pdf")
    second = _case(serial="OA-000102", archive="Archive/1405-08/OA-000102.pdf")
    first["device_name"] = "Checked machine"
    second["device_name"] = "Unchecked duplicate machine"

    for exclude_duplicates in (True, False):
        out = derive_blank_template(TRACKER, tmp_path / f"out-{exclude_duplicates}.xlsx")
        items = build_items([first, second], tracker_path=out)
        unchecked_dup = next(it for it in items if it.case_index == 1)
        checked = next(it for it in items if it.case_index == 0 and it.lab_id == "12340001")
        assert unchecked_dup.is_duplicate
        for it in items:
            it.selected = it is checked

        _merge(out, items, [first, second], tmp_path,
               exclude_duplicates=exclude_duplicates)

        oil, log = _oil_and_log(out)
        assert [r["Lab ID"] for r in oil] == ["12340001"]
        assert [r["Lab ID"] for r in log] == ["12340001"]
        assert oil[0]["Equipment description"].startswith("Checked machine")
        assert "Unchecked" not in oil[0]["Equipment description"]
        assert log[0]["PDF Serial Number"] == "OA-000101"
        assert log[0]["PDF Archive Path"] == "Archive/1405-08/OA-000101.pdf"


def test_checked_duplicate_copy_is_excluded_only_by_the_option(tmp_path):
    first = _case(serial="OA-000101", archive="Archive/1405-08/OA-000101.pdf")
    second = _case(serial="OA-000102", archive="Archive/1405-08/OA-000102.pdf")
    first["device_name"] = "Unchecked original machine"
    second["device_name"] = "Checked duplicate machine"

    for exclude_duplicates in (True, False):
        out = derive_blank_template(TRACKER, tmp_path / f"dup-{exclude_duplicates}.xlsx")
        items = build_items([first, second], tracker_path=out)
        original = next(it for it in items if it.case_index == 0 and it.lab_id == "12340001")
        checked_dup = next(it for it in items if it.case_index == 1)
        assert checked_dup.is_duplicate
        for it in items:
            it.selected = it is checked_dup

        _merge(out, items, [first, second], tmp_path,
               exclude_duplicates=exclude_duplicates)

        oil, log = _oil_and_log(out)
        if exclude_duplicates:
            assert oil == [] and log == []
        else:
            assert [r["Lab ID"] for r in oil] == ["12340001"]
            assert [r["Lab ID"] for r in log] == ["12340001"]
            assert oil[0]["Equipment description"].startswith("Checked duplicate machine")
            assert "Unchecked" not in oil[0]["Equipment description"]
            assert log[0]["PDF Serial Number"] == "OA-000102"
            assert log[0]["PDF Archive Path"] == "Archive/1405-08/OA-000102.pdf"


def test_winning_checked_copy_supplies_its_override_and_provenance(tmp_path):
    first = _case(serial="OA-000101", archive="Archive/1405-08/OA-000101.pdf")
    second = _case(serial="OA-000102", archive="Archive/1405-08/OA-000102.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    items = build_items([first, second], tracker_path=out)
    winner = next(it for it in items if it.case_index == 0 and it.lab_id == "12340001")
    loser = next(it for it in items if it.case_index == 1 and it.lab_id == "12340001")
    for it in items:
        it.selected = it.lab_id == "12340001"
    winner.overrides["device_name"] = "Winner override"
    loser.overrides["device_name"] = "Loser override"

    _merge(out, items, [first, second], tmp_path, exclude_duplicates=False)

    oil, log = _oil_and_log(out)
    assert [r["Lab ID"] for r in oil] == ["12340001"]
    assert [r["Lab ID"] for r in log] == ["12340001"]
    assert oil[0]["Equipment description"].startswith("Winner override")
    assert log[0]["PDF Serial Number"] == "OA-000101"
    assert log[0]["PDF Archive Path"] == "Archive/1405-08/OA-000101.pdf"


def test_selected_existing_rows_keep_fill_and_history_policies(tmp_path):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    items = build_items([case], tracker_path=out)
    for it in items:
        it.selected = True
    _merge(out, items, [case], tmp_path)

    # Blank a populated cell on the current row, then reselect only that row.
    header = OIL_SAMPLES_HEADERS
    producer_col = header.index("Producer")
    producer_ref = f"{chr(ord('A') + producer_col)}4"
    expected_producer = read_rows(out, "Oil samples", 3)[1][0]["Producer"]
    assert expected_producer
    _blank_cell(out, producer_ref)
    assert read_rows(out, "Oil samples", 3)[1][0]["Producer"] == ""

    changed = copy.deepcopy(case)
    next(m for m in changed["meas"] if m["label"] == "Iron")["vals"][0] = "999"
    again = build_items([changed], tracker_path=out)
    assert all(it.already_in_tracker for it in again)
    for it in again:
        it.selected = it.lab_id == "12340001"
    before_log = read_rows(out, "PDF Import Log", 1)[1]
    reports = _merge(out, again, [changed], tmp_path)
    oil, log = _oil_and_log(out)
    assert len(oil) == 2 and len(log) == len(before_log) + 1
    assert oil[0]["Producer"] == expected_producer
    assert float(oil[0]["Fe (ppm)"]) == 19.52  # populated value kept, contradiction reported
    assert any(rep.contradictions for _, _, rep in reports)
    assert log[-1]["Lab ID"] == "12340001"
    assert log[-1]["Import result"] == "Existing"

    # Reselect only the already-present history row: merge_groups skips it,
    # and the unchecked current row in the same case must not be written.
    history_only = build_items([case], tracker_path=out)
    history = next(it for it in history_only if it.lab_id == "12340002")
    for it in history_only:
        it.selected = it is history
    before_oil, before_log = _oil_and_log(out)
    reports = _merge(out, history_only, [case], tmp_path)
    after_oil, after_log = _oil_and_log(out)
    assert after_oil == before_oil
    assert after_log == before_log
    assert [h for _, _, rep in reports for h in rep.history_skipped] == ["12340002"]
    assert sum(rep.import_log_rows for _, _, rep in reports) == 0


def test_case_correction_on_unchecked_sibling_applies_without_selecting_it(tmp_path):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "case-correction.xlsx")
    items = build_items([case], tracker_path=out)
    current, history = items
    history.overrides["device_name"] = "Sibling correction"
    _merge(out, items, [case], tmp_path)
    oil, log = _oil_and_log(out)
    assert [r["Lab ID"] for r in oil] == [current.lab_id]
    assert [r["Lab ID"] for r in log] == [current.lab_id]
    assert oil[0]["Equipment description"].startswith("Sibling correction")


def test_case_correction_conflict_refused_before_backup_or_write(tmp_path):
    import pytest

    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "conflict.xlsx")
    items = build_items([case], tracker_path=out)
    items[0].overrides["device_name"] = "First"
    items[1].overrides["device_name"] = "Second"
    before = out.read_bytes()
    for order in (items, list(reversed(items))):
        with pytest.raises(ValueError, match="Conflicting corrections"):
            _merge(out, order, [case], tmp_path)
        assert out.read_bytes() == before
        assert not (tmp_path / "Backups").exists()
