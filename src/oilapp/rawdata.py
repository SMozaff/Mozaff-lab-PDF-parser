"""Stage 2: RawData.xlsx (Cases, Measurements, Flags). Blueprint Sec. 6 "Extract",
manifest output_schema.

Written with openpyxl (a standard Excel library) -- this is the app's own file,
not the tracker, so blueprint Sec. 11's zip-level byte-preservation rule does
not apply here.

Known, documented gap (do not guess a value for these):
  output_schema.cases_sheet lists "Sample status" and measurements_sheet lists
  "Highlight". Neither has any derivation rule anywhere in the manifest
  (checked derived_fields, ratings, measurement_catalog -- "Sample status" is
  not defined anywhere; "Highlight" is explicitly deferred parser work, see
  manifest "highlights" section and the handoff's open-work item 3,
  CHART_TITLES_NOT_FOUND / RATING_SHAPE_MISMATCH -- the parser does not read
  page colour fills at all yet). Per "never guess, unknown stays blank and is
  flagged": both columns are written, always blank, so RawData.xlsx has the
  exact column set the manifest promises for downstream tooling, but no
  fabricated value is ever put in either cell. "Section" (meas[].title) IS
  available and is written for Measurements -- do not confuse the two.
"""
from openpyxl import Workbook
from openpyxl.utils import get_column_letter

from .config import load_manifest
from .mapping import OIL_SAMPLES_HEADERS, sample_records

_CAT = {r["label"]: r for r in load_manifest()["measurement_catalog"]["rows"]}


def _method_unit(label):
    """(method, unit) for a measurement label, from measurement_catalog (manifest
    already splits these; `meas[]["mu"]` on the parsed case is a single combined
    display string like "ASTM D6595 PPM", not a tuple -- do not try to split that
    string here, use the catalog's own method/unit fields instead)."""
    spec = _CAT.get(label)
    if not spec:
        return "", ""
    return spec.get("method") or "", spec.get("unit") or ""

CASES_FIXED_COLUMNS = [
    "Lab ID", "Is history", "Already in tracker", "Source file", "Source serial",
    "Starting page", "Page count", "Report date (Jalali)", "Code", "Customer name",
    "Job project (decoded)", "Device name (decoded)", "Device producer (decoded)",
    "Device model", "Oil name (decoded)", "Oil producer (decoded)", "Oil type",
    "Oil capacity", "Device status", "Rating Oil", "Rating Wear", "Rating Cont.",
    "Sample status",  # always blank -- see module docstring
    "Advice (decoded)", "Observation (decoded)", "Flags",
]

MEASUREMENTS_COLUMNS = [
    "Lab ID", "PDF Serial Number", "PDF Starting Page", "Measurement", "Method",
    "Reported unit", "Reported value", "Section", "Highlight",  # Highlight always blank
]

FLAGS_COLUMNS = ["Lab ID", "Flag", "Where", "Detail"]


def _existing_tracker_lab_ids(tracker_path):
    """Lab IDs already in the real tracker's Oil samples sheet, for
    "Already in tracker" (Sec. 6, "Older samples"). Read-only; never assumed."""
    if tracker_path is None:
        return set()
    from openpyxl import load_workbook

    wb = load_workbook(tracker_path, data_only=True, read_only=True)
    ws = wb["Oil samples"]
    from .tracker import oil_headers

    col = oil_headers(tracker_path).index("Lab ID") + 1
    ids = set()
    for row in ws.iter_rows(min_row=4, min_col=col, max_col=col, values_only=True):
        v = row[0]
        if v not in (None, ""):
            ids.add(str(v))
    wb.close()
    return ids


def write_rawdata(path, cases, *, serial=None, archive_path=None, source_file=None,
                   tracker_path=None, flags_by_lab_id=None):
    """Build RawData.xlsx fresh at `path` (overwritten if present -- this is the
    app's own file, not the tracker).

    cases: list of case dicts as returned by layout.parse_case / parser.parse_file.
    serial / archive_path: Stage-1 values shared by every case in this PDF file
        (pass per-call if you're writing one PDF's cases at a time; for a
        multi-file batch, call this once per file and merge the workbooks, or
        extend this function to take a list of (case, serial, archive_path)
        tuples -- not needed for the current single-file-at-a-time flow).
    source_file: original PDF file name, for the Cases "Source file" column.
    tracker_path: path to the real tracker, to compute "Already in tracker"
        (Sec. 6). Pass None only when no tracker is available yet (e.g. a dry
        run) -- every row's "Already in tracker" is then left blank, never
        guessed as False.
    flags_by_lab_id: optional {lab_id: [flag, ...]} as produced by
        parser.parse_file's flagging step, for the Flags sheet and the Cases
        "Flags" column.
    """
    flags_by_lab_id = flags_by_lab_id or {}
    known_ids = _existing_tracker_lab_ids(tracker_path) if tracker_path is not None else None

    wb = Workbook()
    ws_cases = wb.active
    ws_cases.title = "Cases"

    # Collect every measurement label actually present across all cases, so the
    # "Measurement (Method, Unit)" extra columns (Sec. 6 "Extract") are stable
    # and no printed value is dropped even if a label is unique to one case.
    extra_cols = []  # list of (label, method, unit) in first-seen order
    seen_extra = set()
    for case in cases:
        for m in case.get("meas") or []:
            method, unit = _method_unit(m["label"])
            key = (m["label"], method, unit)
            if key not in seen_extra:
                seen_extra.add(key)
                extra_cols.append((m["label"], method, unit))

    extra_headers = [f"{label} ({method}, {unit})" for label, method, unit in extra_cols]
    cases_header = CASES_FIXED_COLUMNS + list(OIL_SAMPLES_HEADERS) + extra_headers
    ws_cases.append(cases_header)

    ws_meas = wb.create_sheet("Measurements")
    ws_meas.append(MEASUREMENTS_COLUMNS)

    ws_flags = wb.create_sheet("Flags")
    ws_flags.append(FLAGS_COLUMNS)

    for case in cases:
        lab_id_case = case.get("lab_id") or ""
        # Per-case Stage-1 values (set by review.extract) override the shared ones,
        # so one RawData.xlsx can cover several archived PDFs.
        serial_ = case.get("_serial", serial)
        archive_ = case.get("_archive_path", archive_path)
        source_ = case.get("_source_file", source_file)
        records = sample_records(case, serial=serial_, archive_path=archive_)
        rating_order = ["oil", "wear", "contamination"]

        for rec in records:
            lab_id = rec["_lab_id"]
            is_history = rec["_is_history"]
            already = None if known_ids is None else (lab_id in known_ids)
            ratings = rec.get("_ratings") or {}
            case_flags = flags_by_lab_id.get(lab_id_case) or flags_by_lab_id.get(lab_id) or []

            fixed = [
                lab_id,
                is_history,
                already,
                source_ or "",
                serial_ or "",
                rec.get("_start_page") or "",
                rec.get("_page_count") or "",
                rec.get("_report_date") or "",
                rec.get("_code") or "",
                rec.get("_customer_name") or "",
                rec.get("_job_project") or "",
                rec.get("_device_name") or "",
                rec.get("_device_producer") or "",
                rec.get("_device_model") or "",
                rec.get("_oil_name") or "",
                rec.get("_oil_producer") or "",
                rec.get("Oil grade") if not is_history else "",  # Oil type == Oil grade's source
                rec.get("_oil_capacity") or "",
                rec.get("_device_status") or "",
                ratings.get("oil", ""),
                ratings.get("wear", ""),
                ratings.get("contamination", ""),
                "",  # Sample status -- see module docstring; never guessed
                rec.get("Lab recommendation") if not is_history else "",
                rec.get("_observation") or "",
                ", ".join(sorted(case_flags)) if case_flags else "",
            ]
            row_values = fixed + [rec.get(h, "") for h in OIL_SAMPLES_HEADERS]

            i = records.index(rec)
            extras = []
            for label, method, unit in extra_cols:
                v = ""
                for m in case.get("meas") or []:
                    if m["label"] == label and _method_unit(m["label"]) == (method, unit):
                        v = m["vals"][i] if i < len(m["vals"]) else ""
                        break
                extras.append(v)
            ws_cases.append(row_values + extras)

            for m in case.get("meas") or []:
                v = m["vals"][i] if i < len(m["vals"]) else ""
                if not v:
                    continue
                method, unit = _method_unit(m["label"])
                ws_meas.append([
                    lab_id, serial_ or "", rec.get("_start_page") or "",
                    m["label"], method, unit, v, m.get("title") or "", "",  # Highlight blank
                ])

            for f in sorted(case_flags):
                ws_flags.append([lab_id, f, "", ""])

    for ws in (ws_cases, ws_meas, ws_flags):
        for i, col in enumerate(ws.columns, start=1):
            ws.column_dimensions[get_column_letter(i)].width = 18

    wb.save(path)
    return path
