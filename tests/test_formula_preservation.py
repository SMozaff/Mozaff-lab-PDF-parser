"""C02: existing tracker formulas survive merges as formulas, not scalars/blanks."""
import copy
import json
import re
import zipfile
from html import escape, unescape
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
                 cached=_NO_CACHE, t=None, f_attrs="", cell_attrs=""):
    def build(prefix, style):
        t_attr = f' t="{t}"' if t is not None else ""
        inner = f'<{prefix}f{f_attrs}>{escape(expression, quote=False)}</{prefix}f>'
        if cached is not _NO_CACHE:
            inner += f"<{prefix}v>{escape(str(cached), quote=False)}</{prefix}v>"
        return f'<{prefix}c r="{ref}"{style}{t_attr}{cell_attrs}>{inner}</{prefix}c>'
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


def _table_text(tracker, sheet):
    book = Book(tracker)
    return book.text(book.table_part(sheet))


def _edit_table(tracker, sheet, edit):
    book = Book(tracker)
    part = book.table_part(sheet)
    text = book.text(part)
    book.put(part, edit(text))
    book.save()


def _table_prefix(text):
    return re.search(r"<((?:\w+:)?)table\b", text).group(1)


def _add_column_child(tracker, sheet, column_name, child, formula, *,
                      extra_attrs=""):
    def edit(text):
        tp = _table_prefix(text)
        pattern = re.compile(
            rf'<{tp}tableColumn\b([^>]*?)(?:/>|>(.*?)</{tp}tableColumn>)', re.S)
        found = False

        def repl(m):
            nonlocal found
            attrs = m.group(1)
            name = re.search(r'\bname="([^"]*)"', attrs)
            if not name or unescape(name.group(1)) != column_name:
                return m.group(0)
            found = True
            attrs = attrs + extra_attrs
            inner = m.group(2) or ""
            inner += f'<{tp}{child}>{escape(formula, quote=False)}</{tp}{child}>'
            return f'<{tp}tableColumn{attrs}>{inner}</{tp}tableColumn>'

        text = pattern.sub(repl, text)
        assert found, f"missing table column {column_name!r}"
        return text
    _edit_table(tracker, sheet, edit)


def _add_auto_filter(tracker, sheet, ref):
    def edit(text):
        tp = _table_prefix(text)
        root = re.search(rf'<{tp}table\b[^>]*>', text).group(0)
        return text.replace(root, root + f'<{tp}autoFilter ref="{ref}" />', 1)
    _edit_table(tracker, sheet, edit)


def _insert_row_xml(tracker, sheet, add_body):
    """add_body(prefix) -> row XML appended after existing sheetData rows."""
    book = Book(tracker)
    part = book.sheet_part(sheet)
    xml = book.text(part)
    prefix = re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1)
    close = f"</{prefix}sheetData>"
    assert close in xml
    xml = xml.replace(close, add_body(prefix) + close, 1)
    book.put(part, xml)
    book.save()


def _insert_row_ordered(tracker, sheet, add_body):
    """add_body(prefix) -> row XML inserted in numeric row order."""
    book = Book(tracker)
    part = book.sheet_part(sheet)
    xml = book.text(part)
    prefix = re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1)
    row_xml = add_body(prefix)
    rnum = int(re.search(r'\br="(\d+)"', row_xml).group(1))
    insert_at = xml.index(f"</{prefix}sheetData>")
    pattern = re.compile(
        rf'<{prefix}row\b[^>]*?\br="(\d+)"[^>]*?(?:/>|>.*?</{prefix}row>)',
        re.S)
    for m in pattern.finditer(xml):
        if int(m.group(1)) > rnum:
            insert_at = m.start()
            break
    xml = xml[:insert_at] + row_xml + xml[insert_at:]
    book.put(part, xml)
    book.save()


def _move_row(tracker, sheet, old, new):
    book = Book(tracker)
    part = book.sheet_part(sheet)
    xml = book.text(part)
    prefix = re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1)
    pattern = re.compile(
        rf'<{prefix}row\b[^>]*?\br="{old}"[^>]*?(?:/>|>.*?</{prefix}row>)',
        re.S)
    m = pattern.search(xml)
    assert m, f"missing row {old} in {sheet}"
    row_xml = re.sub(rf'\br="{old}"', f'r="{new}"', m.group(0), count=1)
    row_xml = re.sub(
        rf'(<{prefix}c\b[^>]*?\br="[A-Z]+){old}(")',
        rf'\g<1>{new}\2', row_xml)
    xml = xml.replace(m.group(0), row_xml, 1)
    book.put(part, xml)
    book.save()


def _rewrite_zip(path, updates=None, additions=None):
    updates = updates or {}
    additions = additions or {}
    with zipfile.ZipFile(path) as zf:
        infos = zf.infolist()
        parts = {i.filename: zf.read(i.filename) for i in infos}
    for name, value in updates.items():
        assert name in parts, name
        parts[name] = value if isinstance(value, bytes) else value.encode("utf-8")
    for name, value in additions.items():
        assert name not in parts, name
        parts[name] = value if isinstance(value, bytes) else value.encode("utf-8")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as out:
        names = [i.filename for i in infos] + [n for n in additions if n not in parts or n not in [i.filename for i in infos]]
        seen = set()
        for name in names:
            if name in seen or name not in parts:
                continue
            seen.add(name)
            out.writestr(name, parts[name])


def _inject_calc_chain(tracker, chain_xml):
    with zipfile.ZipFile(tracker) as zf:
        names = zf.namelist()
        ct = zf.read("[Content_Types].xml").decode("utf-8")
        rels = zf.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    assert "calcChain" not in ct and "calcChain" not in rels
    ct = ct.replace("</Types>",
                    '<Override PartName="/xl/calcChain.xml" '
                    'ContentType="application/vnd.openxmlformats-officedocument.'
                    'spreadsheetml.calcChain+xml" /></Types>')
    rels = rels.replace("</Relationships>",
                        '<Relationship Type="http://schemas.openxmlformats.org/'
                        'officeDocument/2006/relationships/calcChain" '
                        'Target="/xl/calcChain.xml" Id="Rc02calcChain" /></Relationships>')
    _rewrite_zip(tracker, updates={"[Content_Types].xml": ct,
                                   "xl/_rels/workbook.xml.rels": rels},
                 additions={"xl/calcChain.xml": chain_xml})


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
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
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


def test_table_totals_formula_and_metadata_survive_merges(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _add_column_child(out, "Oil samples", "Service interval (h)",
                      "totalsRowFormula",
                      "SUBTOTAL(109,[Service interval (h)])",
                      extra_attrs=' dataDxfId="7"')
    _add_auto_filter(out, "Oil samples", "A3:BB4")

    _merge_case(out, second, tmp_path)

    text = _table_text(out, "Oil samples")
    assert 'id="11" name="Service interval (h)"' in text
    assert 'dataDxfId="7"' in text
    assert ("<x:totalsRowFormula>SUBTOTAL(109,[Service interval (h)])"
            "</x:totalsRowFormula>") in text
    assert re.search(r'<x:table\b[^>]*\bref="A3:BB5"', text)
    assert '<x:autoFilter ref="A3:BB5" />' in text
    assert _table_ref(out, "Oil samples") == "A3:BB5"

    _merge_case(out, second, tmp_path)
    text = _table_text(out, "Oil samples")
    assert "<x:totalsRowFormula>" in text
    assert _table_ref(out, "Oil samples") == "A3:BB5"


def test_table_schema_change_is_refused_without_replacing_workbook(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _edit_table(out, "Oil samples", lambda t: t.replace(
        'name="Service interval (h)"', 'name="Renamed interval"', 1))
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, second, tmp_path)
    message = str(exc.value)
    assert "Oil samples" in message
    assert "cannot be preserved safely" in message
    assert out.read_bytes() == before


def test_active_totals_row_configuration_is_refused_safely(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _add_column_child(out, "Oil samples", "Service interval (h)",
                      "totalsRowFormula", "SUBTOTAL(109,[Service interval (h)])")
    _edit_table(out, "Oil samples", lambda t: t.replace(
        'totalsRowShown="0"', 'totalsRowCount="1" totalsRowShown="1"', 1))
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, second, tmp_path)
    message = str(exc.value)
    assert "Oil samples" in message
    assert "totals" in message.lower()
    assert "cannot be preserved safely" in message
    assert out.read_bytes() == before


def test_array_formula_range_protects_blank_cell_from_pdf(tmp_path):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, case, tmp_path)
    _set_formula(out, "Oil samples", "N4", "O4*2",
                 f_attrs=' t="array" ref="N4:O4"')
    _clear_cell(out, "Oil samples", "O4")

    _merge_case(out, case, tmp_path)

    book = Book(out)
    xml = book.text(book.sheet_part("Oil samples"))
    prefix = re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1)
    n4 = _cell_re(prefix, "N4").search(xml).group(0)
    assert f'<{prefix}f t="array" ref="N4:O4">O4*2</{prefix}f>' in n4
    assert _openpyxl_cell(out, "Oil samples", "O4").value is None
    assert read_rows(out, "Oil samples", 3)[1][0]["Fe (ppm)"] == ""


def test_shared_formula_range_protects_blank_cell_from_pdf(tmp_path):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, case, tmp_path)
    _set_formula(out, "Oil samples", "N4", "O4*2",
                 f_attrs=' t="shared" ref="N4:O4" si="0"')
    _clear_cell(out, "Oil samples", "O4")

    _merge_case(out, case, tmp_path)

    assert _openpyxl_cell(out, "Oil samples", "N4").value == "=O4*2"
    assert _openpyxl_cell(out, "Oil samples", "O4").value is None
    assert read_rows(out, "Oil samples", 3)[1][0]["Fe (ppm)"] == ""


@pytest.mark.parametrize("label,f_attrs,cell_attrs", [
    ("dynamic", ' t="array" ref="N4:O4"', ' cm="1"'),
    ("dynamic-single", ' t="array" ref="N4"', ' cm="1"'),
    ("dataTable", ' t="dataTable" ref="N4:O4" dt2D="1" dtr="1" r1="A4" r2="B4"', ""),
])
def test_unsupported_formula_structures_are_refused_safely(
        tmp_path, label, f_attrs, cell_attrs):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, case, tmp_path)
    _set_formula(out, "Oil samples", "N4", "" if label == "dataTable" else "O4*2",
                 f_attrs=f_attrs, cell_attrs=cell_attrs)
    _clear_cell(out, "Oil samples", "O4")
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, case, tmp_path)
    message = str(exc.value)
    assert "Oil samples" in message
    assert "N4" in message
    assert "cannot be preserved safely" in message
    assert (label.lower() in message.lower() or
            "unsupported" in message.lower())
    assert out.read_bytes() == before


def test_shared_formula_without_master_is_refused_safely(tmp_path):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, case, tmp_path)
    _set_formula(out, "Oil samples", "N4", "",
                 f_attrs=' t="shared" si="0"')
    _clear_cell(out, "Oil samples", "O4")
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, case, tmp_path)
    message = str(exc.value)
    assert "Oil samples" in message and "N4" in message
    assert "shared" in message.lower()
    assert "cannot be preserved safely" in message
    assert out.read_bytes() == before


def test_appended_row_cannot_overlap_formula_controlled_range(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _set_formula(out, "Oil samples", "N4", "O4*2",
                 f_attrs=' t="array" ref="N4:O5"')
    _clear_cell(out, "Oil samples", "O4")
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, second, tmp_path)
    message = str(exc.value)
    assert "Oil samples" in message and "N4:O5" in message
    assert "cannot be preserved safely" in message
    assert out.read_bytes() == before


@pytest.mark.parametrize("cached,t", [
    (_NO_CACHE, None),
    ("", None),
    ("12340001", None),
    ("12340001", "str"),
    ("#N/A", "e"),
])
def test_formula_backed_lab_id_is_refused(tmp_path, cached, t):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, case, tmp_path)
    _set_formula(out, "Oil samples", "L4", '"12340001"', cached=cached, t=t)
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, case, tmp_path)
    message = str(exc.value)
    assert "Oil samples" in message and "L4" in message
    assert "Lab ID" in message
    assert "identifier" in message.lower()
    assert out.read_bytes() == before
    assert len(read_rows(out, "Oil samples", 3)[1]) == 1


def test_formula_backed_record_id_is_refused(tmp_path):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, case, tmp_path)
    _set_formula(out, "Oil samples", "A4", '"PDF-12340001"')
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, case, tmp_path)
    message = str(exc.value)
    assert "Oil samples" in message and "A4" in message
    assert "Record ID" in message
    assert "identifier" in message.lower()
    assert out.read_bytes() == before


def test_literal_lab_id_still_matches_existing_row(tmp_path):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, case, tmp_path)
    _merge_case(out, case, tmp_path)

    oil = read_rows(out, "Oil samples", 3)[1]
    log = read_rows(out, "PDF Import Log", 1)[1]
    assert [r["Lab ID"] for r in oil] == ["12340001"]
    assert [r["Lab ID"] for r in log] == ["12340001", "12340001"]


def test_generated_sample_report_formulas_still_regenerate(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    cell = _openpyxl_cell(out, "Sample report", "B8")
    assert cell.data_type == "f"
    assert cell.value == '=IF(\'Oil samples\'!A4="","",\'Oil samples\'!A4)'

    _merge_case(out, second, tmp_path)

    assert _openpyxl_cell(out, "Sample report", "B8").data_type == "f"
    assert _openpyxl_cell(out, "Sample report", "B9").value == (
        '=IF(\'Oil samples\'!A5="","",\'Oil samples\'!A5)')
    assert [r["Lab ID"] for r in read_rows(out, "Machine history", 7)[1]] == [
        "12340001", "12340002"]
    assert len(read_rows(out, "Machine index", 7)[1]) == 1


@pytest.mark.parametrize("sheet,ref", [
    ("Machine history", "B8"),
    ("Machine index", "B8"),
    ("Sample report", "B8"),
])
def test_user_formula_inside_regenerated_derived_sheet_is_refused(
        tmp_path, sheet, ref):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _set_formula(out, sheet, ref, '"Custom"')
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, second, tmp_path)
    message = str(exc.value)
    assert sheet in message and ref in message
    assert "cannot be preserved safely" in message
    assert out.read_bytes() == before


def test_formula_above_regenerated_derived_sheet_region_survives(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _set_formula(out, "Machine history", "C2", '"keep"',
                 cached="keep", t="str")

    _merge_case(out, second, tmp_path)

    assert _openpyxl_cell(out, "Machine history", "C2").value == '="keep"'
    assert len(read_rows(out, "Machine history", 7)[1]) == 2
    assert len(read_rows(out, "Machine index", 7)[1]) == 1


def test_formula_below_regenerated_derived_sheet_region_is_refused(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _insert_row_xml(
        out, "Machine index",
        lambda p: f'<{p}row r="20"><{p}c r="B20"><{p}f>1+1</{p}f></{p}c></{p}row>')
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, second, tmp_path)
    message = str(exc.value)
    assert "Machine index" in message and "B20" in message
    assert "cannot be preserved safely" in message
    assert out.read_bytes() == before


def test_openpyxl_saved_inline_string_workbook_merges_and_preserves_formula(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _set_formula(out, "Oil samples", "K4", "250+250", cached="500")
    wb = load_workbook(out)
    resaved = tmp_path / "openpyxl-resaved.xlsx"
    wb.save(resaved)
    wb.close()
    book = Book(resaved)
    assert 't="inlineStr"' in book.text(book.sheet_part("Oil samples"))

    _merge_case(resaved, second, tmp_path)

    assert _openpyxl_cell(resaved, "Oil samples", "K4").value == "=250+250"
    assert [r["Lab ID"] for r in read_rows(resaved, "Oil samples", 3)[1]] == [
        "12340001", "12340002"]
    assert _table_ref(resaved, "Oil samples") == "A3:BB5"


def test_shared_string_committed_tracker_merges_and_preserves_formula(tmp_path):
    import shutil
    out = tmp_path / "committed-copy.xlsx"
    shutil.copy2(TRACKER, out)
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    book = Book(out)
    assert "xl/sharedStrings.xml" in book.parts
    assert 't="s"' in book.text(book.sheet_part("Oil samples"))

    _merge_case(out, first, tmp_path)
    _set_formula(out, "Oil samples", "K4", "250+250", cached="500")
    _merge_case(out, second, tmp_path)

    assert _openpyxl_cell(out, "Oil samples", "K4").value == "=250+250"
    assert [r["Lab ID"] for r in read_rows(out, "Oil samples", 3)[1]] == [
        "12340001", "12340002"]


def test_calc_chain_is_removed_when_formulas_change_and_calc_properties_preserved(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _set_formula(out, "Oil samples", "K4", "250+250", cached="500")
    workbook_before = Book(out).text("xl/workbook.xml")
    _inject_calc_chain(
        out,
        '<x:calcChain xmlns:x="http://schemas.openxmlformats.org/'
        'spreadsheetml/2006/main"><x:c r="K4" i="2" /></x:calcChain>')

    _merge_case(out, second, tmp_path)

    book = Book(out)
    assert "xl/calcChain.xml" not in book.parts
    assert "calcChain" not in book.text("xl/_rels/workbook.xml.rels")
    assert "calcChain" not in book.text("[Content_Types].xml")
    assert book.text("xl/workbook.xml") == workbook_before
    assert _openpyxl_cell(out, "Oil samples", "K4").value == "=250+250"
    assert _openpyxl_cell(out, "Sample report", "B9").value == (
        '=IF(\'Oil samples\'!A5="","",\'Oil samples\'!A5)')
    load_workbook(out, read_only=True).close()


def test_unsupported_calc_chain_is_refused_without_replacing_workbook(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _set_formula(out, "Oil samples", "K4", "250+250", cached="500")
    _inject_calc_chain(
        out,
        '<x:calcChain xmlns:x="http://schemas.openxmlformats.org/'
        'spreadsheetml/2006/main"><x:c r="K4" i="2" /><x:unknown /></x:calcChain>')
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, second, tmp_path)
    message = str(exc.value)
    assert "calc" in message.lower()
    assert "cannot be preserved safely" in message
    assert out.read_bytes() == before


def test_user_formula_matching_app_pattern_outside_old_table_is_refused(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    assert _table_ref(out, "Sample report") == "B7:R8"
    _insert_row_xml(
        out, "Sample report",
        lambda p: f'<{p}row r="9"><{p}c r="B9"><{p}f>'
                  f'IF(\'Oil samples\'!A5="","",\'Oil samples\'!A5)'
                  f'</{p}f></{p}c></{p}row>')
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, second, tmp_path)

    message = str(exc.value)
    assert "Sample report" in message and "B9" in message
    assert "cannot be preserved safely" in message
    assert out.read_bytes() == before


def test_libreoffice_resaved_workbook_merges_and_preserves_formulas(tmp_path):
    import shutil
    import subprocess

    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        pytest.skip("LibreOffice is not installed")
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    source_dir = tmp_path / "source"
    lo_dir = tmp_path / "lo"
    source_dir.mkdir()
    lo_dir.mkdir()
    out = derive_blank_template(TRACKER, source_dir / "out.xlsx")
    _merge_case(out, first, tmp_path)
    profile = (tmp_path / "lo-profile").as_uri()
    result = subprocess.run(
        [soffice, "--headless", f"-env:UserInstallation={profile}",
         "--convert-to", "xlsx", "--outdir", str(lo_dir), str(out)],
        capture_output=True, text=True, timeout=180)
    resaved = lo_dir / "out.xlsx"
    assert result.returncode == 0 and resaved.exists(), result.stderr
    workbook_before = Book(resaved).text("xl/workbook.xml")

    _merge_case(resaved, second, tmp_path)

    assert Book(resaved).text("xl/workbook.xml") == workbook_before
    assert _openpyxl_cell(resaved, "Sample report", "B8").value == (
        '=IF(\'Oil samples\'!A4="","",\'Oil samples\'!A4)')
    assert _openpyxl_cell(resaved, "Sample report", "B9").value == (
        '=IF(\'Oil samples\'!A5="","",\'Oil samples\'!A5)')
    assert [r["Lab ID"] for r in read_rows(resaved, "Oil samples", 3)[1]] == [
        "12340001", "12340002"]
    assert _table_ref(resaved, "Oil samples") == "A3:BB5"


def test_calc_chain_is_removed_when_workbook_has_no_formulas(tmp_path):
    from openpyxl import Workbook
    out = tmp_path / "no-formulas.xlsx"
    wb = Workbook()
    wb.active["A1"] = "plain"
    wb.save(out)
    wb.close()
    _inject_calc_chain(
        out,
        '<x:calcChain xmlns:x="http://schemas.openxmlformats.org/'
        'spreadsheetml/2006/main"><x:c r="A1" i="1" /></x:calcChain>')
    book = Book(out)
    book.save()

    book = Book(out)
    assert "xl/calcChain.xml" not in book.parts
    assert "calcChain" not in book.text("xl/_rels/workbook.xml.rels")
    assert "calcChain" not in book.text("[Content_Types].xml")
    load_workbook(out, read_only=True).close()


def test_calc_chain_entry_with_extra_flags_is_refused_safely(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _set_formula(out, "Oil samples", "K4", "250+250", cached="500")
    _inject_calc_chain(
        out,
        '<x:calcChain xmlns:x="http://schemas.openxmlformats.org/'
        'spreadsheetml/2006/main"><x:c r="K4" i="2" l="1" /></x:calcChain>')
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, second, tmp_path)
    message = str(exc.value)
    assert "calc" in message.lower()
    assert "cannot be preserved safely" in message
    assert out.read_bytes() == before


def test_calculated_fe_column_refuses_append_with_imported_scalar(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _set_formula(out, "Oil samples", "O4", "1+1", cached="2")
    _add_column_child(out, "Oil samples", "Fe (ppm)",
                      "calculatedColumnFormula", "1+1")
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, second, tmp_path)

    message = str(exc.value)
    assert "Oil samples" in message
    assert "Fe (ppm)" in message
    assert "calculated" in message.lower()
    assert "cannot be preserved safely" in message
    assert out.read_bytes() == before
    assert _openpyxl_cell(out, "Oil samples", "O4").value == "=1+1"


def test_calculated_service_interval_refuses_blank_appended_row(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _set_formula(out, "Oil samples", "K4", "I4+J4", cached="")
    _add_column_child(out, "Oil samples", "Service interval (h)",
                      "calculatedColumnFormula", "I4+J4")
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, second, tmp_path)

    message = str(exc.value)
    assert "Oil samples" in message
    assert "Service interval (h)" in message
    assert "calculated" in message.lower()
    assert "cannot be preserved safely" in message
    assert out.read_bytes() == before


def test_existing_blank_calculated_cell_refuses_pdf_scalar(tmp_path):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, case, tmp_path)
    _add_column_child(out, "Oil samples", "Fe (ppm)",
                      "calculatedColumnFormula", "1+1")
    _clear_cell(out, "Oil samples", "O4")
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, case, tmp_path)

    message = str(exc.value)
    assert "Oil samples" in message
    assert "Fe (ppm)" in message
    assert "calculated" in message.lower()
    assert "cannot be preserved safely" in message
    assert out.read_bytes() == before
    assert _openpyxl_cell(out, "Oil samples", "O4").value is None


def test_existing_calculated_column_cell_survives_non_calculated_fill(tmp_path):
    case = _case()
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, case, tmp_path)
    _set_formula(out, "Oil samples", "O4", "1+1", cached="2")
    _add_column_child(out, "Oil samples", "Fe (ppm)",
                      "calculatedColumnFormula", "1+1")
    _clear_cell(out, "Oil samples", "F4")
    assert read_rows(out, "Oil samples", 3)[1][0]["Producer"] == ""
    book = Book(out)
    xml = book.text(book.sheet_part("Oil samples"))
    prefix = re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1)
    o4_before = _cell_re(prefix, "O4").search(xml).group(0)
    assert f'<{prefix}f>1+1</{prefix}f>' in o4_before

    _merge_case(out, case, tmp_path)

    book = Book(out)
    xml = book.text(book.sheet_part("Oil samples"))
    o4 = _cell_re(prefix, "O4").search(xml).group(0)
    assert o4 == o4_before
    assert read_rows(out, "Oil samples", 3)[1][0]["Producer"]
    assert ("<x:calculatedColumnFormula>1+1</x:calculatedColumnFormula>"
            in _table_text(out, "Oil samples"))


def test_ordinary_table_without_calculated_columns_still_appends_samples(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)

    _merge_case(out, second, tmp_path)

    assert [r["Lab ID"] for r in read_rows(out, "Oil samples", 3)[1]] == [
        "12340001", "12340002"]
    assert _table_ref(out, "Oil samples") == "A3:BB5"


def test_array_formula_anchor_above_derived_header_crossing_region_is_refused(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _insert_row_ordered(
        out, "Machine history",
        lambda p: f'<{p}row r="6"><{p}c r="B6">'
                  f'<{p}f t="array" ref="B6:B8">TRANSPOSE({{1,2,3}})</{p}f>'
                  f'</{p}c></{p}row>')
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, second, tmp_path)

    message = str(exc.value)
    assert "Machine history" in message
    assert "B6" in message and "B6:B8" in message
    assert "cannot be preserved safely" in message
    assert out.read_bytes() == before


def test_shared_formula_range_crossing_derived_header_is_refused(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _insert_row_ordered(
        out, "Machine history",
        lambda p: f'<{p}row r="6"><{p}c r="B6">'
                  f'<{p}f t="shared" ref="B6:B8" si="0">A6+1</{p}f>'
                  f'</{p}c></{p}row>')
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, second, tmp_path)

    message = str(exc.value)
    assert "Machine history" in message
    assert "B6" in message and "B6:B8" in message
    assert "shared" in message.lower()
    assert "cannot be preserved safely" in message
    assert out.read_bytes() == before


def test_dynamic_array_above_derived_header_is_refused_safely(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _insert_row_ordered(
        out, "Machine history",
        lambda p: f'<{p}row r="6"><{p}c r="B6" cm="1">'
                  f'<{p}f t="array" ref="B6:B8">TRANSPOSE({{1,2,3}})</{p}f>'
                  f'</{p}c></{p}row>')
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, second, tmp_path)

    message = str(exc.value)
    assert "Machine history" in message
    assert "B6" in message
    assert ("dynamic" in message.lower() or "spill" in message.lower())
    assert "cannot be preserved safely" in message
    assert out.read_bytes() == before


def test_modified_sample_report_formula_reference_is_refused(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _set_formula(
        out, "Sample report", "B8",
        'IF(\'Oil samples\'!A99="","",\'Oil samples\'!A99)',
        cached="PDF-12340001", t="str")
    before = out.read_bytes()

    with pytest.raises(ValueError) as exc:
        _merge_case(out, second, tmp_path)

    message = str(exc.value)
    assert "Sample report" in message and "B8" in message
    assert "cannot be preserved safely" in message
    assert out.read_bytes() == before


def test_existing_oil_row_gap_keeps_generated_report_formulas_owned(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    third = _case("1234-0003", serial="OA-000003",
                  archive="Archive/1405-08/OA-000003.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _merge_case(out, second, tmp_path)
    _move_row(out, "Oil samples", 5, 6)
    _edit_table(out, "Oil samples", lambda t: t.replace("A3:BB5", "A3:BB6"))
    # The derived report follows the moved source row: every generated row-9
    # formula now points at Oil samples row 6 (a source-row gap).
    book = Book(out)
    part = book.sheet_part("Sample report")
    report_xml = book.text(part)
    report_xml = re.sub(r"('Oil samples'![A-Z]+)5\b", r"\g<1>6", report_xml)
    book.put(part, report_xml)
    book.save()

    _merge_case(out, third, tmp_path)

    oil = read_rows(out, "Oil samples", 3)[1]
    assert [r["Lab ID"] for r in oil] == ["12340001", "12340002", "12340003"]
    book = Book(out)
    xml = book.text(book.sheet_part("Oil samples"))
    prefix = re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1)
    assert _cell_re(prefix, "L4").search(xml)
    assert _cell_re(prefix, "L6").search(xml)
    assert _cell_re(prefix, "L7").search(xml)
    assert _openpyxl_cell(out, "Sample report", "B8").value == (
        '=IF(\'Oil samples\'!A4="","",\'Oil samples\'!A4)')
    assert _openpyxl_cell(out, "Sample report", "B9").value == (
        '=IF(\'Oil samples\'!A6="","",\'Oil samples\'!A6)')
    assert _openpyxl_cell(out, "Sample report", "B10").value == (
        '=IF(\'Oil samples\'!A7="","",\'Oil samples\'!A7)')
    assert _table_ref(out, "Oil samples") == "A3:BB7"
    assert [r["Lab ID"] for r in read_rows(out, "Machine history", 7)[1]] == [
        "12340001", "12340002", "12340003"]


def test_unchanged_workbook_preserves_existing_calc_chain_order(tmp_path):
    from openpyxl import Workbook
    out = tmp_path / "order.xlsx"
    wb = Workbook()
    ws = wb.active
    ws["A1"] = "=B1+1"
    ws["B1"] = "=1+1"
    wb.save(out)
    wb.close()
    chain = ('<x:calcChain xmlns:x="http://schemas.openxmlformats.org/'
             'spreadsheetml/2006/main"><x:c r="B1" i="1" />'
             '<x:c r="A1" i="1" /></x:calcChain>')
    _inject_calc_chain(out, chain)

    book = Book(out)
    book.save()

    book = Book(out)
    assert book.text("xl/calcChain.xml") == chain
    assert book.text("xl/calcChain.xml").index('r="B1"') < (
        book.text("xl/calcChain.xml").index('r="A1"'))
    wb = load_workbook(out, data_only=False)
    try:
        assert wb.active["A1"].value == "=B1+1"
        assert wb.active["B1"].value == "=1+1"
    finally:
        wb.close()


def test_formula_change_removes_calc_chain_without_dangling_refs(tmp_path):
    from openpyxl import Workbook
    out = tmp_path / "changed.xlsx"
    wb = Workbook()
    ws = wb.active
    ws["A1"] = "=B1+1"
    ws["B1"] = "=1+1"
    wb.save(out)
    wb.close()
    _inject_calc_chain(
        out,
        '<x:calcChain xmlns:x="http://schemas.openxmlformats.org/'
        'spreadsheetml/2006/main"><x:c r="B1" i="1" />'
        '<x:c r="A1" i="1" /></x:calcChain>')
    book = Book(out)
    part = book.sheet_part("Sheet")
    xml = book.text(part)
    prefix = re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1)
    assert f"<{prefix}f>B1+1</{prefix}f>" in xml
    xml = xml.replace(f"<{prefix}f>B1+1</{prefix}f>",
                      f"<{prefix}f>B1+2</{prefix}f>", 1)
    xml = xml.replace(
        f"</{prefix}row>",
        f'<{prefix}c r="C1"><{prefix}f>1+2</{prefix}f></{prefix}c>'
        f"</{prefix}row>", 1)
    book.put(part, xml)
    book.save()

    book = Book(out)
    assert "xl/calcChain.xml" not in book.parts
    assert "calcChain" not in book.text("xl/_rels/workbook.xml.rels")
    assert "calcChain" not in book.text("[Content_Types].xml")
    with zipfile.ZipFile(out) as zf:
        assert not any("calcChain" in name for name in zf.namelist())
    wb = load_workbook(out, data_only=False)
    try:
        assert wb.active["A1"].value == "=B1+2"
        assert wb.active["B1"].value == "=1+1"
        assert wb.active["C1"].value == "=1+2"
    finally:
        wb.close()


def test_manual_calc_properties_are_preserved_when_chain_is_removed(tmp_path):
    first = _case("1234-0001", serial="OA-000001",
                  archive="Archive/1405-08/OA-000001.pdf")
    second = _case("1234-0002", serial="OA-000002",
                   archive="Archive/1405-08/OA-000002.pdf")
    out = derive_blank_template(TRACKER, tmp_path / "out.xlsx")
    _merge_case(out, first, tmp_path)
    _set_formula(out, "Oil samples", "K4", "250+250", cached="500")
    book = Book(out)
    workbook_xml = book.text("xl/workbook.xml")
    workbook_xml = workbook_xml.replace(
        '<x:calcPr fullCalcOnLoad="1" />',
        '<x:calcPr calcMode="manual" fullCalcOnLoad="0" />', 1)
    assert 'calcMode="manual"' in workbook_xml
    book.put("xl/workbook.xml", workbook_xml)
    book.save()
    workbook_before = Book(out).text("xl/workbook.xml")
    _inject_calc_chain(
        out,
        '<x:calcChain xmlns:x="http://schemas.openxmlformats.org/'
        'spreadsheetml/2006/main"><x:c r="K4" i="2" /></x:calcChain>')

    _merge_case(out, second, tmp_path)

    book = Book(out)
    assert "xl/calcChain.xml" not in book.parts
    assert book.text("xl/workbook.xml") == workbook_before
    assert 'calcMode="manual"' in book.text("xl/workbook.xml")
    assert _openpyxl_cell(out, "Oil samples", "K4").value == "=250+250"
    load_workbook(out, read_only=True).close()
