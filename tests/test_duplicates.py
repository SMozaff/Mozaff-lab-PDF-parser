"""Duplicates are flagged, excluded, and never produce contradictions."""
import re
import zipfile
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


def _blank_cell(out, ref):
    """Empty one cell in the raw XML (openpyxl would rewrite the whole workbook)."""
    part = "xl/worksheets/sheet2.xml"
    tmp = out.with_suffix(".tmp")
    with zipfile.ZipFile(out) as zi, zipfile.ZipFile(tmp, "w") as zo:
        for info in zi.infolist():
            data = zi.read(info.filename)
            if info.filename == part:
                data, n = re.subn(rf'<x:c r="{ref}"[^>]*?(?<!/)>.*?</x:c>', f'<x:c r="{ref}" />',
                                  data.decode("utf-8"), count=1)
                assert n == 1
                data = data.encode("utf-8")
            zo.writestr(info, data)
    tmp.replace(out)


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
        # A new output file has no history, so only the batch itself counts.
        assert "DUPLICATE_ID_IN_BATCH" in it.flags
        assert "DUPLICATE_FILE_IN_INDEX" not in it.flags


def test_file_index_is_also_checked_for_an_output_that_holds_samples(tmp_path):
    root, out, cases, items = _setup(tmp_path)
    merge_items(items, cases, out, root / "Backups")
    copies = [i for i in build_items(cases, tracker_path=out) if i.is_duplicate and not i.is_history]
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


def test_rows_already_in_the_output_are_ticked_and_get_blanks_filled(tmp_path):
    root, out, cases, items = _setup(tmp_path)
    merge_items(items, cases, out, root / "Backups")
    before = _lab_ids(out)
    wb = load_workbook(out)  # test fixture only: blank one cell
    ws = wb["Oil samples"]
    col = [c.value for c in ws[3]].index("Producer") + 1
    wanted = ws.cell(row=4, column=col).value
    assert wanted
    assert ws.title == "Oil samples"
    _blank_cell(out, "F4")
    assert load_workbook(out)["Oil samples"].cell(row=4, column=col).value is None
    again = build_items(cases, tracker_path=out)
    ticked = [i for i in again if i.selected]
    assert len(ticked) == 3 and all("ALREADY_IN_TRACKER" in i.flags and not i.is_duplicate for i in ticked)
    reports = merge_items(again, cases, out, root / "Backups")
    assert _lab_ids(out) == before and _clean(reports)
    assert load_workbook(out)["Oil samples"].cell(row=4, column=col).value == wanted
    assert sum(rep.new_rows for _, _, rep in reports) == 0


def test_every_flag_name_is_explained():
    from oilapp import flag_guide
    from oilapp.flags import FLAGS

    for flag in set(FLAGS) - {"UNKNOWN_PAGE", "CHART_TITLES_NOT_FOUND", "RATING_SHAPE_MISMATCH"}:
        assert not flag_guide.describe(flag).endswith("No explanation available."), flag
    guide = (ROOT / "docs" / "FLAGS.md").read_text(encoding="utf-8").strip()
    assert guide == flag_guide.as_markdown().strip()
