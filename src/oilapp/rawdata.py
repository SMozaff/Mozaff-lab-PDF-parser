"""Stage 2: RawData.xlsx (Cases, Flags). Blueprint Sec. 6 "Extract",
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
from .mapping import OIL_SAMPLES_HEADERS, measurement_tracker_columns, sample_records
from .tracker import PROVENANCE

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

FLAGS_COLUMNS = ["Lab ID", "Flag", "Where", "Detail"]


def _existing_tracker_lab_ids(tracker_path):
    """Lab IDs already in the real tracker's Oil samples sheet, for
    "Already in tracker" (Sec. 6, "Older samples"). Read-only; never assumed."""
    if tracker_path is None:
        return set()
    from .tracker import oil_headers
    from .archive_guard import checked_workbook

    col = oil_headers(tracker_path).index("Lab ID") + 1
    ids = set()
    with checked_workbook(tracker_path, data_only=True, read_only=True) as wb:
        ws = wb["Oil samples"]
        for row in ws.iter_rows(min_row=4, min_col=col, max_col=col, values_only=True):
            v = row[0]
            if v not in (None, ""):
                ids.add(str(v))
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
        "Flags" column. Used for plain parser cases; a case carrying its own
        _flags (including an empty list) takes precedence over this mapping.
    """
    flags_by_lab_id = flags_by_lab_id or {}
    known_ids = _existing_tracker_lab_ids(tracker_path) if tracker_path is not None else None

    wb = Workbook()
    ws_cases = wb.active
    ws_cases.title = "Cases"
    ws_flags = wb.create_sheet("Flags")
    ws_flags.append(FLAGS_COLUMNS)

    # One row per Lab ID. A report reprints older samples, so the same Lab ID
    # arrives from several reports: the report that has it as its current sample
    # leads, the others only fill its blanks, and any disagreement is flagged.
    copies = {}
    extra_labels = []  # measurements with no Oil-samples column, in first-seen order
    for case in cases:
        serial_ = case.get("_serial", serial)
        archive_ = case.get("_archive_path", archive_path)
        source_ = case.get("_source_file", source_file)
        for i, rec in enumerate(sample_records(case, serial=serial_, archive_path=archive_)):
            extras = {}
            for m in case.get("meas") or []:
                v = m["vals"][i] if i < len(m["vals"]) else ""
                if v and not measurement_tracker_columns(m["label"]):
                    header = "{} ({}, {})".format(m["label"], *_method_unit(m["label"]))
                    extras[header] = v
                    if header not in extra_labels:
                        extra_labels.append(header)
            flags = case["_flags"] if "_flags" in case else (
                flags_by_lab_id.get(case.get("lab_id") or "")
                or flags_by_lab_id.get(rec["_lab_id"]) or [])
            copies.setdefault(rec["_lab_id"], []).append((rec, extras, set(flags), source_, serial_))

    ws_cases.append(CASES_FIXED_COLUMNS + list(OIL_SAMPLES_HEADERS) + extra_labels)
    for lab_id, found in copies.items():
        found.sort(key=lambda c: c[0]["_is_history"])
        rec, extras, flags, source_, serial_ = found[0]
        ratings = rec.get("_ratings") or {}
        is_history = rec["_is_history"]
        fixed = [
            lab_id,
            is_history,
            None if known_ids is None else (lab_id in known_ids),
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
        ]
        values = {h: rec.get(h, "") for h in OIL_SAMPLES_HEADERS}
        extras = dict(extras)
        differ = []
        for other, other_extras, other_flags, _, _ in found[1:]:
            flags |= other_flags
            for target, source in ((values, {h: other.get(h, "") for h in OIL_SAMPLES_HEADERS}),
                                   (extras, other_extras)):
                for h, v in source.items():
                    if v == "" or h in PROVENANCE or h == "Lab status":
                        continue
                    if target.get(h, "") == "":
                        target[h] = v
                    elif str(target[h]) != str(v):
                        differ.append((h, str(target[h]), str(v)))
        for h, kept, seen in dict.fromkeys(differ):
            flags.add("MEASUREMENT_CONTRADICTION")
            ws_flags.append([lab_id, "MEASUREMENT_CONTRADICTION", h, f"kept {kept}; another report says {seen}"])
        for f in sorted(flags - {"MEASUREMENT_CONTRADICTION"}):
            ws_flags.append([lab_id, f, "", ""])
        ws_cases.append(fixed + [", ".join(sorted(flags))]
                        + [values[h] for h in OIL_SAMPLES_HEADERS]
                        + [extras.get(h, "") for h in extra_labels])

    for ws in (ws_cases, ws_flags):
        for i, col in enumerate(ws.columns, start=1):
            ws.column_dimensions[get_column_letter(i)].width = 18

    wb.save(path)
    return path
