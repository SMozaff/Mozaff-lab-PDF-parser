import json
import pathlib

from oilapp.rawdata import write_rawdata
from oilapp.tracker import derive_blank_template, merge_selected

GOLDEN_DIR = pathlib.Path(__file__).parent / "golden"
TRACKER = pathlib.Path(__file__).parent.parent / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx"


def _load_case(name):
    return json.loads((GOLDEN_DIR / name).read_text(encoding="utf-8"))["case"]


def test_write_rawdata_creates_two_sheets(tmp_path):
    case = _load_case("65040189.json")
    out = tmp_path / "RawData.xlsx"
    write_rawdata(out, [case], serial="OA-000099", archive_path="1405-01/OA-000099.pdf",
                  source_file="test.pdf")
    from openpyxl import load_workbook
    wb = load_workbook(out)
    assert wb.sheetnames == ["Cases", "Flags"]


def test_cases_one_row_per_lab_id(tmp_path):
    case = _load_case("65040189.json")
    out = tmp_path / "RawData.xlsx"
    write_rawdata(out, [case], serial="OA-000099", archive_path="x", source_file="x")
    from openpyxl import load_workbook
    ws = load_workbook(out)["Cases"]
    # golden case has 4 samples (current + 3 history) -> 4 data rows + 1 header
    assert ws.max_row == 1 + len(case["samples"])


def test_repeated_lab_ids_become_one_row_and_differences_are_flagged(tmp_path):
    case = _load_case("65040189.json")
    other = json.loads(json.dumps(case))
    iron = next(m for m in other["meas"] if m["label"] == "Iron")
    iron["vals"][0] = "999"
    out = tmp_path / "RawData.xlsx"
    write_rawdata(out, [case, other], serial="S", archive_path="x", source_file="x")
    from openpyxl import load_workbook
    wb = load_workbook(out)
    assert wb["Cases"].max_row == 1 + len(case["samples"])
    flagged = [r for r in wb["Flags"].iter_rows(values_only=True) if r[1] == "MEASUREMENT_CONTRADICTION"]
    assert [r[2] for r in flagged] == ["Fe (ppm)"]


def test_sample_status_always_blank(tmp_path):
    """Documented gap: it has no derivation rule in the manifest."""
    case = _load_case("65040189.json")
    out = tmp_path / "RawData.xlsx"
    write_rawdata(out, [case], serial="OA-000099", archive_path="x", source_file="x")
    from openpyxl import load_workbook
    wb = load_workbook(out)
    cases_header = [c.value for c in wb["Cases"][1]]
    status_col = cases_header.index("Sample status") + 1
    for row in wb["Cases"].iter_rows(min_row=2, min_col=status_col, max_col=status_col):
        assert row[0].value in (None, "")


def test_already_in_tracker_computed_from_the_output_file(tmp_path):
    case = _load_case("65040189.json")
    tracker = derive_blank_template(TRACKER, tmp_path / "t.xlsx")
    merge_selected(tracker, [case], tmp_path / "Backups", serial="S", archive_path="x")
    out = tmp_path / "RawData.xlsx"
    write_rawdata(out, [case], serial="S", archive_path="x", source_file="x", tracker_path=tracker)
    from openpyxl import load_workbook
    ws = load_workbook(out)["Cases"]
    col = [c.value for c in ws[1]].index("Already in tracker") + 1
    assert ws.cell(2, col).value is True
