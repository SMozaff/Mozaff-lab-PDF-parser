import hashlib
import json
import pathlib
import shutil
import zipfile

import pytest

from oilapp.tracker import merge_selected, check_not_locked, TrackerLockedError, backup

TRACKER = pathlib.Path(__file__).parent.parent / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx"
GOLDEN_DIR = pathlib.Path(__file__).parent / "golden"

pytestmark = pytest.mark.skipif(not TRACKER.exists(), reason="real tracker not available")


def _copy_tracker(tmp_path):
    dest = tmp_path / "tracker.xlsx"
    shutil.copy2(TRACKER, dest)
    return dest


def _load_case(name):
    return json.loads((GOLDEN_DIR / name).read_text(encoding="utf-8"))["case"]


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_committed_real_file_never_modified(tmp_path):
    before = _sha256(TRACKER)
    tracker = _copy_tracker(tmp_path)
    case = _load_case("65040189.json")
    merge_selected(tracker, [case], tmp_path / "Backups", serial="OA-000099", archive_path="x")
    after = _sha256(TRACKER)
    assert before == after


def test_existing_lab_id_nonempty_cells_never_overwritten(tmp_path):
    """The single most safety-critical guarantee: an existing, already-filled
    tracker cell is NEVER changed, even when the parsed PDF value disagrees --
    it is flagged instead."""
    from openpyxl import load_workbook

    tracker = _copy_tracker(tmp_path)
    before_wb = load_workbook(tracker, data_only=True)
    before_row = [c.value for c in before_wb["Oil samples"][4]]  # row 4 = Lab ID 63610041, untouched by this case

    case = _load_case("65040189.json")  # Lab ID 65040189 is in the tracker, NOT row 4
    report = merge_selected(tracker, [case], tmp_path / "Backups", serial="OA-000099", archive_path="x")

    after_wb = load_workbook(tracker, data_only=True)
    after_row = [c.value for c in after_wb["Oil samples"][4]]
    assert before_row == after_row  # an unrelated row must be completely untouched

    # The row that WAS merged (65040189) must have its pre-existing, non-empty
    # cells unchanged even though the golden case's SMR at sample (h), PDF
    # Serial Number and PDF Archive Path all genuinely differ from what's
    # already stored -- that's the point of this golden case for this test.
    assert len(report.contradictions) > 0
    header = [c.value for c in after_wb["Oil samples"][3]]
    col = header.index("SMR at sample (h)") + 1
    lab_col = header.index("Lab ID") + 1
    for row in after_wb["Oil samples"].iter_rows(min_row=4):
        if row[lab_col - 1].value == "65040189":
            # must still be the ORIGINAL tracker value (24455), not the
            # golden case's parsed value (25455) -- see report.contradictions
            assert row[col - 1].value == "24455" or str(row[col - 1].value) == "24455"
            break
    else:
        pytest.fail("Lab ID 65040189 row not found after merge")


def test_new_lab_id_gets_new_row_with_record_id(tmp_path):
    from openpyxl import load_workbook

    tracker = _copy_tracker(tmp_path)
    before_wb = load_workbook(tracker, data_only=True)
    before_max = before_wb["Oil samples"].max_row

    case = _load_case("65040189.json")  # has 3 history Lab IDs not in the tracker
    report = merge_selected(tracker, [case], tmp_path / "Backups", serial="OA-000099", archive_path="x")
    assert report.new_rows == 3

    after_wb = load_workbook(tracker, data_only=True)
    ws = after_wb["Oil samples"]
    header = [c.value for c in ws[3]]
    lab_col = header.index("Lab ID") + 1
    rid_col = header.index("Record ID") + 1
    new_ids = {"64570080", "64290103", "64020083"}
    found = {}
    for row in ws.iter_rows(min_row=4):
        lid = row[lab_col - 1].value
        if lid in new_ids:
            found[lid] = row[rid_col - 1].value
    assert found == {lid: f"PDF-{lid}" for lid in new_ids}


def test_other_sheets_byte_identical_after_merge(tmp_path):
    tracker = _copy_tracker(tmp_path)
    before_bytes = {}
    with zipfile.ZipFile(tracker) as z:
        touched = {"xl/worksheets/sheet2.xml", "xl/tables/table1.xml",
                   "xl/worksheets/sheet9.xml", "xl/tables/table6.xml",
                   "xl/worksheets/sheet10.xml", "xl/tables/table7.xml"}
        for name in z.namelist():
            if name not in touched:
                before_bytes[name] = z.read(name)

    case = _load_case("65040189.json")
    merge_selected(tracker, [case], tmp_path / "Backups", serial="OA-000099", archive_path="x")

    with zipfile.ZipFile(tracker) as z:
        for name, data in before_bytes.items():
            assert z.read(name) == data, f"{name} changed but should be byte-identical"


def test_lock_file_blocks_merge(tmp_path):
    tracker = _copy_tracker(tmp_path)
    lockfile = tracker.with_name(f"~${tracker.name}")
    lockfile.write_text("lock")
    case = _load_case("65040189.json")
    with pytest.raises(TrackerLockedError):
        merge_selected(tracker, [case], tmp_path / "Backups", serial="OA-000099", archive_path="x")
    # and the file must be completely untouched by the refused attempt
    assert _sha256(tracker) == _sha256(TRACKER)


def test_lock_check_passes_without_lock_file(tmp_path):
    tracker = _copy_tracker(tmp_path)
    check_not_locked(tracker)  # must not raise


def test_backup_still_works(tmp_path):
    tracker = _copy_tracker(tmp_path)
    dest = backup(tracker, tmp_path / "Backups")
    assert dest.read_bytes() == tracker.read_bytes()


def test_merge_creates_backup_before_writing(tmp_path):
    tracker = _copy_tracker(tmp_path)
    backups_dir = tmp_path / "Backups"
    case = _load_case("65040189.json")
    merge_selected(tracker, [case], backups_dir, serial="OA-000099", archive_path="x")
    assert backups_dir.exists()
    assert len(list(backups_dir.glob("*.xlsx"))) == 1
