"""Sheets derived from 'Oil samples'. Rebuilt from all its rows on every merge,
so Sample report, Machine history and Machine index are never behind it."""
from openpyxl.utils import get_column_letter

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


def _is_generated_report_formula(col, rnum, expression, source_row):
    """True only for the exact formula this app generated for this cell/row."""
    index = col - 2  # Sample report starts at column B.
    if not (rnum > VIEW_HEADER_ROW and 0 <= index < len(REPORT_HEADERS)):
        return False
    header = REPORT_HEADERS[index]
    return expression == str(_report_formula(header, rnum, source_row))


def _validate_derived_formulas(book, name, data, old_oil_row_numbers):
    """Refuse formulas that regeneration would overwrite or lose.

    Complete formula-controlled ranges are validated first: an array/shared
    range anchored above the header but extending into the regenerated region
    is refused, as are unsupported dynamic-array/dataTable structures. Ordinary
    formulas wholly above the region survive byte-exact. Inside/after the
    regenerated region, only exact formulas generated by this app for the
    pre-merge cell/source row (or the newly planned exact formula) may be
    replaced; anything else is refused before any sheet is modified.
    """
    expected = {}
    for i, values in enumerate(data, start=VIEW_HEADER_ROW + 1):
        for j, value in enumerate(values):
            if isinstance(value, Formula):
                expected[(i, 2 + j)] = str(value)
    old_box = book.table_range(name)
    old_last_data_row = old_box[3] if old_box else VIEW_HEADER_ROW

    def in_old_region(rnum, col):
        return (old_box is not None
                and VIEW_HEADER_ROW < rnum <= old_last_data_row
                and old_box[0] <= col <= old_box[2])

    formulas, protections = book.formula_structures(name)
    for prot in protections:
        _c1, _r1, _c2, r2 = prot["box"]
        if r2 >= VIEW_HEADER_ROW:
            raise ValueError(
                f"{book.path.name}: {prot['kind']} formula range "
                f"{prot['range_ref']} in derived sheet {name!r} "
                f"(anchor {prot['anchor_ref']}) crosses the regenerated region "
                "and cannot be preserved safely by the regeneration writer")
    for rnum, col, attrs, formula in formulas:
        if rnum < VIEW_HEADER_ROW:
            continue
        ref = attrs.get("r") or f"{get_column_letter(col)}{rnum}"
        ftype = formula.formula_type
        f_attrs = formula.formula_attrs or {}
        is_plain = (ftype in (None, "normal")
                    and not f_attrs.get("ref")
                    and not f_attrs.get("cm")
                    and not (formula.cell_attrs or {}).get("cm"))
        if (is_plain and in_old_region(rnum, col)
                and expected.get((rnum, col)) == formula.expression):
            continue
        if is_plain and name == "Sample report" and in_old_region(rnum, col):
            index = rnum - (VIEW_HEADER_ROW + 1)
            if 0 <= index < len(old_oil_row_numbers):
                if _is_generated_report_formula(
                        col, rnum, formula.expression,
                        old_oil_row_numbers[index]):
                    continue
        raise ValueError(
            f"{book.path.name}: formula in derived sheet {name!r} cell {ref} "
            "cannot be preserved safely by the regeneration writer")


def rebuild(book, rows, *, old_oil_row_numbers=None):
    """rows: every Oil samples row as {header: value}, in sheet order."""
    if old_oil_row_numbers is None:
        old_oil_row_numbers = [
            row.row_number for row in rows if hasattr(row, "row_number")]
    oil = book.layout("Oil samples", OIL_HEADER_ROW)
    oil_styles = {h: v[1:] for h, v in oil.items()}
    planned = [
        ("Sample report", REPORT_HEADERS, report_rows(rows), _STATUS_CF),
        ("Machine history", HISTORY_HEADERS, history_rows(rows), _STATUS_CF),
        ("Machine index", INDEX_HEADERS, index_rows(rows), []),
    ]
    for name, headers, data, cf in planned:
        _validate_derived_formulas(book, name, data, old_oil_row_numbers)
    for name, headers, data, cf in planned:
        own = {h: v[1:] for h, v in book.layout(name, VIEW_HEADER_ROW).items()}
        styles = {h: own.get(h) or oil_styles.get(h) or own.get("Site") or (None, None, None) for h in headers}
        book.set_table(name, VIEW_HEADER_ROW, headers, data, first_col=2, styles=styles, cf=cf)
