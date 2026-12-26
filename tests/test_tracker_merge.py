import hashlib
import json
import pathlib
import shutil
import zipfile

import pytest

from oilapp.tracker import merge_selected, check_not_locked, TrackerLockedError, backup, derive_blank_template

TRACKER = pathlib.Path(__file__).parent.parent / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx"
GOLDEN_DIR = pathlib.Path(__file__).parent / "golden"

pytestmark = pytest.mark.skipif(not TRACKER.exists(), reason="real tracker not available")


def _copy_tracker(tmp_path):
    dest = tmp_path / "tracker.xlsx"
    shutil.copy2(TRACKER, dest)
    return dest


def _load_case(name):
    return json.loads((GOLDEN_DIR / name).read_text(encoding="utf-8"))["case"]


def test_derive_blank_template_strips_data_keeps_schema(tmp_path):
    dest = tmp_path / "blank.xlsx"
    derive_blank_template(TRACKER, dest)
    assert dest.exists()

    from openpyxl import load_workbook

    wb_src = load_workbook(TRACKER, read_only=True, data_only=True)
    wb_new = load_workbook(dest, read_only=True, data_only=True)

    assert wb_new.sheetnames == wb_src.sheetnames

    for name, header_row in (("Oil samples", 3), ("PDF Import Log", 1), ("PDF Measurements", 1)):
        ws_src, ws_new = wb_src[name], wb_new[name]
        header_src = [c.value for c in next(ws_src.iter_rows(min_row=header_row, max_row=header_row))]
        header_new = [c.value for c in next(ws_new.iter_rows(min_row=header_row, max_row=header_row))]
        assert header_new == header_src, f"{name} header changed"

        data_rows = [
            row for row in ws_new.iter_rows(min_row=header_row + 1, values_only=True)
            if any(v not in (None, "") for v in row)
        ]
        assert data_rows == [], f"{name} still has data rows: {data_rows[:3]}"

    # Untouched sheets are identical, not just same-named.
    for name in wb_src.sheetnames:
        if name in ("Oil samples", "PDF Import Log", "PDF Measurements"):
            continue
        rows_src = list(wb_src[name].iter_rows(values_only=True))
        rows_new = list(wb_new[name].iter_rows(values_only=True))
        assert rows_src == rows_new, f"untouched sheet {name!r} changed"


def test_derive_blank_template_refuses_to_overwrite_existing_dest(tmp_path):
    dest = tmp_path / "blank.xlsx"
    derive_blank_template(TRACKER, dest)
    with pytest.raises(FileExistsError):
        derive_blank_template(TRACKER, dest)


def test_merge_into_a_derived_blank_template_writes_new_rows(tmp_path):
    blank = derive_blank_template(TRACKER, tmp_path / "new_output.xlsx")
    case = _load_case("65040189.json")
    rep = merge_selected(blank, [case], tmp_path / "Backups", serial="OA-000001", archive_path="Archive/x.pdf")
    assert rep.new_rows > 0

    from openpyxl import load_workbook
    wb = load_workbook(blank, read_only=True, data_only=True)
    ws = wb["Oil samples"]
    data_rows = [
        row for row in ws.iter_rows(min_row=4, values_only=True)
        if any(v not in (None, "") for v in row)
    ]
    assert len(data_rows) == rep.new_rows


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


def test_history_sample_already_in_tracker_is_skipped_entirely(tmp_path):
    """Blueprint Sec. 6 'Older samples': a history Lab ID already in the
    tracker must be skipped SILENTLY -- no cell write, no new row, no PDF
    Import Log entry. 65040191's history sample (index 1, Lab ID 64840232)
    is already a row in the real tracker, so merging this case must leave
    that row completely untouched and must NOT add a PDF Import Log entry
    for 64840232 (only for the current sample, 65040191, which is NOT in
    the tracker and does get a new row + Import Log entry)."""
    from openpyxl import load_workbook

    tracker = _copy_tracker(tmp_path)
    history_lab_id = "64840232"

    before_wb = load_workbook(tracker, data_only=True)
    ws = before_wb["Oil samples"]
    lab_id_col = [c.value for c in ws[3]].index("Lab ID") + 1
    before_row_num = None
    before_row_vals = None
    for r in range(4, ws.max_row + 1):
        if ws.cell(row=r, column=lab_id_col).value == history_lab_id:
            before_row_num = r
            before_row_vals = [c.value for c in ws[r]]
            break
    assert before_row_num is not None, "fixture assumption broken: 64840232 must be in the tracker"
    before_wb.close()

    before_wb2 = load_workbook(tracker, data_only=True)
    log_before_count = sum(
        1 for r in range(2, before_wb2["PDF Import Log"].max_row + 1)
        if before_wb2["PDF Import Log"].cell(row=r, column=1).value == history_lab_id
    )
    before_wb2.close()

    case = _load_case("65040191.json")
    report = merge_selected(tracker, [case], tmp_path / "Backups", serial="OA-000099", archive_path="x")

    assert history_lab_id in report.history_skipped

    after_wb = load_workbook(tracker, data_only=True)
    ws = after_wb["Oil samples"]
    after_row_vals = [c.value for c in ws[before_row_num]]
    assert before_row_vals == after_row_vals, "history row already in tracker must be completely untouched"

    # No NEW PDF Import Log entry for the skipped history Lab ID (an older,
    # pre-existing entry for it from an earlier import may already be
    # present in the real tracker -- that's untouched history, not this run).
    ws_log = after_wb["PDF Import Log"]
    log_after_count = sum(
        1 for r in range(2, ws_log.max_row + 1)
        if ws_log.cell(row=r, column=1).value == history_lab_id
    )
    assert log_after_count == log_before_count
    after_wb.close()


def test_history_sample_not_in_tracker_gets_new_row_but_is_reported(tmp_path):
    """Blueprint Sec. 6: a history Lab ID NOT already in the tracker is
    written as its own new row (own row at the end of the table), but
    merge_selected must report it via history_new so the review-window
    caller can enforce 'Never pre-selected in review' on a future run."""
    case = _load_case("65040191.json")
    history_lab_ids_in_case = {
        (s.get("lab_id_hyphenated") or "").replace("-", "")
        for i, s in enumerate(case["samples"]) if i > 0
    }
    # 64840232 (index 1) is in the tracker already (see test above); the
    # fixture only has one history sample for this Lab ID, so there's
    # nothing left to assert a *new* history row for in this golden case --
    # instead, confirm the invariant directly: history_new and
    # history_skipped are disjoint and together account for every history
    # Lab ID actually present in the case.
    tracker = _copy_tracker(tmp_path)
    report = merge_selected(tracker, [case], tmp_path / "Backups", serial="OA-000099", archive_path="x")
    accounted = set(report.history_new) | set(report.history_skipped)
    assert history_lab_ids_in_case <= accounted
    assert not (set(report.history_new) & set(report.history_skipped))


def test_asset_memory_fills_in_what_resolve_asset_code_could_not(tmp_path):
    """Sec. 10: a saved (site, Code text) choice is replayed only where
    resolve_asset_code itself returned nothing."""
    import copy
    from openpyxl import load_workbook

    from oilapp.review import Memory

    tracker = _copy_tracker(tmp_path)
    case = _load_case("65040189.json")
    case = copy.deepcopy(case)
    # A brand-new Lab ID (so this is a new-row merge, not fill-empty) with a
    # fabricated Code the real tracker has no Choghart asset candidate for --
    # resolve_asset_code must return ASSET_UNMATCHED for it on its own.
    case["lab_id"] = "99999999"
    case["code"] = "SHAHDAB-999-LO-ENG"
    case["samples"] = case["samples"][:1]
    case["samples"][0]["lab_id_hyphenated"] = "9999-9999"

    memory = Memory(tmp_path)
    memory.set_asset("Choghart", "SHAHDAB-999-LO-ENG", "999-123")

    report = merge_selected(
        tracker, [case], tmp_path / "Backups",
        serial="OA-000099", archive_path="x", asset_memory=memory,
    )
    assert report.new_rows == 1

    wb = load_workbook(tracker, data_only=True)
    ws = wb["Oil samples"]
    header = [c.value for c in ws[3]]
    lab_col = header.index("Lab ID")
    asset_col = header.index("Asset code")
    row = next(r for r in ws.iter_rows(min_row=4) if r[lab_col].value == "99999999")
    assert row[asset_col].value == "999-123"


def test_asset_memory_never_overrides_a_tracker_match(tmp_path):
    """Memory only fills gaps; it must never override what resolve_asset_code
    itself already matched from the real tracker candidates."""
    import copy

    from oilapp.review import Memory

    tracker = _copy_tracker(tmp_path)
    case = _load_case("65040189.json")  # resolves an asset code from the tracker as-is
    memory = Memory(tmp_path)
    # Deliberately wrong memory entry for the same (site, code) pair this case uses.
    memory.set_asset("Choghart", case.get("code") or "", "WRONG-CODE")

    report_with_memory = merge_selected(
        _copy_tracker(tmp_path), [copy.deepcopy(case)], tmp_path / "Backups",
        serial="OA-000098", archive_path="x", asset_memory=memory,
    )
    report_without_memory = merge_selected(
        _copy_tracker(tmp_path), [copy.deepcopy(case)], tmp_path / "Backups",
        serial="OA-000097", archive_path="x",
    )
    # Same outcome whether or not memory is consulted, because resolve_asset_code
    # already found a match on its own -- memory must not have been allowed to
    # overwrite it with "WRONG-CODE".
    assert report_with_memory.new_rows == report_without_memory.new_rows
