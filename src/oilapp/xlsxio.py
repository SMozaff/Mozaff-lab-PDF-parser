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


def _attrs(tag):
    return {k: unescape(v) for k, v in re.findall(r'([\w:]+)="([^"]*)"', tag)}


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

    def layout(self, name, header_row):
        """{header text: (column number, header style, data style, width)}."""
        xml = self.text(self.sheet_part(name))
        shared = []
        if "xl/sharedStrings.xml" in self.parts:
            for si in re.findall(r"<(?:\w+:)?si\b[^>]*>(.*?)</(?:\w+:)?si>",
                                 self.text("xl/sharedStrings.xml"), re.S):
                shared.append(unescape("".join(re.findall(r"<(?:\w+:)?t\b[^>]*>([^<]*)<", si))))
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

    def set_table(self, name, header_row, headers, rows, *, first_col=1, styles=None, cf=()):
        """Replace the header row and every row below it with `rows` (one list of
        values per row, in header order). styles: {header: (header style, data
        style, width)}. cf: [(header, [(formula using {c} for the column, dxf)])].
        A table needs at least one data row, so an empty one keeps a blank row."""
        part = self.sheet_part(name)
        table = self.table_part(name)
        xml = self.text(part)
        prefix = re.search(r"<((?:\w+:)?)worksheet\b", xml).group(1)
        styles = styles or {}
        rows = rows or [[""] * len(headers)]
        letters = [get_column_letter(first_col + i) for i in range(len(headers))]
        first_data, last_row = header_row + 1, header_row + len(rows)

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

        # Keep the title rows above the header; drop everything from the header down.
        def keep(match):
            return match.group(0) if int(match.group(1)) < header_row else ""

        xml = re.sub(rf'<{prefix}row\b[^>]*?\br="(\d+)"[^>]*?(?:/>|>.*?</{prefix}row>)', keep, xml, flags=re.S)
        body = row_xml(header_row, headers, 0) + "".join(
            row_xml(first_data + i, r, 1) for i, r in enumerate(rows))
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
