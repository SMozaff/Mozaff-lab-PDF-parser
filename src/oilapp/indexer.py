"""Stage 1: Index.xlsx, append-only (one row per case). Blueprint Sec. 5.6.

Written with openpyxl (a standard Excel library) -- this is the app's own
file, not the tracker.

Columns, in order (blueprint Sec. 5.6): Lab ID, serial, starting page, page
count, archive path, report date, original file name, file size, SHA-256,
time, status.

"Append one row per case ... Rows are only appended, never rewritten"
(Sec. 5.6) -- this module never edits or removes an existing row. A caller
updating a row's status later (Sec. 5.7: Pending -> Moved) must do so itself;
this module intentionally offers no update/rewrite function, to keep the
file's append-only guarantee enforced by the only writer that touches it.
"""
from openpyxl import Workbook, load_workbook

from .safeio import replace_durably

HEADERS = [
    "Lab ID", "Serial", "Starting page", "Page count", "Archive path",
    "Report date (Jalali)", "Original file name", "File size", "SHA-256",
    "Time", "Status",
]


def append_index_rows(path, rows):
    """rows: iterable of dicts keyed by (a subset/all of) HEADERS (case-sensitive,
    exact header match -- same convention as tracker.py's column matching). A
    missing key is written blank, never guessed.

    Creates `path` with the header row if it doesn't exist yet. Otherwise opens
    the existing file and appends after its last row, leaving every existing
    row untouched (openpyxl's default load preserves cell values and, for this
    simple single-table sheet with no charts/tables/conditional formatting, is
    safe to round-trip -- unlike the tracker, which blueprint Sec. 11 requires
    zip-level editing for).
    """
    if path.exists():
        wb = load_workbook(path)
        ws = wb.active
    else:
        wb = Workbook()
        ws = wb.active
        ws.title = "Index"
        ws.append(HEADERS)

    for row in rows:
        ws.append([row.get(h, "") for h in HEADERS])

    # A power cut must not leave a half-written index.
    tmp = path.with_name(path.name + ".tmp")
    wb.save(tmp)
    replace_durably(tmp, path)
    return path
