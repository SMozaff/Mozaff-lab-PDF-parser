"""C02: existing tracker formulas survive merges as formulas, not scalars/blanks."""
import copy
import json
import re
from html import escape
from pathlib import Path

import pytest
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from oilapp.mapping import OIL_SAMPLES_HEADERS
from oilapp.review import build_items, merge_items
from oilapp.tracker import derive_blank_template, read_rows
from oilapp.xlsxio import Book

ROOT = Path(__file__).resolve().parent.parent
TRACKER = ROOT / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx"
GOLDEN = ROOT / "tests" / "golden" / "65040189.json"
_NO_CACHE = object()


def _case(lab="1234-0001", *, serial="OA-000001",
          archive="Archive/1405-08/OA-000001.pdf"):
    case = copy.deepcopy(json.loads(GOLDEN.read_text(encoding="utf-8"))["case"])
    case["samples"] = case["samples"][:1]
    case["samples"][0]["lab_id_hyphenated"] = lab
    for m in case["meas"]:
        m["vals"] = list(m.get("vals") or [])[:1] or [""]
    case["_serial"] = serial
    case["_archive_path"] = archive
    case["_source_file"] = Path(archive).name
    case["_flags"] = []
    case["_index_duplicate"] = False
    return case


def _merge_case(tracker, case, tmp_path):
    items = build_items([case], tracker_path=tracker)
    for it in items:
        it.selected = not it.is_history
    return merge_items(items, [case], tracker, tmp_path / "Backups")


def _cell_re(prefix, ref):
    return re.compile(
        rf'<{prefix}c\b[^>]*?\br="{re.escape(ref)}"[^>]*?(?:/>|>.*?</{prefix}c>)',
        re.S,
    )


def _style_attr(old_cell):
    opening = old_cell.split(">", 1)[0]
    m = re.search(r'\bs="([^"]*)"', opening)
    return f' s="{m.group(1)}"' if m else ""


def _replace_cell(tracker: Path, sheet: str, ref: str, build):
    book = Book(tracker)
    part = book.sheet_part(sheet)
    xml = book.text(part)
    prefix = re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1)
    pattern = _cell_re(prefix, ref)
    m = pattern.search(xml)
    assert m, f"missing cell {sheet}!{ref}"
    new_cell = build(prefix, _style_attr(m.group(0)))
    xml = pattern.sub(lambda _m: new_cell, xml, count=1)
    book.put(part, xml)
    book.save()


def _set_formula(tracker: Path, sheet: str, ref: str, expression: str, *,
                 cached=_NO_CACHE, t=None, f_attrs=""):
    def build(prefix, style):
        t_attr = f' t="{t}"' if t is not None else ""
        inner = f'<{prefix}f{f_attrs}>{escape(expression, quote=False)}</{prefix}f>'
        if cached is not _NO_CACHE:
            inner += f"<{prefix}v>{escape(str(cached), quote=False)}</{prefix}v>"
        return f'<{prefix}c r="{ref}"{style}{t_attr}>{inner}</{prefix}c>'
    _replace_cell(tracker, sheet, ref, build)


def _clear_cell(tracker: Path, sheet: str, ref: str):
    _replace_cell(tracker, sheet, ref, lambda prefix, style: f'<{prefix}c r="{ref}"{style} />')


def _openpyxl_cell(tracker, sheet, ref, *, data_only=False):
    wb = load_workbook(tracker, data_only=data_only)
    try:
        return wb[sheet][ref]
    finally:
        wb.close()


def _table_ref(tracker, sheet):
    book = Book(tracker)
    text = book.text(book.table_part(sheet))
    return re.search(r'\bref="([^"]+)"', text).group(1)


def test_service_interval_formula_without_cache_survives_and_blank_is_filled(tmp_path):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, case, tmp_path)
    _set_formula(out, "Oil samples", "K4", "250+250")
    _clear_cell(out, "Oil samples", "F4")
    assert read_rows(out, "Oil samples", 3)[1][0]["Producer"] == ""

    _merge_case(out, case, tmp_path)

    cell = _openpyxl_cell(out, "Oil samples", "K4")
    assert cell.value == "=250+250"
    assert cell.data_type == "f"
    rows = read_rows(out, "Oil samples", 3)[1]
    assert rows[0]["Producer"]  # genuine blank was filled


@pytest.mark.parametrize("cached,t", [
    (_NO_CACHE, None),
    ("", None),
    ("500", None),
    ("cached text", "str"),
    ("#DIV/0!", "e"),
])
def test_formula_with_any_cached_result_kind_is_preserved(tmp_path, cached, t):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / f"out-{t}-{cached!r}.xlsx")
    _merge_case(out, case, tmp_path)
    _set_formula(out, "Oil samples", "K4", "250+250", cached=cached, t=t)

    _merge_case(out, case, tmp_path)

    cell = _openpyxl_cell(out, "Oil samples", "K4")
    assert cell.value == "=250+250"
    assert cell.data_type == "f"


def test_parser_populatable_formula_column_still_wins(tmp_path):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, case, tmp_path)
    _set_formula(out, "Oil samples", "O4", "1+1", cached="2")

    reports = _merge_case(out, case, tmp_path)

    cell = _openpyxl_cell(out, "Oil samples", "O4")
    assert cell.value == "=1+1"
    assert cell.data_type == "f"
    rows = read_rows(out, "Oil samples", 3)[1]
    assert float(rows[0]["Fe (ppm)"]) == 2.0  # cached display, not imported 19.52
    assert any(
        column == "Fe (ppm)"
        for _s, _a, rep in reports
        for _lab, column, _existing, _parsed in rep.contradictions
    )


def test_append_new_row_and_merge_again_keep_formula_table_and_log(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _set_formula(out, "Oil samples", "K4", "250+250", cached="500")

    _merge_case(out, second, tmp_path)
    assert _table_ref(out, "Oil samples") == "A3:BB5"

    _merge_case(out, second, tmp_path)

    cell = _openpyxl_cell(out, "Oil samples", "K4")
    assert cell.value == "=250+250"
    assert cell.data_type == "f"
    oil = read_rows(out, "Oil samples", 3)[1]
    log = read_rows(out, "PDF Import Log", 1)[1]
    assert [r["Lab ID"] for r in oil] == ["12340001", "12340002"]
    assert [r["Lab ID"] for r in log] == ["12340001", "12340002", "12340002"]
    assert _table_ref(out, "Oil samples") == "A3:BB5"


def test_formula_like_imported_string_stays_literal_text(tmp_path):
    case = _case()
    case["advice"] = "=1+1"
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")

    _merge_case(out, case, tmp_path)

    header = OIL_SAMPLES_HEADERS
    ref = f"{get_column_letter(header.index('Lab recommendation') + 1)}4"
    cell = _openpyxl_cell(out, "Oil samples", ref, data_only=False)
    assert cell.value == "=1+1"
    assert cell.data_type != "f"
    book = Book(out)
    xml = book.text(book.sheet_part("Oil samples"))
    formula_cell = _cell_re(re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1), ref)
    m = formula_cell.search(xml)
    assert m and "<x:f" not in m.group(0) and "<f" not in m.group(0)


def test_formula_attributes_and_cached_xml_survive_when_sibling_cell_is_filled(tmp_path):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, case, tmp_path)
    _set_formula(out, "Oil samples", "K4", "SUM(I4:J4)", cached="30",
                 f_attrs=' t="array" ref="K4"')
    _clear_cell(out, "Oil samples", "F4")

    _merge_case(out, case, tmp_path)

    book = Book(out)
    xml = book.text(book.sheet_part("Oil samples"))
    prefix = re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1)
    cell = _cell_re(prefix, "K4").search(xml).group(0)
    assert f'<{prefix}f t="array" ref="K4">SUM(I4:J4)</{prefix}f>' in cell
    assert f"<{prefix}v>30</{prefix}v>" in cell


def test_existing_import_log_formula_survives_appending_a_log_row(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _set_formula(out, "PDF Import Log", "I2", "1+1", cached="2")

    _merge_case(out, second, tmp_path)

    cell = _openpyxl_cell(out, "PDF Import Log", "I2")
    assert cell.value == "=1+1"
    assert cell.data_type == "f"
    assert len(read_rows(out, "PDF Import Log", 1)[1]) == 2


def test_unsupported_formula_in_header_fails_without_replacing_workbook(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _set_formula(out, "Oil samples", "A3", '"Record ID"', cached="Record ID", t="str")
    before = out.read_bytes()

    with pytest.raises(ValueError, match="cannot be preserved safely"):
        _merge_case(out, second, tmp_path)

    assert out.read_bytes() == before


def test_formula_outside_table_data_is_refused_without_replacing_workbook(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    book = Book(out)
    part = book.sheet_part("Oil samples")
    xml = book.text(part)
    prefix = re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1)
    row = (f'<{prefix}row r="5"><{prefix}c r="BC5">'
           f'<{prefix}f>1+1</{prefix}f></{prefix}c></{prefix}row>')
    assert f"</{prefix}sheetData>" in xml
    xml = xml.replace(f"</{prefix}sheetData>", row + f"</{prefix}sheetData>", 1)
    book.put(part, xml)
    book.save()
    before = out.read_bytes()

    with pytest.raises(ValueError, match="cannot be preserved safely"):
        _merge_case(out, second, tmp_path)

    assert out.read_bytes() == before


def test_excel_style_resave_keeps_formula_on_next_merge(tmp_path):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, case, tmp_path)
    _set_formula(out, "Oil samples", "K4", "250+250", cached="500")
    book = Book(out)
    for part in [p for p in book.parts if p.startswith(("xl/worksheets/s", "xl/tables/"))]:
        text = book.text(part).replace("<x:", "<").replace("</x:", "</").replace(
            "xmlns:x=", "xmlns=")
        book.put(part, text)
    book.save()

    _merge_case(out, case, tmp_path)

    cell = _openpyxl_cell(out, "Oil samples", "K4")
    assert cell.value == "=250+250"
    assert cell.data_type == "f"
    assert len(read_rows(out, "Oil samples", 3)[1]) == 1
