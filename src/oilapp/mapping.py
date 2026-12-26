"""Case -> Oil-samples-row mapping (blueprint Sec. 8, manifest derived_fields/ratings/measurement_catalog).

Shared by rawdata.py (always writes a fresh row per sample record) and tracker.py
(uses the same row shape to fill/compare against the real tracker). Never writes
to the tracker itself -- this module only builds plain dicts keyed by the 45
"Oil samples" column headers (plus a few extra bookkeeping keys prefixed with
"_").

One `case` (as returned by layout.parse_case / parser.parse_file) fans out into
1-4 "sample records", per derived_fields.sample_records:
  - samples[0] (current): gets top-block, advice, observation, device status,
    and its own rating letters. Is history = False.
  - samples[1:] (history, up to 3 more): the sample-table fields for that
    column and that column's own rating letters, plus the machine's details
    (Producer, Equipment description, Sampling system). Is history = True.

Columns intentionally left blank for every PDF-derived row (blueprint Sec. 8):
Service interval (h), Source actions, Latest retained per asset/system,
General Remarks.
"""
from .asset import resolve_site, resolve_asset, code_parts, model_digits
from .config import load_manifest

MAN = load_manifest()
_BRAND = MAN["config_seeds"]["brand_lookup"]
_STATUS_TEXT = MAN["ratings"]["tracker_status_text"]
_MARK_ORDER = MAN["ratings"]["mark_order"]  # ['oil', 'wear', 'contamination']
_CAT = {r["label"]: r for r in MAN["measurement_catalog"]["rows"]}

# Oil samples header order, A-AS (45 columns; "Producer" added 2026-12-26). Source of truth: the real
# tracker's OilSampleRegister table, verified identical to blueprint Sec. 8.
OIL_SAMPLES_HEADERS = [
    "Record ID", "Lab status", "Site", "Asset code", "Producer", "Sampling system",
    "Sample date (Jalali)", "SMR at sample (h)", "Oil hours at sample (h)",
    "Service interval (h)", "Lab ID", "Oil grade", "Oil brand",
    "Fe (ppm)", "Cr (ppm)", "Pb (ppm)", "Cu (ppm)", "Sn (ppm)", "Al (ppm)",
    "Ni (ppm)", "Na (ppm)", "K (ppm)", "Si (ppm)", "PQ (source unit)",
    "Viscosity 40 C (cSt)", "Viscosity 100 C (cSt)", "TAN (source unit)",
    "TBN (source unit)", "Soot (source unit)", "Water test",
    "Oil top-up (source units)", "Oil change date (Jalali)",
    "Analysis date (Jalali)", "Bottle ID", "Equipment description",
    "Fuel contamination", "Lab recommendation", "Source actions",
    "Latest retained per asset/system",
    "Viscosity (source temperature unspecified)", "General Remarks",
    "PDF Serial Number", "PDF Starting Page", "PDF Archive Path",
    "PDF Report Date (Jalali)",
]

# Never written for a PDF-derived row (blueprint Sec. 8: "not filled").
NEVER_FILLED = {
    "Service interval (h)",
    "Source actions",
    "Latest retained per asset/system",
    "General Remarks",
}


def _equipment_description(case):
    name = (case.get("device_name") or "").strip()
    model = (case.get("device_model") or "").strip()
    return f"{name} {model}".strip() if model else name


def _oil_brand(case, site):
    """manifest top_block.oil_brand_rule, verbatim."""
    printed = (case.get("oil_name") or "").strip() or (case.get("oil_producer") or "").strip()
    if not printed:
        return "", False
    for row in _BRAND:
        if row["printed"] == printed and row["site"] == site:
            return row["brand"], True
    for row in _BRAND:
        if row["printed"] == printed and row["site"] == "*":
            return row["brand"], True
    return printed, False  # BRAND_NOT_IN_LOOKUP territory; caller may flag


def _rating_letters(raw):
    """samples[i]['rating'] is a string of up to 3 letters in mark_order
    (oil, wear, contamination) sequence, per manifest ratings.rule."""
    raw = raw or ""
    out = {}
    for i, key in enumerate(_MARK_ORDER):
        out[key] = raw[i] if i < len(raw) else ""
    return out


def _lab_status(is_history, device_status, rating_letters):
    """manifest ratings.lab_status_rule."""
    if not is_history:
        label = {"normal": "Normal", "caution": "Caution", "warning": "Warning"}.get(
            (device_status or "").strip().lower(), ""
        )
        return _STATUS_TEXT.get(label, "")
    worst = ""
    order = {"N": 0, "C": 1, "W": 2}
    for v in rating_letters.values():
        if v and (worst == "" or order.get(v, -1) > order.get(worst, -1)):
            worst = v
    return _STATUS_TEXT.get(worst, "")


def measurement_tracker_columns(label):
    """List of Oil-samples column headers a measurement label writes to (may be
    0, 1 or 2 -- e.g. Viscosity @ 100 C writes two columns), per
    measurement_catalog.rows[].tracker_columns."""
    spec = _CAT.get(label)
    return list(spec.get("tracker_columns") or []) if spec else []


def resolve_asset_code(case, tracker_candidates):
    """manifest derived_fields.asset_resolution, wired to a live case.
    tracker_candidates: existing Oil-samples 'Asset code' values at this case's
    site (caller reads these from the real tracker -- this function never
    invents or guesses them).
    Returns (asset_code_or_None, flag_or_None)."""
    parts = code_parts(case.get("code"))
    unit = parts["unit"]
    if not unit:
        return None, "ASSET_UNMATCHED"
    priority = [model_digits(case.get("device_model")), parts["model"]]
    return resolve_asset(unit, priority, tracker_candidates)


def choose_asset_code(case, tracker_candidates, remembered=None):
    """Asset code for a case: (code_or_empty, flag_or_None).

    1. The exact PDF Code, if the file already holds it.
    2. A matching short code from the file (e.g. "02-375").
    3. The reviewer's remembered choice.
    4. A machine new to the file gets the full PDF Code (user decision 2026-12-26).
    Ambiguous matches stay blank and flagged.
    """
    code = (case.get("code") or "").strip()
    if code and code in tracker_candidates:
        return code, None
    # Full PDF codes of OTHER machines must not take part in token matching.
    prefix = code.split("-")[0] + "-" if "-" in code else None
    short = [c for c in tracker_candidates if not (prefix and c.startswith(prefix))]
    asset, flag = resolve_asset_code(case, short)
    if asset:
        return asset, None
    if remembered:
        return remembered, None
    if flag == "ASSET_AMBIGUOUS" or not code:
        return "", flag
    return code, None


def sample_records(case, *, serial, archive_path):
    """Fan a parsed case out into one dict per sample column (1-4), each keyed
    by the Oil-samples headers plus bookkeeping keys:
      _is_history (bool), _lab_id (str, 8-digit no-hyphen), _flags (set, caller-merged in)

    Values are the already-decoded/normalized strings or numbers coming out of
    the parser; this function does not invent or guess any value -- a field
    with nothing to put in it is left as "" (never written to the tracker; see
    tracker.py's fill-empty-only rule) rather than defaulted.
    """
    samples = case.get("samples") or []
    meas = case.get("meas") or []
    records = []
    job_project = case.get("job_project")
    site = resolve_site(job_project)

    for i, s in enumerate(samples):
        is_history = i > 0
        lab_id = (s.get("lab_id_hyphenated") or "").replace("-", "")
        rating_letters = _rating_letters(s.get("rating"))
        rec = {h: "" for h in OIL_SAMPLES_HEADERS}

        rec["Record ID"] = f"PDF-{lab_id}" if lab_id else ""
        rec["Lab ID"] = lab_id
        rec["Site"] = site or ""
        rec["Sample date (Jalali)"] = s.get("date_sampled") or ""
        rec["SMR at sample (h)"] = s.get("unit_hours") or ""
        rec["Oil hours at sample (h)"] = s.get("oil_hours") or ""
        rec["Oil top-up (source units)"] = s.get("oil_added") or "0"  # blank -> 0, closed decision
        rec["Oil change date (Jalali)"] = s.get("oil_change_date") or ""
        rec["Analysis date (Jalali)"] = s.get("analyse_date") or ""
        rec["Bottle ID"] = s.get("bottle_id") or ""
        rec["Lab status"] = _lab_status(is_history, case.get("device_status"), rating_letters)
        # NOTE: Oil/Wear/Cont. rating letters have NO Oil-samples tracker column
        # (blueprint Sec. 8: ratings live only in RawData.xlsx's Cases sheet).
        # They are returned separately below as rec["_ratings"] for the RawData
        # writer to use; never written into the tracker row itself.
        rec["_ratings"] = rating_letters

        # Same machine for every sample in the case (user decision 2026-12-26);
        # hours stay each sample's own.
        rec["Producer"] = case.get("device_producer") or ""
        rec["Sampling system"] = case.get("sample_port") or ""
        rec["Equipment description"] = _equipment_description(case)

        if not is_history:
            rec["Oil grade"] = case.get("oil_type") or ""
            brand, _in_lookup = _oil_brand(case, site)
            rec["Oil brand"] = brand
            rec["Lab recommendation"] = case.get("advice") or ""
            # "Fuel contamination" (col AI) is filled only if a fuel measurement
            # label appears in meas (blueprint Sec. 8); it is NOT the printed
            # Observation text. Observation has no tracker column at all and
            # stays in RawData only (blueprint Sec. 8, col AN note). Handled by
            # the generic measurement loop below if/when such a label exists in
            # measurement_catalog; nothing is written here from `observation`.

        for m in meas:
            v = m["vals"][i] if i < len(m["vals"]) else ""
            if not v:
                continue
            for col in measurement_tracker_columns(m["label"]):
                rec[col] = v

        rec["PDF Serial Number"] = serial or ""
        rec["PDF Starting Page"] = case.get("start") or ""
        rec["PDF Archive Path"] = archive_path or ""
        rec["PDF Report Date (Jalali)"] = case.get("report_date") or ""

        for col in NEVER_FILLED:
            rec[col] = ""

        rec["_is_history"] = is_history
        rec["_lab_id"] = lab_id
        rec["_site"] = site
        # RawData.xlsx's Cases sheet wants these even though Oil-samples has no
        # column for them (blueprint Sec. 8 notes + output_schema.cases_sheet).
        rec["_code"] = case.get("code") if not is_history else ""
        rec["_customer_name"] = case.get("customer_name") if not is_history else ""
        rec["_job_project"] = job_project if not is_history else ""
        rec["_device_name"] = case.get("device_name") if not is_history else ""
        rec["_device_producer"] = case.get("device_producer") if not is_history else ""
        rec["_device_model"] = case.get("device_model") if not is_history else ""
        rec["_oil_name"] = case.get("oil_name") if not is_history else ""
        rec["_oil_producer"] = case.get("oil_producer") if not is_history else ""
        rec["_oil_capacity"] = case.get("oil_capacity") if not is_history else ""
        rec["_device_status"] = case.get("device_status") if not is_history else ""
        rec["_observation"] = case.get("observation") if not is_history else ""
        rec["_report_date"] = case.get("report_date")
        rec["_start_page"] = case.get("start")
        rec["_page_count"] = case.get("pages")
        records.append(rec)

    return records
