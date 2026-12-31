"""A01: reject unsafe tracker writes rather than corrupt/truncate the workbook."""
import json
import re
import shutil
from pathlib import Path

import pytest
from openpyxl import load_workbook

from oilapp.mapping import OIL_SAMPLES_HEADERS
from oilapp.tracker import merge_selected, read_rows
from oilapp.xlsxio import Book, Formula

ROOT = Path(__file__).resolve().parents[1]
TRACKER = ROOT / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx"


@pytest.fixture
def tracker(tmp_path):
    path = tmp_path / "tracker.xlsx"
    shutil.copy2(TRACKER, path)
    return path


def set_value(book, value, column="Lab recommendation"):
    row = [""] * len(OIL_SAMPLES_HEADERS)
    row[OIL_SAMPLES_HEADERS.index(column)] = value
    book.set_table("Oil samples", 3, OIL_SAMPLES_HEADERS, [row])


@pytest.mark.parametrize("value,reason", [
    ("bad\x00text", "U+0000"),
    ("bad\x0btext", "U+000B"),
    ("bad\ufffetext", "U+FFFE"),
    ("bad\ufffftext", "U+FFFF"),
    ("bad\ud800text", "U+D800"),
    (Formula("1+\x00"), "U+0000"),
    ("ا" * 32768, "32767"),
    ("😀" * 16384, "32767"),
    (float("nan"), "finite"),
    (float("inf"), "finite"),
    (-float("inf"), "finite"),
    (10 ** 400, "range"),
    (1e308, "range"),
    (-1e308, "range"),
])
def test_invalid_new_cells_refused_before_replacement(tracker, value, reason):
    before = tracker.read_bytes()
    book = Book(tracker)
    with pytest.raises(ValueError) as exc:
        set_value(book, value)
        book.save()
    assert "Oil samples" in str(exc.value)
    assert "AV4" in str(exc.value)
    assert reason in str(exc.value)
    assert tracker.read_bytes() == before
    assert list(tracker.parent.glob("*.xlsx")) == [tracker]


@pytest.mark.parametrize("value", [
    "ا" * 32767,
    "😀" * 16383 + "ا",
    "=SUM(A1:A2)",
    "آزمایش & <نمونه>\tخط\nبعد\rبازگشت",
    "<1",
    "NaN",
])
def test_valid_text_round_trips_as_literal(tracker, value):
    book = Book(tracker)
    set_value(book, value)
    book.save()
    wb = load_workbook(tracker, read_only=True)
    try:
        cell = wb["Oil samples"]["AV4"]
        assert cell.value == value
        assert cell.data_type == "s"
    finally:
        wb.close()


def test_finite_numeric_round_trip(tracker):
    book = Book(tracker)
    set_value(book, -42.125, "Fe (ppm)")
    book.save()
    wb = load_workbook(tracker, read_only=True)
    try:
        assert wb["Oil samples"]["O4"].value == -42.125
    finally:
        wb.close()


@pytest.mark.parametrize("bad_xml", [True, False], ids=["malformed_xml", "invalid_numeric"])
def test_save_reads_late_worksheet_rows_before_replacing(tracker, bad_xml):
    before = tracker.read_bytes()
    book = Book(tracker)
    name = "PDF Import Log"
    part = book.sheet_part(name)
    xml = book.text(part)
    prefix = re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1)
    # Force a stale dimension that excludes the injected row.
    dimension = f'<{prefix}dimension ref="A1:I2" />'
    existing = re.search(rf'<{prefix}dimension\b[^>]*/>', xml)
    if existing:
        xml = xml[:existing.start()] + dimension + xml[existing.end():]
    else:
        root = re.search(rf'<{prefix}worksheet\b[^>]*>', xml)
        xml = xml[:root.end()] + dimension + xml[root.end():]
    # Outside the declared dimension; merely opening a read-only workbook can
    # succeed without parsing this late row.
    value = "&invalid;" if bad_xml else "not-a-number"
    close = f"</{prefix}sheetData>"
    row = (f'<{prefix}row r="9"><{prefix}c r="A9" t="n">'
           f'<{prefix}v>{value}</{prefix}v></{prefix}c></{prefix}row>')
    assert close in xml
    book.put(part, xml.replace(close, row + close, 1))
    with pytest.raises(ValueError, match="PDF Import Log"):
        book.save()
    assert tracker.read_bytes() == before
    assert list(tracker.parent.glob("*.xlsx")) == [tracker]


@pytest.mark.parametrize("field,value", [
    ("advice", "x" * 32768),
    ("advice", "unsafe\x01advice"),
    ("unit_hours", "9" * 400 + ".0"),
])
def test_merge_refusal_preserves_tracker_and_backup(tracker, tmp_path, field, value):
    case = json.loads((ROOT / "tests/golden/65040189.json").read_text(encoding="utf-8"))["case"]
    if field == "unit_hours":
        case["samples"][0][field] = value
    else:
        case[field] = value
    before = tracker.read_bytes()
    with pytest.raises(ValueError, match="Oil samples"):
        merge_selected(tracker, [case], tmp_path / "Backups", serial="OA-000001")
    assert tracker.read_bytes() == before
    assert read_rows(tracker, "Oil samples", 3)[1] == []
    backups = list((tmp_path / "Backups").glob("*.xlsx"))
    assert len(backups) == 1 and backups[0].read_bytes() == before


def test_invalid_fill_of_existing_blank_is_refused(tracker, tmp_path):
    case = json.loads((ROOT / "tests/golden/65040189.json").read_text(encoding="utf-8"))["case"]
    case["advice"] = ""
    merge_selected(tracker, [case], tmp_path / "Backups", serial="OA-000001")
    before = tracker.read_bytes()
    case["advice"] = "bad\x01text"
    with pytest.raises(ValueError, match="Oil samples.*AV4"):
        merge_selected(tracker, [case], tmp_path / "Backups", serial="OA-000002")
    assert tracker.read_bytes() == before
    assert read_rows(tracker, "Oil samples", 3)[1][0]["Lab recommendation"] == ""


def test_invalid_xml_in_nonworksheet_part_refused_for_new_destination(tracker, tmp_path):
    book = Book(tracker)
    part = next(p for p in book.parts if p.startswith("xl/drawings/") and p.endswith(".xml"))
    book.put(part, book.text(part) + "<broken>")
    dest = tmp_path / "new.xlsx"
    before = tracker.read_bytes()
    with pytest.raises(ValueError, match="invalid output XML"):
        book.save(dest)
    assert not dest.exists()
    assert tracker.read_bytes() == before
    assert list(tmp_path.glob("*.xlsx")) == [tracker]
