"""Edit single sheets of an .xlsx at the zip/XML level.

openpyxl is never used to save the tracker: it can drop charts and metadata.
Only the parts changed here are rewritten; all others are copied byte for byte.
Works with or without the "x:" prefix (Excel drops it when it re-saves).
"""
import os
import posixpath
import re
import tempfile
import zipfile
from html import escape, unescape
from pathlib import Path

from openpyxl.utils import column_index_from_string, get_column_letter

from .safeio import replace_durably


class Formula(str):
    """A cell formula, without the leading "="."""


class ExistingFormula:
    """A formula cell already in the workbook, kept with its raw XML.

    It is always occupied for merge purposes, independent of whether it has a
    cached result. `cached` is for comparison/display only; writing reuses
    `raw_xml` untouched, preserving the expression, cached value, type and
    formula attributes.
    """

    def __init__(self, raw_xml, cached=None, expression=""):
        self.raw_xml = raw_xml
        self.cached = cached
        self.expression = expression

    def __bool__(self):
        return True

    def __str__(self):
        return "" if self.cached is None else str(self.cached)

    def __repr__(self):
        return f"ExistingFormula({self.expression!r}, cached={self.cached!r})"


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
        if re.search(rf"<{prefix}f\b", content):
            fm = re.search(rf"<{prefix}f\b[^>]*>(.*?)</{prefix}f>", content, re.S)
            expression = unescape(fm.group(1)) if fm else ""
            has_cache = bool(re.search(rf"<{prefix}v\b", content))
            cached = _cell_display(attrs, content, shared) if has_cache else None
            value = ExistingFormula(raw, cached=cached, expression=expression)
        else:
            value = _cell_display(attrs, content, shared)
        cells.append((col, attrs, raw, value))
    return cells


class Book:
    def __init__(self, path):
        self.path = Path(path)
        with zipfile.ZipFile(self.path) as zf:
            self.infos = zf.infolist()
            self.parts = {i.filename: zf.read(i.filename) for i in self.infos}
        self.changed = set()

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

    def sheet_part(self, name):
        rels = self._rels("xl/workbook.xml")
        for tag in re.findall(r"<(?:\w+:)?sheet\b[^>]*>", self.text("xl/workbook.xml")):
            a = _attrs(tag)
            if a.get("name") == name:
                return rels[a["r:id"]]
        raise ValueError(f"{self.path.name}: sheet {name!r} is missing")

    def table_part(self, name):
        for target in self._rels(self.sheet_part(name)).values():
            if "/tables/" in target:
                return target
        raise ValueError(f"{self.path.name}: sheet {name!r} has no table")

    def _shared_strings(self):
        shared = []
        if "xl/sharedStrings.xml" in self.parts:
            for si in re.findall(r"<(?:\w+:)?si\b[^>]*>(.*?)</(?:\w+:)?si>",
                                 self.text("xl/sharedStrings.xml"), re.S):
                shared.append(unescape("".join(re.findall(r"<(?:\w+:)?t\b[^>]*>([^<]*)<", si))))
        return shared

    def read_table(self, name, header_row):
        """Read a sheet table with raw row/cell XML metadata.

        Values are display/cached values (formula cells become ExistingFormula
        placeholders carrying their cached result); raw XML lets set_table keep
        untouched cells byte-exact while replacing only updated cells.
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

        header_cols = None
        for rnum, _raw, inner in parsed_rows:
            if rnum != header_row:
                continue
            header_cells = _parse_cells(inner, prefix, shared)
            if any(isinstance(value, ExistingFormula) for _c, _a, _r, value in header_cells):
                raise ValueError(
                    f"{self.path.name}: formula in header row of sheet {name!r} "
                    "cannot be preserved safely by the merge writer")
            header_cols = [(col, str(value)) for col, _a, _r, value in header_cells
                           if value not in (None, "")]
            break
        if header_cols is None:
            return [], []
        headers = [h for _col, h in header_cols]
        rows = []
        for rnum, raw, inner in parsed_rows:
            if rnum <= header_row:
                continue
            by_col = {col: (attrs, cell_raw, value)
                      for col, attrs, cell_raw, value in _parse_cells(inner, prefix, shared)}
            values = {}
            raw_cells = {}
            for col, header in header_cols:
                if col in by_col:
                    _attrs_, cell_raw, value = by_col[col]
                    values[header] = value
                    raw_cells[header] = cell_raw
                else:
                    values[header] = ""
            if any(v != "" for v in values.values()):
                rows.append(SheetRow(values, raw_xml=raw, raw_cells=raw_cells, row_number=rnum))
            elif re.search(rf"<{prefix}f\b", inner):
                raise ValueError(
                    f"{self.path.name}: formula in row {rnum} of sheet {name!r} is "
                    "outside the table data and cannot be preserved safely by the merge writer")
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

    def set_table(self, name, header_row, headers, rows, *, first_col=1, styles=None, cf=(),
                  preserved=None):
        """Replace the header row and every row below it with `rows` (one list of
        values per row, in header order). styles: {header: (header style, data
        style, width)}. cf: [(header, [(formula using {c} for the column, dxf)])].
        preserved: optional SheetRow entries aligned with rows; untouched cells
        keep their original raw XML and only `SheetRow.updated` cells are rewritten.
        A table needs at least one data row, so an empty one keeps a blank row."""
        part = self.sheet_part(name)
        table = self.table_part(name)
        xml = self.text(part)
        prefix = re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1)
        styles = styles or {}
        rows = list(rows) if rows else [[""] * len(headers)]
        preserved = list(preserved) if preserved else []
        letters = [get_column_letter(first_col + i) for i in range(len(headers))]
        first_data = header_row + 1

        def cell(ref, value, style):
            s = f' s="{style}"' if style is not None else ""
            if value is None or value == "":
                return f'<{prefix}c r="{ref}"{s} />'
            if isinstance(value, Formula):
                return f'<{prefix}c r="{ref}"{s}><{prefix}f>{escape(value, quote=False)}</{prefix}f></{prefix}c>'
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return f'<{prefix}c r="{ref}"{s} t="n"><{prefix}v>{value}</{prefix}v></{prefix}c>'
            return f'<{prefix}c r="{ref}"{s} t="str"><{prefix}v>{escape(str(value), quote=False)}</{prefix}v></{prefix}c>'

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
        next_row = first_data
        for i, values in enumerate(rows):
            pres = preserved[i] if i < len(preserved) else None
            if pres is not None:
                data_rows.append(updated_row_xml(pres, values) if pres.updated else pres.raw_xml)
                next_row = max(next_row, pres.row_number + 1)
            else:
                data_rows.append(row_xml(next_row, values, 1))
                next_row += 1
        last_row = next_row - 1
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

        t = self.text(table)
        tp = re.search(r"<((?:\w+:)?)table\b", t).group(1)
        ref = f"{letters[0]}{header_row}:{letters[-1]}{last_row}"
        t = re.sub(rf'(<{tp}table\b[^>]*?\bref=")[^"]*(")', rf"\g<1>{ref}\2", t, count=1)
        t = re.sub(rf'(<{tp}autoFilter\b[^>]*?\bref=")[^"]*(")', rf"\g<1>{ref}\2", t)
        columns = f'<{tp}tableColumns count="{len(headers)}">' + "".join(
            f'<{tp}tableColumn id="{i}" name="{escape(h)}" />' for i, h in enumerate(headers, 1)
        ) + f"</{tp}tableColumns>"
        t = re.sub(rf"<{tp}tableColumns\b.*?</{tp}tableColumns>", lambda _: columns, t, flags=re.S)
        t = re.sub(rf"<{tp}sortState\b.*?</{tp}sortState>", "", t, flags=re.S)
        self.put(table, t)

    def save(self, dest=None):
        """Write to a temp file beside dest, then replace it in one step."""
        dest = Path(dest or self.path)
        fd, tmp_name = tempfile.mkstemp(suffix=".xlsx", dir=str(dest.parent))
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            with zipfile.ZipFile(tmp, "w") as out:
                for info in self.infos:
                    if info.filename in self.parts:
                        out.writestr(info, self.parts[info.filename], compress_type=info.compress_type)
            from openpyxl import load_workbook

            load_workbook(tmp, read_only=True).close()
            tmp.chmod(dest.stat().st_mode & 0o777 if dest.exists() else 0o644)  # mkstemp makes 0600
            replace_durably(tmp, dest)
        finally:
            if tmp.exists():
                tmp.unlink()
