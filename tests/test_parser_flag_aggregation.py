"""A03: no validator flag may disappear when a Lab ID occurs more than once."""
import copy
import json
from pathlib import Path

import pytest
from openpyxl import load_workbook

from oilapp import parser, review
from oilapp.rawdata import write_rawdata


def _case():
    return json.loads((Path(__file__).parent / "golden" / "65040189.json")
                      .read_text(encoding="utf-8"))["case"]


def _individual_flags(case):
    return (set(parser._case_flags(case)) | set(parser._brand_flags(case))
            | set(parser._section_flags(case)))


def _parse(monkeypatch, cases, kinds=(("report", None),)):
    monkeypatch.setattr(parser.textdecode, "install", lambda: None)
    monkeypatch.setattr(parser, "_run", lambda _: copy.deepcopy(cases))
    monkeypatch.setattr(parser, "page_kinds", lambda _: kinds)
    return parser.parse_file("synthetic.pdf")


@pytest.mark.parametrize("reverse", [False, True])
def test_duplicate_case_flags_are_union_in_either_order(monkeypatch, reverse):
    first, second, unrelated = _case(), _case(), _case()
    first["job_project"] = "unrecognized project"
    second["oil_name"] = "unrecognized lubricant"
    unrelated["lab_id"] = "65049999"
    unrelated["samples"][0]["lab_id_hyphenated"] = "6504-9999"
    original = [first, second]
    if reverse:
        original.reverse()
    cases, flags = _parse(monkeypatch, original + [unrelated])
    first_flags, second_flags = _individual_flags(first), _individual_flags(second)
    assert "SITE_UNKNOWN" in first_flags - second_flags
    assert "BRAND_NOT_IN_LOOKUP" in second_flags - first_flags
    assert flags[first["lab_id"]] == sorted(first_flags | second_flags |
                                             {"DUPLICATE_LAB_ID_IN_FILE"})
    assert flags[unrelated["lab_id"]] == sorted(_individual_flags(unrelated))
    assert cases == [parser._apply_value_rules(copy.deepcopy(c)) for c in original + [unrelated]]


def test_repeated_id_file_flags_once_and_unknown_page_unchanged(monkeypatch):
    first, second, third, unrelated = [_case() for _ in range(4)]
    second["report_date"] = "1405/09/01"
    third["report_date"] = "1405/09/02"
    unrelated["lab_id"] = "65049999"
    unrelated["samples"][0]["lab_id_hyphenated"] = "6504-9999"
    _, flags = _parse(monkeypatch, [first, second, third, unrelated],
                      (("report", None), ("unknown", None)))
    assert flags[first["lab_id"]] == sorted(
        _individual_flags(first) | _individual_flags(second) | _individual_flags(third)
        | {"DUPLICATE_LAB_ID_IN_FILE", "MULTI_DATE_FILE"})
    assert flags[unrelated["lab_id"]] == sorted(_individual_flags(unrelated) | {"MULTI_DATE_FILE"})
    assert flags["__file__"] == ["UNKNOWN_PAGE"]


def test_no_cases_still_reports_unknown_page(monkeypatch):
    assert _parse(monkeypatch, [], (("unknown", None),)) == ([], {"__file__": ["UNKNOWN_PAGE"]})


def _short_case(history_id):
    case = _case()
    case["samples"] = case["samples"][:2]
    case["samples"][1]["lab_id_hyphenated"] = history_id
    for m in case["meas"]:
        m["vals"] = m["vals"][:2]
    return case


def _read_flags(path):
    wb = load_workbook(path, read_only=True)
    try:
        rows = list(wb["Cases"].values)
        # Cases has both a fixed Lab ID column and an Oil samples Lab ID column.
        i = rows[0].index("Lab ID")
        j = rows[0].index("Flags")
        cases = {r[i]: set((r[j] or "").split(", ")) - {""} for r in rows[1:]}
        flags = [(r[0], r[1]) for r in list(wb["Flags"].values)[1:]]
        return cases, flags
    finally:
        wb.close()


@pytest.mark.parametrize("reverse", [False, True])
def test_extract_retains_source_specific_flags_for_duplicate_current_id(tmp_path, monkeypatch, reverse):
    first = _short_case("6457-0080")
    second = _short_case("6457-0081")
    first.update(_flags=["SITE_UNKNOWN", "DATE_INVALID"], _source_file="first.pdf")
    second.update(_flags=["BRAND_NOT_IN_LOOKUP", "DATE_INVALID"], _source_file="second.pdf")
    cases = [first, second]
    if reverse:
        cases.reverse()
    (tmp_path / "Index.xlsx").touch()
    monkeypatch.setattr(review, "build_cases", lambda *a, **kw: cases)
    assert review.extract(tmp_path) == cases
    exported, flag_rows = _read_flags(tmp_path / "RawData.xlsx")
    expected = {"65040189": {"SITE_UNKNOWN", "DATE_INVALID", "BRAND_NOT_IN_LOOKUP"},
                "64570080": {"SITE_UNKNOWN", "DATE_INVALID"},
                "64570081": {"BRAND_NOT_IN_LOOKUP", "DATE_INVALID"}}
    # Other existing contradiction rules are independent of this audit item.
    assert {k: v - {"MEASUREMENT_CONTRADICTION"} for k, v in exported.items()} == expected
    relevant = [(lab, flag) for lab, flag in flag_rows if flag != "MEASUREMENT_CONTRADICTION"]
    assert sorted(relevant) == sorted((lab, flag) for lab, flags in expected.items() for flag in flags)


def test_rawdata_legacy_flag_mapping_still_works(tmp_path):
    case = _short_case("6457-0080")
    out = tmp_path / "RawData.xlsx"
    write_rawdata(out, [case], flags_by_lab_id={case["lab_id"]: ["DATE_INVALID"]})
    exported, rows = _read_flags(out)
    assert exported == {"65040189": {"DATE_INVALID"}, "64570080": {"DATE_INVALID"}}
    assert sorted(rows) == [("64570080", "DATE_INVALID"), ("65040189", "DATE_INVALID")]


def test_empty_source_flags_are_authoritative_not_another_copy(tmp_path):
    case = _short_case("6457-0080")
    case["_flags"] = []
    out = tmp_path / "RawData.xlsx"
    write_rawdata(out, [case], flags_by_lab_id={case["lab_id"]: ["DATE_INVALID"]})
    exported, rows = _read_flags(out)
    assert exported == {"65040189": set(), "64570080": set()}
    assert rows == []
