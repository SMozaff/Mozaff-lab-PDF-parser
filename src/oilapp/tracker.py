"""Tracker writer (blueprint Sec. 11 "Writing to the tracker safely").

The real tracker is a zip (xlsx) with 7 tables, 1 chart, conditional
formatting, frozen panes and dynamic-array metadata. Common Excel libraries
(openpyxl included) can drop charts/metadata on save, so this module NEVER
round-trips the whole workbook through one. Only the three target sheets
(Oil samples, PDF Import Log, PDF Measurements) and their table-definition
XML are edited, at the raw zip/XML level; every other zip entry (including
sharedStrings.xml -- see note below) is copied byte for byte.

Verified structure of the real tracker (verify again if the tracker's shape
ever changes -- do not assume this forever):
  sheet2.xml  = Oil samples      (table1.xml = OilSampleRegister, A3:AR807)
  sheet9.xml  = PDF Import Log   (table6.xml = PDFImportLog,      A1:I434)
  sheet10.xml = PDF Measurements (table7.xml = PDFMeasurements,   A1:G8694)
Worksheet XML uses the namespace prefix "x:" throughout (unusual but
consistent). Data rows use inline strings (t="str") or t="n"; blanks are
self-closing cells with no t attribute. The newest existing data rows in Oil
samples (806, 807 -- themselves "PDF-" imported rows) already have NO
per-cell `s=` style index, unlike the sheet's older hand-entered rows (which
do carry one) -- new appended rows are written the same bare way, which
matches the file's own established convention for PDF-imported rows exactly,
not a new deviation from it.

sharedStrings.xml is never touched: every `t="s"` (shared-string) reference
in these three sheets is confined to their header rows, which this module
never writes to. All appended cells use inline strings, so there is never a
need to add a new shared-string entry.
"""
import os
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from openpyxl.utils import get_column_letter

from .flags import check_measurement_contradiction
from .asset import resolve_site
from .mapping import OIL_SAMPLES_HEADERS, NEVER_FILLED, sample_records, choose_asset_code

NS = "x"  # namespace prefix used throughout these worksheet parts

_SHEET_PARTS = {
    "Oil samples": ("xl/worksheets/sheet2.xml", "xl/tables/table1.xml", "OilSampleRegister"),
    "PDF Import Log": ("xl/worksheets/sheet9.xml", "xl/tables/table6.xml", "PDFImportLog"),
    "PDF Measurements": ("xl/worksheets/sheet10.xml", "xl/tables/table7.xml", "PDFMeasurements"),
}

# Last header row for each of the 3 target sheets (data starts the row after).
# Oil samples: header row 3, table ref A3:AR807 (data rows 4-807).
# PDF Import Log / PDF Measurements: header row 1 (data rows start at 2).
_HEADER_LAST_ROW = {
    "Oil samples": 3,
    "PDF Import Log": 1,
    "PDF Measurements": 1,
}

IMPORT_LOG_HEADERS = [
    "Lab ID", "Import result", "Record ID", "PDF Serial Number", "PDF Starting Page",
    "PDF Archive Path", "Report Date (Jalali)", "Updated column numbers", "Fields to review",
]
MEASUREMENTS_HEADERS = [
    "Lab ID", "PDF Serial Number", "PDF Starting Page", "Measurement", "Method",
    "Reported unit", "Reported value",
]


PROVENANCE = {"PDF Serial Number", "PDF Starting Page", "PDF Archive Path", "PDF Report Date (Jalali)"}


def oil_headers(tracker: Path) -> list:
    """The Oil samples header row actually in this file. Files made before the
    "Producer" column (2026-12-26) are still accepted; anything else is refused."""
    from openpyxl import load_workbook

    wb = load_workbook(tracker, data_only=True, read_only=True)
    try:
        row = next(wb["Oil samples"].iter_rows(min_row=3, max_row=3, values_only=True))
    finally:
        wb.close()
    found = [str(v) for v in row if v not in (None, "")]
    old = [h for h in OIL_SAMPLES_HEADERS if h != "Producer"]
    if found not in (OIL_SAMPLES_HEADERS, old):
        raise ValueError(f"{Path(tracker).name}: 'Oil samples' columns do not match the known layout")
    return found


def backup(tracker: Path, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    dest = backup_dir / f"{tracker.stem}_{datetime.now():%Y%m%d_%H%M%S}{tracker.suffix}"
    shutil.copy2(tracker, dest)
    return dest


def _lock_file(tracker: Path) -> Path:
    return tracker.with_name(f"~${tracker.name}")


class TrackerLockedError(RuntimeError):
    pass


def check_not_locked(tracker: Path):
    """Refuse if Excel has the file open (blueprint Sec. 11). Excel's own
    lock-file convention (a hidden `~$<filename>` sibling file) is the only
    cross-platform signal available here -- this process cannot detect or
    honour Windows' OS-level mandatory file lock directly (Linux has no
    equivalent primitive, and the real target machine is Windows per the
    handoff: "Windows and Linux"). This is an approximation, not a true lock
    check; a concurrent Excel session that somehow did not create its lock
    file would not be caught by this alone."""
    lf = _lock_file(tracker)
    if lf.exists():
        raise TrackerLockedError(
            f"{tracker.name} appears to be open in Excel (lock file {lf.name} present)"
        )


@dataclass
class MergeReport:
    new_rows: int = 0
    filled_cells: int = 0
    contradictions: list = field(default_factory=list)  # [(lab_id, column, existing, parsed)]
    skipped_columns: set = field(default_factory=set)  # headers with no tracker match (always empty here --
                                                          # mapping.py only ever produces exact tracker headers;
                                                          # kept for the "report in the merge report" blueprint rule)
    import_log_rows: int = 0
    measurement_rows: int = 0
    flags: dict = field(default_factory=dict)  # lab_id -> [flag, ...]
    history_skipped: list = field(default_factory=list)  # lab_ids: history + already in tracker, no write at all
    history_new: list = field(default_factory=list)  # lab_ids: history + new row added, but caller/review must
                                                        # NEVER pre-select these (blueprint Sec. 6 "Older samples":
                                                        # "Not in tracker: imported as a History case (own row at
                                                        # the end of the table). Never pre-selected in review.")


def _read_table_xml(zf, part):
    return zf.read(part).decode("utf-8")


def _cell_regex(col_letter, row_num):
    return re.compile(rf'<{NS}:c r="{col_letter}{row_num}"[^/]*?(?:/>|>.*?</{NS}:c>)')


def _read_sheet_rows(sheet_xml, min_row, max_row, headers):
    """Read existing data rows (min_row..max_row inclusive) as a list of dicts
    keyed by `headers` (1:1 with columns A, B, C, ... in order). Values are
    plain strings/numbers as printed (inline t="str"/t="n"), or "" for a blank
    cell. Independent of openpyxl -- pure regex/string parsing of the same XML
    this module writes, used only to find existing rows to merge into."""
    rows = []
    for r in range(min_row, max_row + 1):
        row_m = re.search(rf'<{NS}:row r="{r}"[^>]*>(.*?)</{NS}:row>', sheet_xml)
        if not row_m:
            rows.append({h: "" for h in headers})
            continue
        row_body = row_m.group(1)
        vals = {}
        for i, h in enumerate(headers):
            col = get_column_letter(i + 1)
            cm = re.search(
                rf'<{NS}:c r="{col}{r}"[^>]*?(?:/>|>(?:<{NS}:v>(.*?)</{NS}:v>)?</{NS}:c>)', row_body
            )
            vals[h] = (cm.group(1) if cm and cm.group(1) is not None else "")
        rows.append(vals)
    return rows


def _escape(v) -> str:
    s = str(v)
    return (
        s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )


def _cell_xml(col_letter, row_num, value):
    if value in (None, ""):
        return f'<{NS}:c r="{col_letter}{row_num}" />'
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f'<{NS}:c r="{col_letter}{row_num}" t="n"><{NS}:v>{value}</{NS}:v></{NS}:c>'
    return f'<{NS}:c r="{col_letter}{row_num}" t="str"><{NS}:v>{_escape(value)}</{NS}:v></{NS}:c>'


def _row_xml(row_num, headers, values_by_header):
    cells = "".join(
        _cell_xml(get_column_letter(i + 1), row_num, values_by_header.get(h, ""))
        for i, h in enumerate(headers)
    )
    return f'<{NS}:row r="{row_num}">{cells}</{NS}:row>'


def _append_rows_to_sheet(sheet_xml, new_row_xmls):
    """Insert new <x:row> elements right before </x:sheetData>."""
    marker = f"</{NS}:sheetData>"
    idx = sheet_xml.rindex(marker)
    return sheet_xml[:idx] + "".join(new_row_xmls) + sheet_xml[idx:]


def _bump_table_ref(table_xml, new_last_row):
    return re.sub(r'(ref="[A-Z]+\d+:[A-Z]+)\d+(")', rf"\g<1>{new_last_row}\2", table_xml, count=1)


def _set_cell_in_sheet(sheet_xml, col_letter, row_num, value):
    """Replace one existing cell's XML (used for fill-empty-only edits to
    already-existing rows)."""
    pattern = re.compile(
        rf'<{NS}:c r="{col_letter}{row_num}"[^>]*?(?:/>|>.*?</{NS}:c>)'
    )
    new_cell = _cell_xml(col_letter, row_num, value)
    new_xml, n = pattern.subn(new_cell, sheet_xml, count=1)
    if n != 1:
        raise RuntimeError(f"could not locate cell {col_letter}{row_num} to update")
    return new_xml


def _verify_untouched(original_path, new_path, touched_names):
    """Reopen both files independently (openpyxl) and compare every sheet NOT
    in `touched_names` cell-for-cell. Also compare the raw zip bytes of every
    non-touched, non-table zip entry (styles, theme, chart, drawings,
    metadata, sharedStrings, rels, Content_Types) to prove byte-for-byte
    preservation at the zip level, not just value equality."""
    from openpyxl import load_workbook

    touched_parts = set()
    for name in touched_names:
        sheet_part, table_part, _ = _SHEET_PARTS[name]
        touched_parts.add(sheet_part)
        touched_parts.add(table_part)

    with zipfile.ZipFile(original_path) as zo, zipfile.ZipFile(new_path) as zn:
        names_o = set(zo.namelist())
        names_n = set(zn.namelist())
        if names_o != names_n:
            raise RuntimeError(f"zip entry set changed: only-in-original={names_o - names_n} only-in-new={names_n - names_o}")
        for name in names_o:
            if name in touched_parts:
                continue
            if zo.read(name) != zn.read(name):
                raise RuntimeError(f"untouched zip part changed unexpectedly: {name}")

    wb_o = load_workbook(original_path, data_only=True, read_only=True)
    wb_n = load_workbook(new_path, data_only=True, read_only=True)
    for name in wb_o.sheetnames:
        if name in touched_names:
            continue
        ws_o, ws_n = wb_o[name], wb_n[name]
        for ro, rn in zip(ws_o.iter_rows(values_only=True), ws_n.iter_rows(values_only=True)):
            if ro != rn:
                raise RuntimeError(f"untouched sheet {name!r} value mismatch")
    wb_o.close()
    wb_n.close()


def _strip_rows_after(sheet_xml: str, last_row_to_keep: int) -> str:
    """Remove every <x:row> element whose row number is greater than
    last_row_to_keep. Rows at or below that number (the header) are left
    untouched. Pure string surgery, same style as the rest of this module --
    no XML library round-trip, so nothing else in the sheet can shift."""
    def _row_num(m):
        return int(m.group(1))

    out = []
    pos = 0
    pattern = re.compile(rf'<{NS}:row r="(\d+)"[^>]*>.*?</{NS}:row>')
    for m in pattern.finditer(sheet_xml):
        out.append(sheet_xml[pos:m.start()])
        if _row_num(m) <= last_row_to_keep:
            out.append(m.group(0))
        pos = m.end()
    out.append(sheet_xml[pos:])
    return "".join(out)


def derive_blank_template(source_tracker: Path, dest: Path) -> Path:
    """Write a blank copy of source_tracker to dest: same sheets, same 7
    tables, same formatting/charts/metadata -- but with every data row
    removed from the 3 target sheets (Oil samples, PDF Import Log,
    PDF Measurements), leaving only their header rows. Every other sheet and
    every other zip part is copied byte for byte, exactly like merge_selected
    never touches anything outside its 3 target parts.

    Never reads from or writes to source_tracker in place -- it is opened
    read-only and dest is a brand-new file. Used to create a fresh output
    file with the real schema when the user picks "New file" instead of
    merging into an existing tracker (user decision, 2026-12-18/19: exact
    same hardcoded schema, derived from the real tracker, never a
    separately-maintained blank template file).
    """
    source_tracker = Path(source_tracker)
    dest = Path(dest)
    if dest.exists():
        raise FileExistsError(f"refusing to overwrite an existing file: {dest}")

    with zipfile.ZipFile(source_tracker) as zf:
        replacements = {}
        touched_names = set()
        for name, (sheet_part, table_part, _) in _SHEET_PARTS.items():
            last_row = _HEADER_LAST_ROW[name]
            sheet_xml = _read_table_xml(zf, sheet_part)
            table_xml = _read_table_xml(zf, table_part)
            replacements[sheet_part] = _strip_rows_after(sheet_xml, last_row)
            replacements[table_part] = _bump_table_ref(table_xml, last_row)
            touched_names.add(name)

        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(suffix=".xlsx", dir=str(dest.parent))
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            with zipfile.ZipFile(tmp_path, "w") as zout:
                for item in zf.infolist():
                    data = zf.read(item.filename)
                    if item.filename in replacements:
                        data = replacements[item.filename].encode("utf-8")
                    zout.writestr(item, data, compress_type=item.compress_type)

            # Verify every OTHER sheet/part is untouched, same check merge_selected
            # uses. The 3 target sheets are expected to differ (data stripped), so
            # the value-level "wb_o vs wb_n" comparison that _verify_untouched does
            # for non-touched sheets does not apply to them -- verify their row
            # counts separately, right here.
            _verify_untouched(source_tracker, tmp_path, touched_names)

            from openpyxl import load_workbook
            wbv = load_workbook(tmp_path, data_only=True, read_only=True)
            for name in touched_names:
                ws = wbv[name]
                last_row = _HEADER_LAST_ROW[name]
                data_rows = [
                    row for row in ws.iter_rows(min_row=last_row + 1, values_only=True)
                    if any(v not in (None, "") for v in row)
                ]
                if data_rows:
                    raise RuntimeError(f"blank template still has data rows in {name!r}: {len(data_rows)}")
            wbv.close()
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink()
            raise

    os.replace(tmp_path, dest)
    return dest


def merge_selected(tracker: Path, cases, backups_dir: Path, *, serial=None, archive_path=None,
                    skip_history_in_tracker=True, asset_memory=None) -> MergeReport:
    """Merge selected cases' current+history sample records into the real
    tracker. Blueprint Sec. 6 "Merge":
      - Lab ID not in Oil samples: new row appended at the end.
      - Lab ID already in Oil samples: fill EMPTY cells only, in that row.
        A filled cell that disagrees with the parsed value is NEVER
        overwritten -- it is flagged MEASUREMENT_CONTRADICTION and left
        exactly as it was. This is the single most safety-critical rule in
        this module.
      - A column is written only if it has an exact-header match in Oil
        samples (mapping.py only ever produces exact tracker headers, so in
        practice nothing is skipped here, but the check and report exist per
        the blueprint's explicit requirement).
      - Also appends to PDF Import Log and PDF Measurements (skipping
        Lab-ID+Measurement pairs already present in Measurements).

    Column A ("Record ID"): blueprint Sec. 8 says an existing row "keeps its
    existing Record ID" -- this is just the general fill-empty-only rule
    (Record ID is non-empty on every existing row, so it is never touched
    for an existing Lab ID; only a brand-new row gets `PDF-<Lab ID>`).

    Always creates a timestamped backup first and refuses if the tracker
    appears open in Excel. Writes to a temp file, verifies it independently,
    then atomically replaces the original via os.replace.

    asset_memory (blueprint Sec. 10): optional review.Memory instance. When
    given, a case's (site, Code text) pair is looked up in it BEFORE falling
    back to resolve_asset_code's tracker-candidate matching. This is the
    reviewer's own earlier explicit choice being replayed, never a guess --
    if memory has no entry for the pair, resolution proceeds exactly as
    before. Memory never overrides resolve_asset_code when memory disagrees
    with what the tracker candidates already matched; it only fills in where
    resolve_asset_code would otherwise have returned None/ASSET_UNMATCHED or
    ASSET_AMBIGUOUS.

    Older samples / history rows (blueprint Sec. 6 "Older samples", a
    DIFFERENT rule set layered on top of the above, applying only to a
    record with rec["_is_history"] == True):
      - History Lab ID already in Oil samples: skipped entirely here --
        no cell fill, no new row, no PDF Import Log entry, no PDF
        Measurements rows. ("skipped silently, no tracker change, no PDF
        Import Log entry for that Lab ID.") Recorded in
        report.history_skipped for visibility (this is reporting only,
        never a flag -- the blueprint calls this the normal, silent path).
      - History Lab ID not in Oil samples: written as an ordinary new row
        (same code path as a current-sample new row -- nothing in the
        blueprint's field-mapping or row-shape rules differs for a history
        row once it's decided to write one), but its lab_id is also
        recorded in report.history_new. This merge function has no concept
        of "review" or "pre-selection" -- that is purely a caller/UI-layer
        responsibility (blueprint: "Never pre-selected in review"). The
        caller (the review window) MUST treat cases flagged as history by
        rec["_is_history"] as unselected-by-default; merge_selected cannot
        enforce that itself because it has no notion of what was already
        selected before this call -- it only reports which of the Lab IDs
        it just wrote were history rows, so the review UI can avoid
        auto-checking them on the NEXT run. skip_history_in_tracker=True
        (default) enables the skip-if-already-present behaviour; set False
        only for tests that need to inspect what would happen without it.
    """
    tracker = Path(tracker)
    check_not_locked(tracker)
    backup(tracker, Path(backups_dir))

    report = MergeReport()
    headers = oil_headers(tracker)
    report.skipped_columns = set(OIL_SAMPLES_HEADERS) - set(headers)

    with zipfile.ZipFile(tracker) as zf:
        oil_sheet, oil_table, _ = _SHEET_PARTS["Oil samples"]
        log_sheet, log_table, _ = _SHEET_PARTS["PDF Import Log"]
        meas_sheet, meas_table, _ = _SHEET_PARTS["PDF Measurements"]

        oil_xml = _read_table_xml(zf, oil_sheet)
        oil_table_xml = _read_table_xml(zf, oil_table)
        log_xml = _read_table_xml(zf, log_sheet)
        log_table_xml = _read_table_xml(zf, log_table)
        meas_xml = _read_table_xml(zf, meas_sheet)
        meas_table_xml = _read_table_xml(zf, meas_table)

        oil_ref = re.search(r'ref="[A-Z]+(\d+):[A-Z]+(\d+)"', oil_table_xml)
        oil_last_row = int(oil_ref.group(2))
        log_ref = re.search(r'ref="[A-Z]+(\d+):[A-Z]+(\d+)"', log_table_xml)
        log_last_row = int(log_ref.group(2))
        meas_ref = re.search(r'ref="[A-Z]+(\d+):[A-Z]+(\d+)"', meas_table_xml)
        meas_last_row = int(meas_ref.group(2))

        existing_rows = _read_sheet_rows(oil_xml, 4, oil_last_row, headers)
        lab_id_col_idx = headers.index("Lab ID")
        existing_by_lab_id = {}
        for offset, row in enumerate(existing_rows):
            lid = row["Lab ID"]
            if lid:
                existing_by_lab_id[lid] = (4 + offset, row)

        existing_meas_rows = _read_sheet_rows(
            meas_xml, 2, meas_last_row,
            ["Lab ID", "PDF Serial Number", "PDF Starting Page", "Measurement", "Method", "Reported unit", "Reported value"],
        )
        existing_meas_pairs = {(r["Lab ID"], r["Measurement"]) for r in existing_meas_rows}

        new_oil_rows_xml = []
        new_log_rows_xml = []
        new_meas_rows_xml = []
        next_oil_row = oil_last_row + 1
        next_log_row = log_last_row + 1
        next_meas_row = meas_last_row + 1

        for case in cases:
            records = sample_records(case, serial=serial, archive_path=archive_path)
            asset_candidates = [
                row["Asset code"] for row in existing_rows if row["Asset code"] and row["Site"] == records[0]["_site"]
            ] if records else []
            remembered = None
            if asset_memory is not None:
                # Sec. 10: replay the reviewer's own earlier explicit choice.
                remembered = asset_memory.asset_for(resolve_site(case.get("job_project") or ""), case.get("code") or "")
            asset_code, asset_flag = choose_asset_code(case, asset_candidates, remembered)

            for rec in records:
                lab_id = rec["_lab_id"]
                if not lab_id or lab_id in case.get("_skip_lab_ids", ()):
                    continue

                # Older samples / history rows (blueprint Sec. 6 "Older samples") --
                # a history record already present in the tracker is skipped
                # SILENTLY here: no cell write, no new row, no Import Log entry,
                # no Measurements rows. This must run before any of the write
                # logic below, including the asset-flag report line.
                if rec["_is_history"] and skip_history_in_tracker and lab_id in existing_by_lab_id:
                    report.history_skipped.append(lab_id)
                    continue

                # NOTE: DUPLICATE_LAB_ID_IN_BATCH (flags.check_duplicate_lab_id_in_batch)
                # is deliberately NOT wired in here. Re-reading blueprint Sec. 5.8
                # while building this function showed it is a Stage-1
                # (indexing/extract-time) concept -- "a new FILE containing Lab IDs
                # already in the index ... skipped at extract time" -- not a
                # Stage-2/merge-time one. A Lab ID merging here because it is
                # already in the tracker is the NORMAL, expected "fill empty
                # cells" path (blueprint Sec. 6 "Merge"), not a duplicate-batch
                # condition. Wiring the check in at this point (an earlier draft
                # of this function did) produced a false DUPLICATE_LAB_ID_IN_BATCH
                # on every ordinary existing-row merge, which is wrong. The flag
                # function itself (flags.py) is implemented and tested; its
                # correct call site is Stage-1 indexing (indexer.py / the
                # file-import loop), which is outside this task's scope (handoff
                # open-work item 2 is merge, not Stage 1 wiring) -- left as a
                # follow-up, not guessed at here.
                if asset_flag:
                    report.flags.setdefault(lab_id, []).append(asset_flag)

                rec = dict(rec)
                if asset_code:
                    rec["Asset code"] = asset_code

                updated_cols = []
                fields_to_review = []

                if lab_id in existing_by_lab_id:
                    row_num, existing = existing_by_lab_id[lab_id]
                    import_result = "Existing"
                    for col_i, h in enumerate(headers):
                        if h in NEVER_FILLED or h == "Record ID":
                            continue
                        parsed_v = rec.get(h, "")
                        if not parsed_v:
                            continue
                        existing_v = existing.get(h, "")
                        # Where a row came from differs between copies of one
                        # report; it is not a disagreement about the sample.
                        if h in PROVENANCE and existing_v not in (None, ""):
                            continue
                        if existing_v in (None, ""):
                            oil_xml = _set_cell_in_sheet(oil_xml, get_column_letter(col_i + 1), row_num, parsed_v)
                            report.filled_cells += 1
                            updated_cols.append(col_i + 1)
                        else:
                            contradiction = check_measurement_contradiction(existing_v, parsed_v)
                            if contradiction:
                                report.contradictions.append((lab_id, h, existing_v, parsed_v))
                                report.flags.setdefault(lab_id, []).extend(contradiction)
                    record_id = existing.get("Record ID") or f"PDF-{lab_id}"
                else:
                    import_result = "New"
                    record_id = f"PDF-{lab_id}"
                    row_vals = dict(rec)
                    row_vals["Record ID"] = record_id
                    for h in NEVER_FILLED:
                        row_vals[h] = ""
                    new_oil_rows_xml.append(_row_xml(next_oil_row, headers, row_vals))
                    updated_cols = [i + 1 for i, h in enumerate(headers) if row_vals.get(h)]
                    existing_by_lab_id[lab_id] = (next_oil_row, row_vals)  # so a dup within this same batch fills, not re-inserts
                    next_oil_row += 1
                    report.new_rows += 1
                    if rec["_is_history"]:
                        report.history_new.append(lab_id)

                for h in headers:
                    if h in NEVER_FILLED:
                        continue
                    v = rec.get(h, "")
                    if not v and h not in ("Record ID",):
                        existing_v = existing_by_lab_id.get(lab_id, (None, {}))[1].get(h, "")
                        if not existing_v:
                            fields_to_review.append(h)

                new_log_rows_xml.append(_row_xml(next_log_row, IMPORT_LOG_HEADERS, {
                    "Lab ID": lab_id,
                    "Import result": import_result,
                    "Record ID": record_id,
                    "PDF Serial Number": serial or "",
                    "PDF Starting Page": rec.get("_start_page") or "",
                    "PDF Archive Path": archive_path or "",
                    "Report Date (Jalali)": rec.get("_report_date") or "",
                    "Updated column numbers": ", ".join(str(c) for c in updated_cols),
                    "Fields to review": ("Missing: " + ", ".join(fields_to_review)) if fields_to_review else "",
                }))
                next_log_row += 1
                report.import_log_rows += 1

                for m in case.get("meas") or []:
                    i = case.get("samples", []).index(
                        next(s for s in case["samples"] if (s.get("lab_id_hyphenated") or "").replace("-", "") == lab_id)
                    )
                    v = m["vals"][i] if i < len(m["vals"]) else ""
                    if not v:
                        continue
                    if (lab_id, m["label"]) in existing_meas_pairs:
                        continue
                    from .rawdata import _method_unit
                    method, unit = _method_unit(m["label"])
                    new_meas_rows_xml.append(_row_xml(next_meas_row, MEASUREMENTS_HEADERS, {
                        "Lab ID": lab_id,
                        "PDF Serial Number": serial or "",
                        "PDF Starting Page": rec.get("_start_page") or "",
                        "Measurement": m["label"],
                        "Method": method,
                        "Reported unit": unit,
                        "Reported value": v,
                    }))
                    existing_meas_pairs.add((lab_id, m["label"]))
                    next_meas_row += 1
                    report.measurement_rows += 1

        if new_oil_rows_xml:
            oil_xml = _append_rows_to_sheet(oil_xml, new_oil_rows_xml)
            oil_table_xml = _bump_table_ref(oil_table_xml, next_oil_row - 1)
        if new_log_rows_xml:
            log_xml = _append_rows_to_sheet(log_xml, new_log_rows_xml)
            log_table_xml = _bump_table_ref(log_table_xml, next_log_row - 1)
        if new_meas_rows_xml:
            meas_xml = _append_rows_to_sheet(meas_xml, new_meas_rows_xml)
            meas_table_xml = _bump_table_ref(meas_table_xml, next_meas_row - 1)

        replacements = {
            oil_sheet: oil_xml, oil_table: oil_table_xml,
            log_sheet: log_xml, log_table: log_table_xml,
            meas_sheet: meas_xml, meas_table: meas_table_xml,
        }

        fd, tmp_name = tempfile.mkstemp(suffix=".xlsx", dir=str(tracker.parent))
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            with zipfile.ZipFile(tmp_path, "w") as zout:
                for item in zf.infolist():
                    data = zf.read(item.filename)
                    if item.filename in replacements:
                        data = replacements[item.filename].encode("utf-8")
                    zout.writestr(item, data, compress_type=item.compress_type)

            _verify_untouched(tracker, tmp_path, {"Oil samples", "PDF Import Log", "PDF Measurements"})

            from openpyxl import load_workbook
            wbv = load_workbook(tmp_path, data_only=True, read_only=True)
            wsv = wbv["Oil samples"]
            lab_id_col = headers.index("Lab ID") + 1
            new_row_count = sum(
                1 for row in wsv.iter_rows(min_row=4, min_col=lab_id_col, max_col=lab_id_col, values_only=True)
                if row[0] not in (None, "")
            )
            expected_new_count = (len(existing_rows) - sum(1 for r in existing_rows if not r["Lab ID"])) + len(new_oil_rows_xml)
            if new_row_count != expected_new_count:
                raise RuntimeError(
                    f"Oil samples populated-row count after merge ({new_row_count}) does not match "
                    f"expected ({expected_new_count}: {len(existing_rows)} pre-existing + {len(new_oil_rows_xml)} new)"
                )
            wbv.close()
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink()
            raise

    # Replace only after the source zip has been closed. Windows refuses to
    # replace a file that is still open, which caused WinError 5 in CI.
    try:
        os.replace(tmp_path, tracker)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise

    return report
