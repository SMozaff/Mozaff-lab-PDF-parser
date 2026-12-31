"""A09: missing sample-table rows become review-visible manifest flags."""
import copy
import json
from pathlib import Path

import fitz
import pytest
from openpyxl import load_workbook

from oilapp import flag_guide, i18n, parser, review
from oilapp.mapping import sample_records
from oilapp.organizer import organize
from oilapp.tracker import derive_blank_template, merge_selected, read_rows

ROOT = Path(__file__).resolve().parents[1]
PDF = ROOT / "examples/d19-6504_261107_202710.pdf"
MISSING = "MISSING_REQUIRED_ROW"
ROWS = {
    label: spec["key"]
    for label, spec in parser.MAN["sample_columns"]["rows"].items()
    if label != "Lab ID"
}


def case():
    return json.loads((ROOT / "tests/golden/65040189.json").read_text(encoding="utf-8"))["case"]


def parsed(monkeypatch, cases):
    monkeypatch.setattr(parser.textdecode, "install", lambda: None)
    monkeypatch.setattr(parser, "_run", lambda _: copy.deepcopy(cases))
    monkeypatch.setattr(parser, "page_kinds", lambda _: [("data", None)])
    return parser.parse_file("synthetic.pdf")


@pytest.mark.parametrize("label,key", ROWS.items())
def test_missing_sample_row_promotes_to_declared_flag(monkeypatch, label, key):
    source = case()
    source["flags"] = ["MISSING_ROW " + label]
    for sample in source["samples"]:
        del sample[key]
    cases, flags = parsed(monkeypatch, [source])
    assert cases[0]["flags"] == source["flags"]  # keep row-name diagnostic
    assert all(key not in s for s in cases[0]["samples"])
    assert MISSING in flags[source["lab_id"]]
    assert not any(f.startswith("MISSING_ROW ") for f in flags[source["lab_id"]])


def test_missing_sample_key_without_layout_diagnostic_is_detected(monkeypatch):
    source = case()
    del source["samples"][1]["received_date"]
    _, flags = parsed(monkeypatch, [source])
    assert MISSING in flags[source["lab_id"]]


def test_diagnostic_is_preserved_even_when_keys_present(monkeypatch):
    source = case()
    source["flags"] = ["MISSING_ROW Oil Added"]
    _, flags = parsed(monkeypatch, [source])
    assert MISSING in flags[source["lab_id"]]


def test_multiple_missing_rows_and_measurement_emit_one_canonical_flag(monkeypatch):
    source = case()
    source["flags"] = ["MISSING_ROW Oil Added", "MISSING_ROW Unit Hours"]
    source["meas"] = [m for m in source["meas"] if m["label"] != "Iron"]
    _, flags = parsed(monkeypatch, [source])
    assert flags[source["lab_id"]].count(MISSING) == 1


def test_printed_blank_cells_not_confused_with_absent_rows(monkeypatch):
    source = case()
    source["samples"][1]["unit_hours"] = ""
    source["samples"][1]["oil_added"] = ""
    source["samples"][1]["oil_change_date"] = " / / "
    next(m for m in source["meas"] if m["label"] == "Viscosity @ 100 C")["vals"][1] = ""
    _, flags = parsed(monkeypatch, [source])
    assert MISSING not in flags[source["lab_id"]]
    records = sample_records(source, serial=None, archive_path=None)
    assert records[1]["Oil top-up (source units)"] == "0"
    assert records[1]["SMR at sample (h)"] == ""


def test_missing_oil_added_row_does_not_invent_zero():
    source = case()
    for sample in source["samples"]:
        del sample["oil_added"]
    records = sample_records(source, serial=None, archive_path=None)
    assert all(r["Oil top-up (source units)"] == "" for r in records)


def test_missing_oil_added_remains_fillable_by_later_complete_report(tmp_path):
    missing = case()
    for sample in missing["samples"]:
        del sample["oil_added"]
    tracker = derive_blank_template(ROOT / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx",
                                    tmp_path / "tracker.xlsx")
    merge_selected(tracker, [missing], tmp_path / "Backups",
                   serial="OA-000001", archive_path="first.pdf")
    _, rows = read_rows(tracker, "Oil samples", 3)
    assert all(r["Oil top-up (source units)"] in (None, "") for r in rows)

    complete = case()
    complete["samples"][0]["oil_added"] = "25"
    report = merge_selected(tracker, [complete], tmp_path / "Backups",
                            serial="OA-000002", archive_path="second.pdf")
    _, rows = read_rows(tracker, "Oil samples", 3)
    current = next(r for r in rows if r["Lab ID"] == complete["lab_id"])
    assert current["Oil top-up (source units)"] == 25
    assert not any(c[1] == "Oil top-up (source units)" for c in report.contradictions)


@pytest.mark.parametrize("reverse", [False, True])
def test_duplicate_current_id_unions_missing_row_flag_without_leaking(monkeypatch, reverse):
    missing, clean, unrelated = case(), case(), case()
    missing["flags"] = ["MISSING_ROW Bottel ID"]
    for s in missing["samples"]:
        del s["bottle_id"]
    unrelated["lab_id"] = "65049999"
    unrelated["samples"][0]["lab_id_hyphenated"] = "6504-9999"
    copies = [missing, clean]
    if reverse:
        copies.reverse()
    _, flags = parsed(monkeypatch, copies + [unrelated])
    assert MISSING in flags[missing["lab_id"]]
    assert "DUPLICATE_LAB_ID_IN_FILE" in flags[missing["lab_id"]]
    assert MISSING not in flags[unrelated["lab_id"]]


def test_missing_row_guide_covers_sample_metadata_in_both_languages():
    previous = i18n.language()
    try:
        i18n.set_language("en")
        assert "sample-table" in flag_guide.describe(MISSING)
        i18n.set_language("fa")
        assert "جدول نمونه" in flag_guide.describe(MISSING)
    finally:
        i18n.set_language(previous)


def test_actual_pdf_missing_sample_row_survives_organize_extract_and_review(tmp_path):
    inbox = tmp_path / "Inbox"
    inbox.mkdir()
    modified = inbox / "missing-oil-added-row.pdf"
    # Copy only the first data page; remove the printed Oil Added label.
    # The reference PDF itself is never modified.
    with fitz.open(PDF) as doc:
        doc.select([0])
        page = doc[0]
        page.add_redact_annot(fitz.Rect(15, 348.5, 120, 356.5), fill=False)
        page.apply_redactions()
        doc.save(modified)
    result = organize(tmp_path)
    assert [r.action for r in result] == ["moved"]
    cases = review.extract(tmp_path)
    assert len(cases) == 1
    source = cases[0]
    assert "MISSING_ROW Oil Added" in source.get("flags", [])
    assert MISSING in source["_flags"]
    assert all("oil_added" not in s for s in source["samples"])
    items = review.build_items(cases)
    assert len(items) == len(source["samples"])
    assert any(i.is_history for i in items)
    assert all(MISSING in i.flags for i in items)
    assert all(i.selected == (not i.is_history) for i in items)
    wb = load_workbook(tmp_path / "RawData.xlsx", read_only=True)
    try:
        rows = list(wb["Cases"].values)
        flag_col = rows[0].index("Flags")
        added_col = rows[0].index("Oil top-up (source units)")
        assert len(rows) - 1 == len(items)
        assert all(MISSING in r[flag_col].split(", ") for r in rows[1:])
        assert all(r[added_col] is None for r in rows[1:])
        flags = list(wb["Flags"].values)[1:]
        assert {(r[0], r[1]) for r in flags if r[1] == MISSING} == {
            (i.lab_id, MISSING) for i in items
        }
    finally:
        wb.close()
