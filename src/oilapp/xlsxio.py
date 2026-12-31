"""Edit single sheets of an .xlsx at the zip/XML level.

openpyxl is never used to save the tracker: it can drop charts and metadata.
Only the parts changed here are rewritten; all others are copied byte for byte.
Works with or without the "x:" prefix (Excel drops it when it re-saves).
"""
import math
import os
import posixpath
import re
import tempfile
import zipfile
from html import escape, unescape
from pathlib import Path
from xml.etree import ElementTree

from openpyxl.utils import column_index_from_string, get_column_letter

from .safeio import replace_durably
from .archive_guard import checked_archive, checked_workbook


class Formula(str):
    """A cell formula, without the leading "="."""


# XML 1.0 Char production: tab, LF, CR, BMP outside surrogate/noncharacter
# endpoints, and supplementary code points. Reject instead of stripping data.
_INVALID_XML_CHAR = re.compile(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_EXCEL_TEXT_LIMIT = 32767
_EXCEL_NUMBER_MAX = 9.99999999999999e307


def _cell_text(value, location, *, literal):
    text = str(value)
    bad = _INVALID_XML_CHAR.search(text)
    if bad:
        raise ValueError(f"{location}: invalid XML character U+{ord(bad.group()):04X}")
    # Excel's text storage uses UTF-16. Count code units, not Python code
    # points, to avoid exceeding the limit when supplementary text is present.
    if literal and len(text.encode("utf-16-le")) // 2 > _EXCEL_TEXT_LIMIT:
        raise ValueError(f"{location}: cell text exceeds {_EXCEL_TEXT_LIMIT} UTF-16 code units")
    # XML normalizes literal CR to LF; a character reference preserves it.
    return escape(text, quote=False).replace("\r", "&#13;")


def _numeric_cell_text(value, location):
    try:
        finite = math.isfinite(value)
    except OverflowError as exc:
        raise ValueError(f"{location}: numeric value outside Excel's supported range") from exc
    if not finite:
        raise ValueError(f"{location}: numeric cell value must be finite")
    if abs(value) > _EXCEL_NUMBER_MAX:
        raise ValueError(f"{location}: numeric value outside Excel's supported range")
    return str(value)


class ExistingFormula:
    """A formula cell already in the workbook, kept with its raw XML.

    It is always occupied for merge purposes, independent of whether it has a
    cached result. `cached` is for comparison/display only; writing reuses
    `raw_xml` untouched, preserving the expression, cached value, type and
    formula attributes. A formula-controlled cell that has no own <f> element
    (for example a non-anchor cell inside an array/shared formula range) is
    represented the same way, with `raw_xml` either the original cell XML or
    None when the cell is absent from the sheet XML.
    """

    def __init__(self, raw_xml, cached=None, expression="", *, formula_type=None,
                 formula_ref=None, formula_attrs=None, cell_attrs=None,
                 source_range=None):
        self.raw_xml = raw_xml
        self.cached = cached
        self.expression = expression
        self.formula_type = formula_type
        self.formula_ref = formula_ref
        self.formula_attrs = formula_attrs or {}
        self.cell_attrs = cell_attrs or {}
        self.source_range = source_range

    def __bool__(self):
        return True

    def __str__(self):
        return "" if self.cached is None else str(self.cached)

    def __repr__(self):
        return (f"ExistingFormula({self.expression!r}, cached={self.cached!r}, "
                f"type={self.formula_type!r})")


class SheetRow(dict):
    """A sheet row read with the raw XML needed for a surgical merge rewrite."""

    def __init__(self, values, *, raw_xml, raw_cells, row_number):
        super().__init__(values)
        self.raw_xml = raw_xml
        self.raw_cells = raw_cells  # header -> original <c>...</c>
        self.row_number = row_number
        self.updated = set()  # headers the import legitimately filled


def _attrs(tag):
    return {k: unescape(v) for k, v in re.findall(r'([\w:]+)="([^"]*)"', tag)}


def _formula_element(content, prefix):
    """(attributes, expression) for the first <f> element in a cell, or None."""
    m = re.search(rf'<{prefix}f\b([^>]*?)(?:/>|>(.*?)</{prefix}f>)', content, re.S)
    if not m:
        return None
    attrs = _attrs(m.group(1))
    expression = unescape(m.group(2)) if m.group(2) is not None else ""
    return attrs, expression


_CELL_REF_RE = re.compile(r"^\$?([A-Z]{1,3})\$?([1-9]\d*)$")


def _parse_range_ref(ref):
    """Parse a local A1 or A1:B2 reference into (c1, r1, c2, r2), or None."""
    if not isinstance(ref, str):
        return None
    parts = ref.strip().split(":")
    if len(parts) not in (1, 2):
        return None
    m1 = _CELL_REF_RE.match(parts[0])
    if not m1:
        return None
    c1 = column_index_from_string(m1.group(1))
    r1 = int(m1.group(2))
    if len(parts) == 1:
        c2, r2 = c1, r1
    else:
        m2 = _CELL_REF_RE.match(parts[1])
        if not m2:
            return None
        c2 = column_index_from_string(m2.group(1))
        r2 = int(m2.group(2))
    return min(c1, c2), min(r1, r2), max(c1, c2), max(r1, r2)


def _cell_display(attrs, inner, shared):
    t = attrs.get("t")
    if t == "inlineStr":
        return "".join(unescape(x) for x in
                       re.findall(r"<(?:[\w]+:)?t\b[^>]*>([^<]*)<", inner))
    vm = re.search(r"<(?:[\w]+:)?v\b[^>]*>(.*?)</(?:[\w]+:)?v>", inner, re.S)
    if vm is None:
        return ""
    raw = unescape(vm.group(1))
    if t == "s":
        try:
            return shared[int(raw)]
        except (ValueError, IndexError):
            return raw
    if t == "b":
        return raw in ("1", "true", "TRUE")
    if t in ("str", "e"):
        return raw
    if t in (None, "n"):
        if re.fullmatch(r"-?(0|[1-9]\d*)", raw):
            return int(raw)
        if re.fullmatch(r"-?(0|[1-9]\d*)(\.\d+)?([eE][+-]?\d+)?", raw):
            return float(raw)
    return raw


def _parse_cells(inner, prefix, shared):
    cells = []
    next_col = 1
    for m in re.finditer(rf'<{prefix}c\b([^>]*?)(?:/>|>(.*?)</{prefix}c>)', inner, re.S):
        attrs = _attrs(m.group(1))
        ref = attrs.get("r")
        if ref:
            col = column_index_from_string(re.match(r"[A-Z]+", ref).group(0))
        else:
            col = next_col
        next_col = col + 1
        raw = m.group(0)
        content = m.group(2) or ""
        formula = _formula_element(content, prefix)
        if formula is not None:
            f_attrs, expression = formula
            has_cache = bool(re.search(rf"<{prefix}v\b", content))
            cached = _cell_display(attrs, content, shared) if has_cache else None
            value = ExistingFormula(
                raw, cached=cached, expression=expression,
                formula_type=f_attrs.get("t") or "normal",
                formula_ref=f_attrs.get("ref"), formula_attrs=f_attrs,
                cell_attrs=attrs)
        else:
            value = _cell_display(attrs, content, shared)
        cells.append((col, attrs, raw, value))
    return cells


def _formula_state_from_xml(xml):
    """Tuple of (cell ref, raw <f> element) for cells with their own formula."""
    if not xml:
        return ()
    pm = re.search(r"<((?:\w+:)?)worksheet\b", xml)
    if not pm:
        return ()
    prefix = pm.group(1)
    out = []
    for rm in re.finditer(
            rf'<{prefix}row\b([^>]*?)(?:/>|>(.*?)</{prefix}row>)', xml, re.S):
        row_attrs = _attrs(rm.group(1))
        if "r" not in row_attrs:
            continue
        rnum = int(row_attrs["r"])
        inner = rm.group(2) or ""
        next_col = 1
        for cm in re.finditer(
                rf'<{prefix}c\b([^>]*?)(?:/>|>(.*?)</{prefix}c>)', inner, re.S):
            cattrs = _attrs(cm.group(1))
            ref = cattrs.get("r")
            if ref:
                col = column_index_from_string(re.match(r"[A-Z]+", ref).group(0))
            else:
                col = next_col
                ref = f"{get_column_letter(col)}{rnum}"
            next_col = col + 1
            content = cm.group(2) or ""
            fm = re.search(
                rf'<{prefix}f\b[^>]*?(?:/>|>.*?</{prefix}f>)', content, re.S)
            if fm:
                out.append((ref, fm.group(0)))
    return tuple(out)


class Book:
    def __init__(self, path):
        self.path = Path(path)
        with checked_archive(self.path) as (_, zf):
            self.infos = zf.infolist()
            self.parts = {i.filename: zf.read(i.filename) for i in self.infos}
        self.changed = set()
        self.protected_ranges = {}
        self._initial_parts = dict(self.parts)
        self._initial_worksheets = self._worksheets()

    def text(self, part):
        return self.parts[part].decode("utf-8-sig")

    def put(self, part, text):
        self.parts[part] = text.encode("utf-8")
        self.changed.add(part)

    def _rels(self, part):
        rels = posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")
        if rels not in self.parts:
            return {}
        out = {}
        for tag in re.findall(r"<(?:\w+:)?Relationship\b[^>]*>", self.text(rels)):
            a = _attrs(tag)
            target = a["Target"]
            out[a["Id"]] = target.lstrip("/") if target.startswith("/") else \
                posixpath.normpath(posixpath.join(posixpath.dirname(part), target))
        return out

    def _worksheets(self):
        rels = self._rels("xl/workbook.xml")
        out = []
        for tag in re.findall(r"<(?:\w+:)?sheet\b[^>]*>", self.text("xl/workbook.xml")):
            a = _attrs(tag)
            if "r:id" not in a or a["r:id"] not in rels:
                continue
            out.append((a.get("name", ""), a.get("sheetId"), rels[a["r:id"]]))
        return out

    def sheet_part(self, name):
        for sheet_name, _sid, part in self._worksheets():
            if sheet_name == name:
                return part
        raise ValueError(f"{self.path.name}: sheet {name!r} is missing")

    def table_part(self, name):
        for target in self._rels(self.sheet_part(name)).values():
            if "/tables/" in target:
                return target
        raise ValueError(f"{self.path.name}: sheet {name!r} has no table")

    def table_range(self, name):
        text = self.text(self.table_part(name))
        m = re.search(r'<((?:\w+:)?)table\b([^>]*)>', text)
        if not m:
            return None
        ref = _attrs(m.group(2)).get("ref")
        return _parse_range_ref(ref) if ref else None

    def _shared_strings(self):
        shared = []
        if "xl/sharedStrings.xml" in self.parts:
            for si in re.findall(r"<(?:\w+:)?si\b[^>]*>(.*?)</(?:\w+:)?si>",
                                 self.text("xl/sharedStrings.xml"), re.S):
                shared.append(unescape("".join(re.findall(r"<(?:\w+:)?t\b[^>]*>([^<]*)<", si))))
        return shared

    def _analyze_formula_structures(self, row_cells, prefix, name):
        """Validate formula types/ranges and return protected range records."""
        file_label = self.path.name

        def fail(message):
            raise ValueError(f"{file_label}: {message} cannot be preserved safely "
                             "by the merge writer")

        formulas = []
        for rnum in sorted(row_cells):
            for col in sorted(row_cells[rnum]):
                attrs, craw, value = row_cells[rnum][col]
                if isinstance(value, ExistingFormula) and value.formula_type is not None:
                    formulas.append((rnum, col, attrs, craw, value))
        by_cell = {(r, c): (attrs, value) for r, c, attrs, _raw, value in formulas}
        shared_masters = {}
        shared_children = []
        protections = []

        for rnum, col, attrs, _craw, value in formulas:
            ref = attrs.get("r") or f"{get_column_letter(col)}{rnum}"
            ftype = value.formula_type
            f_attrs = value.formula_attrs or {}
            cm = attrs.get("cm")
            if ftype in (None, "normal"):
                if cm:
                    fail(f"unsupported cell metadata/dynamic-array attribute cm on formula "
                         f"in sheet {name!r} cell {ref}")
                if f_attrs.get("ref"):
                    fail(f"unsupported formula range on normal formula in sheet {name!r} "
                         f"cell {ref} (ref={f_attrs.get('ref')!r})")
            elif ftype == "array":
                range_ref = f_attrs.get("ref") or ref
                box = _parse_range_ref(range_ref)
                if box is None:
                    fail(f"unsupported array formula range {range_ref!r} in sheet {name!r} "
                         f"cell {ref}")
                if (rnum, col) != (box[1], box[0]):
                    fail(f"array formula anchor in sheet {name!r} cell {ref} does not "
                         f"match top-left of range {range_ref}")
                if (cm or f_attrs.get("cm") or f_attrs.get("aca")
                        or f_attrs.get("ca")):
                    fail(f"unsupported dynamic-array/spill array formula in sheet "
                         f"{name!r} cell {ref} (range {range_ref})")
                single = box[0] == box[2] and box[1] == box[3]
                if not single:
                    protections.append({
                        "box": box, "kind": "array", "anchor_cell": (rnum, col),
                        "anchor_ref": ref, "range_ref": range_ref, "si": None,
                    })
            elif ftype == "shared":
                si = f_attrs.get("si")
                if si is None:
                    fail(f"unsupported shared formula without si in sheet {name!r} "
                         f"cell {ref}")
                if cm:
                    fail(f"unsupported cell metadata/dynamic-array attribute cm on shared "
                         f"formula in sheet {name!r} cell {ref}")
                if f_attrs.get("ref"):
                    range_ref = f_attrs["ref"]
                    box = _parse_range_ref(range_ref)
                    if box is None:
                        fail(f"unsupported shared formula range {range_ref!r} in sheet "
                             f"{name!r} cell {ref}")
                    if (rnum, col) != (box[1], box[0]):
                        fail(f"shared formula anchor in sheet {name!r} cell {ref} does not "
                             f"match top-left of range {range_ref}")
                    if str(si) in shared_masters:
                        fail(f"duplicate shared formula master si={si!r} in sheet {name!r} "
                             f"cell {ref}")
                    shared_masters[str(si)] = (rnum, col, box, ref, range_ref)
                    protections.append({
                        "box": box, "kind": "shared", "anchor_cell": (rnum, col),
                        "anchor_ref": ref, "range_ref": range_ref, "si": str(si),
                    })
                else:
                    shared_children.append((str(si), rnum, col, ref))
            elif ftype == "dataTable":
                range_ref = f_attrs.get("ref") or ref
                fail(f"unsupported dataTable formula in sheet {name!r} cell {ref} "
                     f"(range {range_ref})")
            else:
                fail(f"unsupported formula type {ftype!r} in sheet {name!r} cell {ref}")

        for si, rnum, col, ref in shared_children:
            master = shared_masters.get(si)
            if master is None:
                fail(f"unsupported shared formula in sheet {name!r} cell {ref} "
                     f"(si={si!r}) has no master definition")
            box = master[2]
            if not (box[0] <= col <= box[2] and box[1] <= rnum <= box[3]):
                fail(f"shared formula in sheet {name!r} cell {ref} (si={si!r}) lies "
                     f"outside master range {master[4]}")

        for prot in protections:
            box = prot["box"]
            for (r, c), (attrs, value) in by_cell.items():
                if not (box[0] <= c <= box[2] and box[1] <= r <= box[3]):
                    continue
                if (r, c) == prot["anchor_cell"]:
                    continue
                cell_ref = attrs.get("r") or f"{get_column_letter(c)}{r}"
                if prot["kind"] == "array":
                    fail(f"conflicting formula in sheet {name!r} cell {cell_ref} inside "
                         f"array formula range {prot['range_ref']} anchored at "
                         f"{prot['anchor_ref']}")
                if not (value.formula_type == "shared"
                        and str((value.formula_attrs or {}).get("si")) == prot["si"]
                        and not (value.formula_attrs or {}).get("ref")):
                    fail(f"conflicting formula in sheet {name!r} cell {cell_ref} inside "
                         f"shared formula range {prot['range_ref']} anchored at "
                         f"{prot['anchor_ref']}")
        return protections

    def formula_cells(self, name):
        """All cells with their own <f> element as (row, col, ref, ExistingFormula)."""
        xml = self.text(self.sheet_part(name))
        prefix = re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1)
        shared = self._shared_strings()
        out = []
        for m in re.finditer(rf'<{prefix}row\b([^>]*?)(?:/>|>(.*?)</{prefix}row>)', xml, re.S):
            row_attrs = _attrs(m.group(1))
            if "r" not in row_attrs:
                continue
            rnum = int(row_attrs["r"])
            inner = m.group(2) or ""
            for col, attrs, _raw, value in _parse_cells(inner, prefix, shared):
                if isinstance(value, ExistingFormula):
                    ref = attrs.get("r") or f"{get_column_letter(col)}{rnum}"
                    out.append((rnum, col, ref, value))
        return out

    def formula_structures(self, name):
        """Validated formula cells and multi-cell controlled ranges in `name`.

        Uses the same formula-structure validation as table merges: unsupported
        array/shared/dataTable/dynamic structures raise ValueError with sheet,
        cell/range details, and the standard refusal wording. Returns
        (formulas, protections), where formulas are
        (row, col, cell_attrs, ExistingFormula) and protections are the range
        records from `_analyze_formula_structures`.
        """
        xml = self.text(self.sheet_part(name))
        prefix = re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1)
        shared = self._shared_strings()
        row_cells = {}
        for m in re.finditer(
                rf'<{prefix}row\b([^>]*?)(?:/>|>(.*?)</{prefix}row>)', xml, re.S):
            row_attrs = _attrs(m.group(1))
            if "r" not in row_attrs:
                continue
            rnum = int(row_attrs["r"])
            cells = {}
            for col, attrs, craw, value in _parse_cells(
                    m.group(2) or "", prefix, shared):
                cells[col] = (attrs, craw, value)
            row_cells[rnum] = cells
        protections = self._analyze_formula_structures(row_cells, prefix, name)
        formulas = []
        for rnum in sorted(row_cells):
            for col in sorted(row_cells[rnum]):
                attrs, _craw, value = row_cells[rnum][col]
                if isinstance(value, ExistingFormula):
                    formulas.append((rnum, col, attrs, value))
        return formulas, protections

    def read_table(self, name, header_row, *, identifier_headers=()):
        """Read a sheet table with raw row/cell XML metadata.

        Values are display/cached values (formula cells become ExistingFormula
        placeholders carrying their cached result); raw XML lets set_table keep
        untouched cells byte-exact while replacing only updated cells. Formula
        cells controlled by array/shared ranges are represented as occupied too,
        even when they have no own <f> or cached value.
        """
        xml = self.text(self.sheet_part(name))
        prefix = re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1)
        shared = self._shared_strings()
        parsed_rows = []
        for m in re.finditer(rf'<{prefix}row\b([^>]*?)(?:/>|>(.*?)</{prefix}row>)', xml, re.S):
            a = _attrs(m.group(1))
            if "r" not in a:
                continue
            parsed_rows.append((int(a["r"]), m.group(0), m.group(2) or ""))

        row_cells = {}
        for rnum, _raw, inner in parsed_rows:
            cells = {}
            for col, attrs, craw, value in _parse_cells(inner, prefix, shared):
                cells[col] = (attrs, craw, value)
            row_cells[rnum] = cells

        self.protected_ranges[name] = []
        if header_row not in row_cells:
            return [], []
        header_cells = row_cells[header_row]
        for col, (attrs, _craw, value) in sorted(header_cells.items()):
            if isinstance(value, ExistingFormula):
                ref = attrs.get("r") or f"{get_column_letter(col)}{header_row}"
                raise ValueError(
                    f"{self.path.name}: formula in header cell {name!r}!{ref} cannot "
                    "be preserved safely by the merge writer")
        header_cols = [(col, str(value))
                       for col, (_attrs_, _craw, value) in sorted(header_cells.items())
                       if value not in (None, "")]
        if not header_cols:
            return [], []
        headers = [h for _col, h in header_cols]
        mapped_cols = {col for col, _h in header_cols}

        protections = self._analyze_formula_structures(row_cells, prefix, name)
        protected_cells = {}
        protected_ranges = []
        for prot in protections:
            c1, r1, c2, r2 = prot["box"]
            range_ref = prot["range_ref"]
            if r2 < header_row:
                continue
            if r1 <= header_row:
                raise ValueError(
                    f"{self.path.name}: {prot['kind']} formula range {range_ref} in sheet "
                    f"{name!r} (anchor {prot['anchor_ref']}) crosses the header row and "
                    "cannot be preserved safely by the merge writer")
            missing_cols = sorted(set(range(c1, c2 + 1)) - mapped_cols)
            if missing_cols:
                raise ValueError(
                    f"{self.path.name}: {prot['kind']} formula range {range_ref} in sheet "
                    f"{name!r} (anchor {prot['anchor_ref']}) includes columns outside the "
                    "table schema and cannot be preserved safely by the merge writer")
            missing_rows = sorted(set(range(r1, r2 + 1)) - set(row_cells))
            if missing_rows:
                raise ValueError(
                    f"{self.path.name}: {prot['kind']} formula range {range_ref} in sheet "
                    f"{name!r} (anchor {prot['anchor_ref']}) includes row {missing_rows[0]} "
                    "that is not present in the sheet and cannot be preserved safely by "
                    "the merge writer")
            protected_ranges.append((c1, r1, c2, r2, prot["kind"],
                                     prot["anchor_ref"], range_ref))
            for rr in range(r1, r2 + 1):
                for cc in range(c1, c2 + 1):
                    protected_cells[(rr, cc)] = (prot["kind"], range_ref)
        self.protected_ranges[name] = protected_ranges

        rows = []
        for rnum, raw, inner in parsed_rows:
            if rnum <= header_row:
                continue
            cells = row_cells[rnum]
            values = {}
            raw_cells = {}
            for col, header in header_cols:
                if col in cells:
                    _attrs_, craw, value = cells[col]
                    raw_cells[header] = craw
                    if (rnum, col) in protected_cells and not isinstance(value, ExistingFormula):
                        kind, range_ref = protected_cells[(rnum, col)]
                        value = ExistingFormula(
                            craw, cached=(value if value != "" else None), expression="",
                            source_range=f"{kind} {range_ref}")
                    values[header] = value
                elif (rnum, col) in protected_cells:
                    kind, range_ref = protected_cells[(rnum, col)]
                    values[header] = ExistingFormula(
                        None, cached=None, expression="",
                        source_range=f"{kind} {range_ref}")
                else:
                    values[header] = ""
            if any(v != "" for v in values.values()):
                rows.append(SheetRow(values, raw_xml=raw, raw_cells=raw_cells,
                                     row_number=rnum))
            elif re.search(rf"<{prefix}f\b", inner):
                refs = []
                for col, (attrs, _craw, value) in sorted(cells.items()):
                    if isinstance(value, ExistingFormula):
                        ref = attrs.get("r") or f"{get_column_letter(col)}{rnum}"
                        kind = value.formula_type or "normal"
                        range_ref = (value.formula_attrs or {}).get("ref")
                        detail = f"{ref} ({kind}" + (
                            f" {range_ref})" if range_ref else ")")
                        refs.append(detail)
                raise ValueError(
                    f"{self.path.name}: formula in row {rnum} of sheet {name!r} "
                    f"at {', '.join(refs) or 'unknown cell'} is outside the table data "
                    "and cannot be preserved safely by the merge writer")

        for row in rows:
            for header in identifier_headers:
                value = row.get(header, "")
                if isinstance(value, ExistingFormula):
                    col = next(c for c, h in header_cols if h == header)
                    ref = f"{get_column_letter(col)}{row.row_number}"
                    raise ValueError(
                        f"{self.path.name}: formula-backed identifier in sheet {name!r} "
                        f"cell {ref} ({header!r}) is not supported; sample identity cannot "
                        "be determined reliably, so the merge cannot be preserved safely")
        return headers, rows

    def layout(self, name, header_row):
        """{header text: (column number, header style, data style, width)}."""
        xml = self.text(self.sheet_part(name))
        shared = self._shared_strings()
        cells = {}
        for r in (header_row, header_row + 1):
            row = re.search(rf'<(?:\w+:)?row\b[^>]*\br="{r}"[^>]*?(?<!/)>(.*?)</(?:\w+:)?row>', xml, re.S)
            cells[r] = {}
            for m in re.finditer(r"<(?:\w+:)?c\b([^>]*?)(?:/>|>(.*?)</(?:\w+:)?c>)", row.group(1) if row else "", re.S):
                a = _attrs(m.group(1))
                col = column_index_from_string(re.match(r"[A-Z]+", a["r"]).group(0))
                inner = m.group(2) or ""
                value = "".join(re.findall(r"<(?:\w+:)?(?:v|t)\b[^>]*>([^<]*)<", inner))
                if a.get("t") == "s" and value:
                    value = shared[int(value)]
                cells[r][col] = (a.get("s"), unescape(value))
        widths = {}
        for tag in re.findall(r"<(?:\w+:)?col\b[^>]*>", xml):
            a = _attrs(tag)
            for col in range(int(a["min"]), min(int(a["max"]), 200) + 1):
                widths[col] = a.get("width")
        return {
            value: (col, style, cells[header_row + 1].get(col, (None, ""))[0], widths.get(col))
            for col, (style, value) in cells[header_row].items() if value
        }

    def _prepare_table(self, name, header_row, headers, first_col):
        part = self.sheet_part(name)
        table = self.table_part(name)
        text = self.text(table)
        m = re.search(r'<((?:\w+:)?)table\b([^>]*)>', text)
        if not m:
            raise ValueError(
                f"{self.path.name}: table definition for sheet {name!r} is missing or "
                "unsupported and cannot be preserved safely")
        tp = m.group(1)
        table_attrs = _attrs(m.group(2))
        old_ref = table_attrs.get("ref")
        box = _parse_range_ref(old_ref) if old_ref else None
        if box is None:
            raise ValueError(
                f"{self.path.name}: table for sheet {name!r} has invalid range "
                f"{old_ref!r} and cannot be preserved safely")
        if (box[1] != header_row or box[0] != first_col
                or box[2] != first_col + len(headers) - 1):
            raise ValueError(
                f"{self.path.name}: table schema/range {old_ref!r} for sheet {name!r} "
                "does not match the expected header layout and cannot be preserved safely")
        header_count = table_attrs.get("headerRowCount", "1")
        if str(header_count) != "1":
            raise ValueError(
                f"{self.path.name}: table for sheet {name!r} has unsupported "
                f"headerRowCount={header_count!r} and cannot be preserved safely")
        totals_count = str(table_attrs.get("totalsRowCount", "0"))
        totals_shown = str(table_attrs.get("totalsRowShown", "0")).lower()
        if totals_count not in ("0", "") or totals_shown in ("1", "true"):
            raise ValueError(
                f"{self.path.name}: table for sheet {name!r} has an active totals row "
                "whose totalsRowFormula cannot be preserved safely by the merge writer")
        cm = re.search(rf'<{tp}tableColumns\b([^>]*?)(?:/>|>(.*?)</{tp}tableColumns>)',
                       text, re.S)
        if not cm:
            raise ValueError(
                f"{self.path.name}: table for sheet {name!r} is missing tableColumns "
                "metadata and cannot be preserved safely")
        col_attrs = _attrs(cm.group(1))
        inner = cm.group(2) or ""
        if re.sub(rf'<{tp}tableColumn\b[^>]*?(?:/>|>.*?</{tp}tableColumn>)', "",
                  inner, flags=re.S).strip():
            raise ValueError(
                f"{self.path.name}: table for sheet {name!r} has unsupported "
                "tableColumns content and cannot be preserved safely")
        cols = [(_attrs(c.group(1)), c.group(0), c.group(2) or "")
                for c in re.finditer(
                    rf'<{tp}tableColumn\b([^>]*?)(?:/>|>(.*?)</{tp}tableColumn>)',
                    inner, re.S)]
        count_attr = col_attrs.get("count")
        if count_attr is not None:
            try:
                count_ok = int(count_attr) == len(headers)
            except ValueError:
                count_ok = False
            if not count_ok:
                raise ValueError(
                    f"{self.path.name}: table for sheet {name!r} has tableColumns "
                    f"count={count_attr!r} inconsistent with the expected headers and "
                    "cannot be preserved safely")
        if len(cols) != len(headers):
            raise ValueError(
                f"{self.path.name}: table for sheet {name!r} has {len(cols)} columns "
                f"but {len(headers)} headers were expected and cannot be preserved safely")
        calculated_columns = []
        for i, (cattrs, _craw, cinner) in enumerate(cols, 1):
            cname = cattrs.get("name")
            if cname != headers[i - 1]:
                raise ValueError(
                    f"{self.path.name}: table column {i} name {cname!r} in sheet {name!r} "
                    f"does not match expected header {headers[i - 1]!r} and cannot be "
                    "preserved safely")
            if re.search(r'<(?:\w+:)?calculatedColumnFormula\b', cinner):
                calculated_columns.append((headers[i - 1], cname))
        for af in re.finditer(rf'<{tp}autoFilter\b[^>]*>', text):
            if not re.search(r'\bref="[^"]*"', af.group(0)):
                raise ValueError(
                    f"{self.path.name}: table autoFilter for sheet {name!r} has no ref "
                    "range and cannot be preserved safely")
        return {"part": part, "table": table, "text": text, "prefix": tp,
                "old_ref": old_ref, "attrs": table_attrs,
                "calculated_columns": calculated_columns}

    def set_table(self, name, header_row, headers, rows, *, first_col=1, styles=None, cf=(),
                  preserved=None):
        """Replace the header row and every row below it with `rows` (one list of
        values per row, in header order). styles: {header: (header style, data
        style, width)}. cf: [(header, [(formula using {c} for the column, dxf)])].
        preserved: optional SheetRow entries aligned with rows; untouched cells
        keep their original raw XML and only `SheetRow.updated` cells are rewritten.
        A table needs at least one data row, so an empty one keeps a blank row.
        Existing table column definitions and metadata are kept byte-exact when the
        schema matches; only the table and autoFilter ranges are updated."""
        table_info = self._prepare_table(name, header_row, headers, first_col)
        part = table_info["part"]
        table = table_info["table"]
        xml = self.text(part)
        prefix = re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1)
        styles = styles or {}
        rows = list(rows) if rows else [[""] * len(headers)]
        preserved = list(preserved) if preserved else []
        letters = [get_column_letter(first_col + i) for i in range(len(headers))]
        first_data = header_row + 1

        planned = []
        next_row = first_data
        for i, _values in enumerate(rows):
            pres = preserved[i] if i < len(preserved) else None
            if pres is not None:
                row_number = pres.row_number
                next_row = max(next_row, row_number + 1)
            else:
                row_number = next_row
                next_row += 1
            planned.append((pres, row_number))
        for pres, row_number in planned:
            if pres is not None:
                continue
            for _c1, r1, _c2, r2, kind, anchor, range_ref in self.protected_ranges.get(name, ()):
                if r1 <= row_number <= r2:
                    raise ValueError(
                        f"{self.path.name}: appending row {row_number} to sheet {name!r} "
                        f"would overlap {kind} formula range {range_ref} (anchor {anchor}) "
                        "and cannot be preserved safely")

        calculated = table_info.get("calculated_columns") or []
        if calculated:
            calc_names = {h for h, _cname in calculated}
            appended = [row_number for pres, row_number in planned if pres is None]
            if appended:
                names = ", ".join(repr(h) for h, _cname in calculated)
                raise ValueError(
                    f"{self.path.name}: calculated table column(s) {names} in sheet "
                    f"{name!r} cannot receive appended rows or PDF scalar values and "
                    "cannot be preserved safely by the merge writer (the "
                    "calculatedColumnFormula cannot be propagated)")
            for pres, row_number in planned:
                if pres is None:
                    continue
                overlap = sorted(set(pres.updated) & calc_names)
                if overlap:
                    col_index = headers.index(overlap[0]) + first_col
                    ref = f"{get_column_letter(col_index)}{row_number}"
                    raise ValueError(
                        f"{self.path.name}: merge would write cell {ref} in calculated "
                        f"table column {overlap[0]!r} of sheet {name!r} and cannot be "
                        "preserved safely by the merge writer (the "
                        "calculatedColumnFormula would be overwritten)")

        def cell(ref, value, style):
            s = f' s="{style}"' if style is not None else ""
            if value is None or value == "":
                return f'<{prefix}c r="{ref}"{s} />'
            location = f"{self.path.name}: sheet {name!r} cell {ref}"
            if isinstance(value, Formula):
                text = _cell_text(value, location, literal=False)
                return f'<{prefix}c r="{ref}"{s}><{prefix}f>{text}</{prefix}f></{prefix}c>'
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                text = _numeric_cell_text(value, location)
                return f'<{prefix}c r="{ref}"{s} t="n"><{prefix}v>{text}</{prefix}v></{prefix}c>'
            text = _cell_text(value, location, literal=True)
            return f'<{prefix}c r="{ref}"{s} t="str"><{prefix}v>{text}</{prefix}v></{prefix}c>'

        def row_xml(number, values, style_index):
            cells = "".join(cell(f"{letters[i]}{number}", v, styles.get(headers[i], (None, None, None))[style_index])
                            for i, v in enumerate(values))
            return f'<{prefix}row r="{number}">{cells}</{prefix}row>'

        def updated_row_xml(pres, values):
            out = pres.raw_xml
            updated_cols = []
            for header in pres.updated:
                if header in headers:
                    updated_cols.append((first_col + headers.index(header), header))
            for col, header in sorted(updated_cols):
                idx = col - first_col
                old = pres.raw_cells.get(header)
                if old is not None:
                    style = _attrs(old.split(">", 1)[0]).get("s")
                else:
                    style = styles.get(header, (None, None, None))[1]
                ref = f"{get_column_letter(col)}{pres.row_number}"
                new_cell = cell(ref, values[idx], style)
                if old is not None and old in out:
                    out = out.replace(old, new_cell, 1)
                    continue
                close = f"</{prefix}row>"
                if close not in out:
                    out = re.sub(rf'<{prefix}row\b([^>]*?)/>',
                                 lambda m: f'<{prefix}row{m.group(1)}>{new_cell}</{prefix}row>',
                                 out, count=1)
                    continue
                insert_at = out.index(close)
                for m in re.finditer(rf'<{prefix}c\b([^>]*?)(?:/>|>.*?</{prefix}c>)', out, re.S):
                    ref_attr = _attrs(m.group(1)).get("r", "")
                    letters = re.match(r"[A-Z]+", ref_attr)
                    if letters and column_index_from_string(letters.group(0)) > col:
                        insert_at = m.start()
                        break
                out = out[:insert_at] + new_cell + out[insert_at:]
            return out

        # Keep the title rows above the header; drop everything from the header down.
        def keep(match):
            return match.group(0) if int(match.group(1)) < header_row else ""

        xml = re.sub(rf'<{prefix}row\b[^>]*?\br="(\d+)"[^>]*?(?:/>|>.*?</{prefix}row>)', keep, xml, flags=re.S)
        data_rows = []
        for i, values in enumerate(rows):
            pres, row_number = planned[i]
            if pres is not None:
                data_rows.append(updated_row_xml(pres, values) if pres.updated else pres.raw_xml)
            else:
                data_rows.append(row_xml(row_number, values, 1))
        last_row = max(row_number for _pres, row_number in planned)
        body = row_xml(header_row, headers, 0) + "".join(data_rows)
        if f"</{prefix}sheetData>" not in xml:
            xml = re.sub(rf"<{prefix}sheetData\s*/>", f"<{prefix}sheetData></{prefix}sheetData>", xml)
        xml = xml.replace(f"</{prefix}sheetData>", body + f"</{prefix}sheetData>")

        cols = {}
        for tag in re.findall(rf"<{prefix}col\b[^>]*>", xml):
            a = _attrs(tag)
            for c in range(int(a["min"]), min(int(a["max"]), 200) + 1):
                if c < first_col:
                    cols[c] = a.get("width")
        for i, h in enumerate(headers):
            cols[first_col + i] = styles.get(h, (None, None, None))[2] or "18"
        cols_xml = f"<{prefix}cols>" + "".join(
            f'<{prefix}col min="{c}" max="{c}" width="{w or 18}" customWidth="1" />' for c, w in sorted(cols.items())
        ) + f"</{prefix}cols>"
        xml = re.sub(rf"<{prefix}cols>.*?</{prefix}cols>", lambda _: cols_xml, xml, count=1, flags=re.S)
        xml = re.sub(rf'<{prefix}dimension\b[^>]*/>', "", xml)

        if cf:
            blocks, priority = "", 1
            for header, rules in cf:
                c = letters[headers.index(header)]
                blocks += f'<{prefix}conditionalFormatting sqref="{c}{first_data}:{c}{max(last_row, 5000)}">'
                for formula, dxf in rules:
                    text = escape(formula.format(c=f"{c}{first_data}"), quote=False)
                    blocks += (f'<{prefix}cfRule type="expression" dxfId="{dxf}" priority="{priority}">'
                               f"<{prefix}formula>{text}</{prefix}formula></{prefix}cfRule>")
                    priority += 1
                blocks += f"</{prefix}conditionalFormatting>"
            xml = re.sub(rf"<{prefix}conditionalFormatting\b.*?</{prefix}conditionalFormatting>", "", xml, flags=re.S)
            end = xml.index(f"</{prefix}sheetData>") + len(f"</{prefix}sheetData>")
            auto = re.match(rf"\s*<{prefix}autoFilter\b[^>]*?(?:/>|>.*?</{prefix}autoFilter>)", xml[end:], re.S)
            end += auto.end() if auto else 0
            xml = xml[:end] + blocks + xml[end:]
        self.put(part, xml)

        t = table_info["text"]
        tp = table_info["prefix"]
        ref = f"{letters[0]}{header_row}:{letters[-1]}{last_row}"
        t = re.sub(rf'(<{tp}table\b[^>]*?\bref=")[^"]*(")',
                   lambda m: m.group(1) + ref + m.group(2), t, count=1)
        t = re.sub(rf'(<{tp}autoFilter\b[^>]*?\bref=")[^"]*(")',
                   lambda m: m.group(1) + ref + m.group(2), t, count=1)
        self.put(table, t)

    def _calc_chain_part(self):
        rels_part = "xl/_rels/workbook.xml.rels"
        if rels_part in self.parts:
            for tag in re.findall(r"<(?:\w+:)?Relationship\b[^>]*>", self.text(rels_part)):
                a = _attrs(tag)
                if a.get("Type", "").rstrip("/").endswith("/calcChain"):
                    target = a.get("Target", "")
                    part = target.lstrip("/") if target.startswith("/") else \
                        posixpath.normpath(posixpath.join("xl", target))
                    if part not in self.parts:
                        raise ValueError(
                            f"{self.path.name}: calculation chain target {target!r} is "
                            "missing and cannot be preserved safely")
                    return part
        for part in self.parts:
            if part.lower() == "xl/calcchain.xml":
                return part
        return None

    def _sync_calc_chain(self):
        """Preserve a valid chain for unchanged formulas, otherwise remove it.

        The merge writer does not evaluate formulas or dependencies, so it never
        manufactures a calculation order. If the workbook's formulas and sheet
        mapping are unchanged since it was read and every chain entry still
        points at a formula cell, the existing chain is kept byte-exact. If the
        formula set changed (or the chain is stale), the optional calcChain part
        is removed together with its relationship and content-type entries so
        the spreadsheet application can rebuild it. Structurally unsupported
        chains are refused before any save.
        """
        part = self._calc_chain_part()
        if part is None:
            return
        text = self.text(part)
        m = re.search(r'<((?:\w+:)?)calcChain\b([^>]*?)(?:/>|>(.*?)</\1calcChain>)',
                      text, re.S)
        if not m:
            raise ValueError(
                f"{self.path.name}: unsupported calculation chain in {part!r} cannot be "
                "preserved safely by the merge writer")
        cp = m.group(1)
        inner = m.group(3) or ""
        current_worksheets = self._worksheets()
        sheet_ids = {str(sid): part_name for _name, sid, part_name in current_worksheets if sid}
        old_entries = []
        last_i = None
        stripped = inner
        for cm in re.finditer(rf'<{cp}c\b([^>]*?)(?:/>|>\s*</{cp}c>)', inner, re.S):
            a = _attrs(cm.group(1))
            if set(a) - {"r", "i"}:
                raise ValueError(
                    f"{self.path.name}: unsupported calculation chain entry attributes "
                    f"in {part!r} cannot be preserved safely by the merge writer")
            ref = a.get("r")
            box = _parse_range_ref(ref) if ref else None
            if box is None or box[0] != box[2] or box[1] != box[3]:
                raise ValueError(
                    f"{self.path.name}: unsupported calculation chain entry in {part!r} "
                    "cannot be preserved safely by the merge writer")
            sheet_i = a.get("i", last_i)
            if sheet_i is None or str(sheet_i) not in sheet_ids:
                raise ValueError(
                    f"{self.path.name}: calculation chain entry {ref!r} references an "
                    "unknown sheet and cannot be preserved safely by the merge writer")
            last_i = str(sheet_i)
            old_entries.append((ref.upper(), last_i))
            stripped = stripped.replace(cm.group(0), "", 1)
        if stripped.strip():
            raise ValueError(
                f"{self.path.name}: unsupported calculation chain content in {part!r} "
                "cannot be preserved safely by the merge writer")

        current_formulas = {}
        for _name, sid, sheet_part in current_worksheets:
            if not sid or sheet_part not in self.parts:
                continue
            current_formulas[str(sid)] = {
                ref.upper() for ref, _fxml in
                _formula_state_from_xml(self.text(sheet_part))}
        formulas_changed = current_worksheets != self._initial_worksheets
        worksheet_parts = (
            {part for _n, _sid, part in current_worksheets}
            | {part for _n, _sid, part in self._initial_worksheets})
        for sheet_part in worksheet_parts:
            initial = self._initial_parts.get(sheet_part)
            current = self.parts.get(sheet_part)
            initial_state = _formula_state_from_xml(
                initial.decode("utf-8-sig") if initial is not None else "")
            current_state = _formula_state_from_xml(
                current.decode("utf-8-sig") if current is not None else "")
            if initial_state != current_state:
                formulas_changed = True
                break
        chain_stale = any(
            ref not in current_formulas.get(sid, set())
            for ref, sid in old_entries)
        no_formulas = not any(current_formulas.values())
        if not formulas_changed and not chain_stale and not no_formulas:
            return
        self._remove_calc_chain(part)

    def _remove_calc_chain(self, part):
        self.parts.pop(part, None)
        self.changed.discard(part)
        rels_part = "xl/_rels/workbook.xml.rels"
        if rels_part in self.parts:
            rels_text = self.text(rels_part)

            def drop_rel(m):
                a = _attrs(m.group(0))
                return "" if a.get("Type", "").rstrip("/").endswith("/calcChain") else m.group(0)

            updated = re.sub(r"<(?:\w+:)?Relationship\b[^>]*/>", drop_rel,
                             rels_text)
            if updated != rels_text:
                self.put(rels_part, updated)
        ct_part = "[Content_Types].xml"
        if ct_part in self.parts:
            ct_text = self.text(ct_part)

            def drop_override(m):
                a = _attrs(m.group(0))
                part_name = a.get("PartName", "").lstrip("/")
                return "" if part_name == part else m.group(0)

            updated = re.sub(r"<(?:\w+:)?Override\b[^>]*/>", drop_override,
                             ct_text)
            if updated != ct_text:
                self.put(ct_part, updated)

    def _validate_output(self, tmp, dest):
        """Check package XML and actually read the saved worksheet contents.

        This is a read-only integrity check, not an Excel schema validator or
        formula evaluator. Never re-save through openpyxl.
        """
        sheet_names = {part: name for name, _sid, part in self._worksheets()}
        with checked_archive(tmp) as (_, archive):
            for info in archive.infolist():
                if not info.filename.endswith((".xml", ".rels")):
                    continue
                try:
                    ElementTree.fromstring(archive.read(info))
                except (ElementTree.ParseError, UnicodeError) as exc:
                    sheet = sheet_names.get(info.filename)
                    location = f"sheet {sheet!r}" if sheet is not None else info.filename
                    raise ValueError(
                        f"{dest.name}: invalid output XML in {location}: {exc}") from exc

        try:
            with checked_workbook(tmp, read_only=True) as workbook:
                for sheet in workbook.worksheets:
                    try:
                        # A stale or missing dimension must not hide a later row.
                        sheet.reset_dimensions()
                        for _row in sheet.iter_rows(values_only=True):
                            pass
                    except Exception as exc:
                        raise ValueError(
                            f"{dest.name}: cannot read generated sheet {sheet.title!r}: {exc}") from exc
        except Exception as exc:
            raise ValueError(f"{dest.name}: cannot open/read generated workbook: {exc}") from exc

    def save(self, dest=None, *, before_replace=None):
        """Write to a temp file beside dest, then replace it in one step."""
        self._sync_calc_chain()
        dest = Path(dest or self.path)
        fd, tmp_name = tempfile.mkstemp(suffix=".xlsx", dir=str(dest.parent))
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            with zipfile.ZipFile(tmp, "w") as out:
                for info in self.infos:
                    if info.filename in self.parts:
                        out.writestr(info, self.parts[info.filename], compress_type=info.compress_type)
            self._validate_output(tmp, dest)
            tmp.chmod(dest.stat().st_mode & 0o777 if dest.exists() else 0o644)  # mkstemp makes 0600
            replace_durably(tmp, dest, before_replace=before_replace)
        finally:
            if tmp.exists():
                tmp.unlink()
