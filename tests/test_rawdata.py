import json
import pathlib

import pytest

from oilapp.rawdata import write_rawdata

GOLDEN_DIR = pathlib.Path(__file__).parent / "golden"
TRACKER = pathlib.Path(__file__).parent.parent / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx"


def _load_case(name):
    return json.loads((GOLDEN_DIR / name).read_text(encoding="utf-8"))["case"]


def test_write_rawdata_creates_three_sheets(tmp_path):
    case = _load_case("65040189.json")
    out = tmp_path / "RawData.xlsx"
    write_rawdata(out, [case], serial="OA-000099", archive_path="1405-01/OA-000099.pdf",
                  source_file="test.pdf")
    from openpyxl import load_workbook
    wb = load_workbook(out)
    assert wb.sheetnames == ["Cases", "Measurements", "Flags"]


def test_cases_one_row_per_sample_record(tmp_path):
    case = _load_case("65040189.json")
    out = tmp_path / "RawData.xlsx"
    write_rawdata(out, [case], serial="OA-000099", archive_path="x", source_file="x")
    from openpyxl import load_workbook
    ws = load_workbook(out)["Cases"]
    # golden case has 4 samples (current + 3 history) -> 4 data rows + 1 header
    assert ws.max_row == 1 + len(case["samples"])


def test_measurements_one_row_per_lab_id_and_label(tmp_path):
    case = _load_case("65040189.json")
    out = tmp_path / "RawData.xlsx"
    write_rawdata(out, [case], serial="OA-000099", archive_path="x", source_file="x")
    from openpyxl import load_workbook
    ws = load_workbook(out)["Measurements"]
    expected = 1 + sum(1 for m in case["meas"] for v in m["vals"] if v)
    assert ws.max_row == expected


def test_sample_status_and_highlight_always_blank(tmp_path):
    """Documented gap: neither field has a derivation rule in the manifest."""
    case = _load_case("65040189.json")
    out = tmp_path / "RawData.xlsx"
    write_rawdata(out, [case], serial="OA-000099", archive_path="x", source_file="x")
    from openpyxl import load_workbook
    wb = load_workbook(out)
    cases_header = [c.value for c in wb["Cases"][1]]
    status_col = cases_header.index("Sample status") + 1
    for row in wb["Cases"].iter_rows(min_row=2, min_col=status_col, max_col=status_col):
        assert row[0].value in (None, "")
    meas_header = [c.value for c in wb["Measurements"][1]]
    hl_col = meas_header.index("Highlight") + 1
    for row in wb["Measurements"].iter_rows(min_row=2, min_col=hl_col, max_col=hl_col):
        assert row[0].value in (None, "")


@pytest.mark.skipif(not TRACKER.exists(), reason="real tracker not available")
def test_already_in_tracker_computed_from_real_file(tmp_path):
    case = _load_case("65040189.json")  # Lab ID 65040189 is in the real tracker
    out = tmp_path / "RawData.xlsx"
    write_rawdata(out, [case], serial="OA-000099", archive_path="x", source_file="x",
                  tracker_path=TRACKER)
    from openpyxl import load_workbook
    ws = load_workbook(out)["Cases"]
    header = [c.value for c in ws[1]]
    col = header.index("Already in tracker") + 1
    assert ws.cell(2, col).value is True
