"""Duplicates are flagged, excluded, and never produce contradictions."""
import shutil
from pathlib import Path

from openpyxl import load_workbook

from oilapp.intake import intake_sources
from oilapp.organizer import organize
from oilapp.review import build_items, extract, merge_items
from oilapp.tracker import derive_blank_template

ROOT = Path(__file__).resolve().parent.parent
TRACKER = ROOT / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx"
SAMPLE = next((ROOT / "examples").glob("d19*.pdf"))


def _setup(tmp_path):
    """One sample report plus a byte-different copy of it, both organized."""
    twin = tmp_path / "resaved.pdf"
    twin.write_bytes(SAMPLE.read_bytes() + b"\n%x\n")
    root = tmp_path / "work"
    intake_sources(root, [SAMPLE, twin])
    organize(root)
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    cases = extract(root, tracker_path=out)
    return root, out, cases, build_items(cases, tracker_path=out)


def _lab_ids(out):
    ws = load_workbook(out)["Oil samples"]
    col = [c.value for c in ws[3]].index("Lab ID")
    return [r[col] for r in ws.iter_rows(min_row=4, values_only=True) if r[col]]


def _clean(reports):
    return not any(rep.contradictions for _, _, rep in reports)


def test_second_copy_is_flagged_from_index_and_ids(tmp_path):
    _, _, _, items = _setup(tmp_path)
    currents = [i for i in items if not i.is_history]
    selected = [i for i in currents if i.selected]
    assert len(selected) == len({i.lab_id for i in currents}) == 3
    copies = [i for i in currents if i.is_duplicate]
    assert len(copies) == 3
    for it in copies:
        assert {"DUPLICATE_FILE_IN_INDEX", "DUPLICATE_ID_IN_BATCH"} <= set(it.flags)


def test_merge_writes_each_lab_id_once_without_contradictions(tmp_path):
    root, out, cases, items = _setup(tmp_path)
    reports = merge_items(items, cases, out, root / "Backups")
    ids = _lab_ids(out)
    assert len(ids) == len(set(ids)) > 0
    assert _clean(reports)


def test_ticking_everything_with_exclusion_off_still_cannot_contradict(tmp_path):
    root, out, cases, items = _setup(tmp_path)
    for it in items:
        it.selected = True
    reports = merge_items(items, cases, out, root / "Backups", exclude_duplicates=False)
    ids = _lab_ids(out)
    assert len(ids) == len(set(ids))
    assert _clean(reports)
    assert sum(rep.import_log_rows for _, _, rep in reports) == len(ids)


def test_exclusion_blocks_rows_already_in_the_output(tmp_path):
    root, out, cases, items = _setup(tmp_path)
    merge_items(items, cases, out, root / "Backups")
    again = build_items(cases, tracker_path=out)
    assert all(i.is_duplicate and "ALREADY_IN_TRACKER" in i.flags for i in again)
    for it in again:
        it.selected = True
    assert merge_items(again, cases, out, root / "Backups") == []
