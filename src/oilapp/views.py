"""Sheets derived from 'Oil samples'. Rebuilt from all its rows on every merge,
so Sample report, Machine history and Machine index are never behind it."""
import re

from .mapping import OIL_SAMPLES_HEADERS
from .xlsxio import ExistingFormula, Formula

OIL_HEADER_ROW = 3
VIEW_HEADER_ROW = 7

REPORT_HEADERS = [
    "Record ID", "Site", "Asset code", "Equipment description", "Sampling system",
    "Sample date (Jalali)", "SMR at sample (h)", "Oil hours at sample (h)", "Service interval (h)",
    "Interval used (%)", "Hours left at sample (h)", "Service interval at sample", "Lab status",
    "Lab ID", "Fe (ppm)", "PQ (source unit)", "Latest retained",
]
# Machine history: the machine, then when and which analysis, then every other property.
_HISTORY_FIRST = ["Asset code", "Equipment description", "Sample date (Jalali)", "Lab ID", "Lab status"]
HISTORY_HEADERS = _HISTORY_FIRST + [h for h in OIL_SAMPLES_HEADERS if h not in _HISTORY_FIRST]
INDEX_HEADERS = [
    "Asset code", "Equipment description", "Site", "Samples", "Normal", "Caution / Borderline",
    "Warning", "Critical", "First sample (Jalali)", "Latest sample (Jalali)",
]

_STATUS_CF = [("Lab status", [
    ('OR({c}="Warning",{c}="Critical")', 8), ('{c}="Caution / Borderline"', 7)])]

NOTES = {
    "Sample report": "All samples in 'Oil samples', with service interval at sampling.",
    "Machine history": "Every sample of every machine, oldest first. Filter Asset code to see one machine.",
    "Machine index": "One row per machine (full PDF Code).",
}


def _display(value):
    if isinstance(value, ExistingFormula):
        return "" if value.cached is None else value.cached
    return value


def _text(row, header):
    return str(_display(row.get(header)) or "")


def _col(header):
    from openpyxl.utils import get_column_letter

    return get_column_letter(OIL_SAMPLES_HEADERS.index(header) + 1)


def _report_formula(header, here, oil):
    if header == "Interval used (%)":
        return Formula(f'IFERROR(I{here}/J{here},"n.a.")')
    if header == "Hours left at sample (h)":
        return Formula(f'IF(AND(ISNUMBER(I{here}),ISNUMBER(J{here})),J{here}-I{here},"n.a.")')
    if header == "Service interval at sample":
        return Formula(
            f'IF(ISNUMBER(L{here}),IF(L{here}<=0,"At or over interval","Within interval"),"n.a.")')
    source = "Latest retained per asset/system" if header == "Latest retained" else header
    ref = f"'Oil samples'!{_col(source)}{oil}"
    return Formula(f'IF({ref}="","",{ref})')


def report_rows(rows):
    out = []
    next_oil = OIL_HEADER_ROW + 1
    for i, row in enumerate(rows):
        oil = row.row_number if hasattr(row, "row_number") else next_oil
        next_oil = oil + 1
        here = VIEW_HEADER_ROW + 1 + i
        out.append([_report_formula(header, here, oil) for header in REPORT_HEADERS])
    return out


def _by_machine(rows):
    return sorted(rows, key=lambda r: (not _text(r, "Asset code"), _text(r, "Asset code"),
                                       _text(r, "Sample date (Jalali)"), _text(r, "Lab ID")))


def history_rows(rows):
    return [[_display(row.get(h, "")) for h in HISTORY_HEADERS] for row in _by_machine(rows)]


def index_rows(rows):
    machines = {}
    for row in _by_machine(rows):
        if _text(row, "Asset code"):
            machines.setdefault(_text(row, "Asset code"), []).append(row)
    out = []
    for code, samples in machines.items():
        status = [_text(r, "Lab status") for r in samples]
        dates = sorted(d for d in (_text(r, "Sample date (Jalali)") for r in samples) if d)
        newest = samples[::-1]
        out.append([
            code,
            next((_text(r, "Equipment description") for r in newest if r.get("Equipment description")), ""),
            next((_text(r, "Site") for r in newest if r.get("Site")), ""),
            len(samples), status.count("Normal"), status.count("Caution / Borderline"),
            status.count("Warning"), status.count("Critical"),
            dates[0] if dates else "", dates[-1] if dates else "",
        ])
    return out


def _is_generated_report_formula(col, rnum, expression):
    index = col - 2  # Sample report starts at column B.
    if not (rnum > VIEW_HEADER_ROW and 0 <= index < len(REPORT_HEADERS)):
        return False
    header = REPORT_HEADERS[index]
    if header in ("Interval used (%)", "Hours left at sample (h)",
                  "Service interval at sample"):
        return expression == str(_report_formula(header, rnum, 1))
    token = "OILROWTOKEN"
    template = str(_report_formula(header, rnum, token))
    pattern = re.escape(template).replace(token, r"[0-9]+")
    return re.fullmatch(pattern, expression) is not None


def _validate_derived_formulas(book, name, data):
    """Refuse user formulas in the region that regeneration will replace.

    Formulas above the header row survive byte-exact. Inside/after the
    regenerated region, only the exact formulas this app generates for the
    same cell may be replaced; anything else (including modified, extra,
    shared/array/dynamic formulas) would be silently lost, so refuse first.
    """
    expected = {}
    for i, values in enumerate(data, start=VIEW_HEADER_ROW + 1):
        for j, value in enumerate(values):
            if isinstance(value, Formula):
                expected[(i, 2 + j)] = str(value)
    old_box = book.table_range(name)
    old_last_data_row = old_box[3] if old_box else VIEW_HEADER_ROW
    for rnum, col, ref, formula in book.formula_cells(name):
        if rnum < VIEW_HEADER_ROW:
            continue
        ftype = formula.formula_type
        f_attrs = formula.formula_attrs or {}
        is_plain = (ftype in (None, "normal")
                    and not f_attrs.get("ref")
                    and not f_attrs.get("cm")
                    and not (formula.cell_attrs or {}).get("cm"))
        if is_plain and expected.get((rnum, col)) == formula.expression:
            continue
        if (is_plain and name == "Sample report"
                and rnum <= old_last_data_row
                and _is_generated_report_formula(col, rnum, formula.expression)):
            continue
        raise ValueError(
            f"{book.path.name}: formula in derived sheet {name!r} cell {ref} "
            "cannot be preserved safely by the regeneration writer")


def rebuild(book, rows):
    """rows: every Oil samples row as {header: value}, in sheet order."""
    oil = book.layout("Oil samples", OIL_HEADER_ROW)
    oil_styles = {h: v[1:] for h, v in oil.items()}
    planned = [
        ("Sample report", REPORT_HEADERS, report_rows(rows), _STATUS_CF),
        ("Machine history", HISTORY_HEADERS, history_rows(rows), _STATUS_CF),
        ("Machine index", INDEX_HEADERS, index_rows(rows), []),
    ]
    for name, headers, data, cf in planned:
        _validate_derived_formulas(book, name, data)
    for name, headers, data, cf in planned:
        own = {h: v[1:] for h, v in book.layout(name, VIEW_HEADER_ROW).items()}
        styles = {h: own.get(h) or oil_styles.get(h) or own.get("Site") or (None, None, None) for h in headers}
        book.set_table(name, VIEW_HEADER_ROW, headers, data, first_col=2, styles=styles, cf=cf)
