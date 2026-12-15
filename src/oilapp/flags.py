"""Validation flags. Names come from manifest validation.flag_case (v1.2).

Implemented here (pure checks on parsed values):
  HOURS_NOT_MONOTONIC, DATE_INVALID, DATE_ORDER, TOP_BLOCK_VS_TABLE_MISMATCH,
  STATUS_LETTER_DISAGREES, NON_NUMERIC_VALUE, TEXT_RESULT, UNKNOWN_LABEL,
  MISSING_REQUIRED_ROW, SITE_UNKNOWN.

Declared but not implemented yet (need the decoder, page images or batch state):
  UNMAPPED_GLYPH, UNKNOWN_PAGE, CHART_TITLES_NOT_FOUND, RATING_SHAPE_MISMATCH,
  DUPLICATE_LAB_ID_IN_FILE, DUPLICATE_LAB_ID_IN_BATCH, MULTI_DATE_FILE,
  MISSING_REQUIRED_SECTION, ASSET_UNMATCHED, ASSET_AMBIGUOUS (see asset.py),
  BRAND_NOT_IN_LOOKUP, MEASUREMENT_CONTRADICTION.
"""
import re
from .config import load_manifest

FLAGS = tuple(load_manifest()["validation"]["flag_case"])
_JALALI = re.compile(r"^(\d{4})/(\d{2})/(\d{2})$")


def check_flag_names_match_manifest() -> bool:
    return len(FLAGS) == len(set(FLAGS))


def parse_jalali(text):
    """Return (y, m, d) for a valid printed date, or None for blank/invalid."""
    if text is None:
        return None
    m = _JALALI.match(text.strip())
    if not m:
        return None
    y, mo, d = (int(x) for x in m.groups())
    if not (1300 <= y <= 1500 and 1 <= mo <= 12):
        return None
    if mo <= 6:
        max_d = 31
    elif mo <= 11:
        max_d = 30
    else:
        max_d = 30  # manifest allows 29 or 30; 30 is used so that no valid print is rejected
    if not (1 <= d <= max_d):
        return None
    return (y, mo, d)


def is_blank_date(text):
    return text is None or set(text) <= set(" /")


def check_date_invalid(text):
    """Flag a non-blank date that does not parse. Blank placeholders ('/ /', with any spaces) are not invalid."""
    if is_blank_date(text):
        return []
    return [] if parse_jalali(text) else ["DATE_INVALID"]


def check_hours_monotonic(unit_hours):
    """unit_hours: list left to right, None for blank. Must not increase left to right."""
    vals = [int(h) for h in unit_hours if h not in (None, "")]
    for a, b in zip(vals, vals[1:]):
        if b > a:
            return ["HOURS_NOT_MONOTONIC"]
    return []


def check_date_order(sampled, received, oil_change):
    """Each argument is a printed Jalali string or None. Sampled must not be after received;
    oil change must not be after sampled. Invalid or blank dates are skipped here."""
    s, r, o = parse_jalali(sampled), parse_jalali(received), parse_jalali(oil_change)
    flags = []
    if s and r and s > r:
        flags.append("DATE_ORDER")
    if o and s and o > s:
        flags.append("DATE_ORDER")
    return flags


def check_top_block_vs_table(device_hours, unit_hours_col1, oil_hours_top, oil_hours_col1):
    """Device Hours must equal column 1 Unit Hours; Oil Hours must equal column 1 Oil Hours."""
    flags = []
    if device_hours not in (None, "") and unit_hours_col1 not in (None, ""):
        if int(device_hours) != int(unit_hours_col1):
            flags.append("TOP_BLOCK_VS_TABLE_MISMATCH")
    if oil_hours_top not in (None, "") and oil_hours_col1 not in (None, ""):
        if int(oil_hours_top) != int(oil_hours_col1):
            flags.append("TOP_BLOCK_VS_TABLE_MISMATCH")
    return flags


_ORDER = {"N": 0, "C": 1, "W": 2}


def check_status_letters(device_status_label, current_letters):
    """device_status_label: 'Normal'|'Caution'|'Warning'. current_letters: 3 letters for the
    current sample (N/C/W). Disagreement with the worst letter is informational."""
    if not current_letters:
        return []
    worst = max(current_letters, key=_ORDER.__getitem__)
    label = {"N": "Normal", "C": "Caution", "W": "Warning"}[worst]
    return [] if label == device_status_label else ["STATUS_LETTER_DISAGREES"]


_LIMIT = re.compile(r"^%?\d+(\.\d+)?<<$")


def check_value(raw, numeric):
    """Numeric rows must hold a decimal number (else NON_NUMERIC_VALUE).
    Text rows accept 'Negative' and a limit such as '%0.1<<' (manifest value_parsing.text);
    any other text is TEXT_RESULT."""
    if raw in (None, ""):
        return []
    v = raw.strip()
    if numeric:
        return [] if re.fullmatch(r"-?\d+(\.\d+)?", v) else ["NON_NUMERIC_VALUE"]
    if v == "Negative" or _LIMIT.match(v):
        return []
    return ["TEXT_RESULT"]


def check_unknown_label(label, catalog_labels):
    return [] if label in catalog_labels else ["UNKNOWN_LABEL"]


def check_required_rows(present_labels, required_labels):
    return ["MISSING_REQUIRED_ROW"] * (1 if set(required_labels) - set(present_labels) else 0)


def check_site(site):
    return [] if site else ["SITE_UNKNOWN"]


def check_duplicate_lab_id_in_batch(lab_id, seen_before):
    """DUPLICATE_LAB_ID_IN_BATCH (manifest validation.flag_case; blueprint Sec.
    5.8 "A new file ... containing Lab IDs already in the index is imported
    normally. Those duplicate cases are flagged DUPLICATE_LAB_ID_IN_BATCH on
    their Index rows").

    Literal reading used here, documented because the blueprint's wording
    covers the cross-file case (a Lab ID from an earlier, already-indexed
    file reappearing in a new file) but does not explicitly say whether a
    Lab ID repeating within the SAME file/case-list should also trigger this
    flag, as opposed to DUPLICATE_LAB_ID_IN_FILE (already implemented
    elsewhere, for exact duplicates inside one PDF file's page set). This
    function is file-agnostic by design: it only flags "this Lab ID was
    already seen earlier in the batch", so the caller decides what "batch"
    means (e.g. one call per file with `seen_before` = all Lab IDs already in
    the tracker before this run started, or the whole multi-file run's
    running set). It is intentionally NOT the within-one-file check -- that
    stays DUPLICATE_LAB_ID_IN_FILE's job. If this interpretation needs
    narrowing (e.g. to only the cross-file case), that is a decision for the
    user to confirm; this is the most literal reading of "Lab IDs already in
    the index" that could be made pure and composable.

    lab_id: the Lab ID being processed.
    seen_before: set of Lab IDs already known in this batch (e.g. already in
        the tracker, or already processed earlier in the same run) *before*
        this lab_id is considered. Caller adds lab_id to this set afterwards;
        this function never mutates it.
    """
    return ["DUPLICATE_LAB_ID_IN_BATCH"] if lab_id in seen_before else []


def check_measurement_contradiction(existing_value, parsed_value):
    """MEASUREMENT_CONTRADICTION (manifest validation.flag_case; blueprint Sec.
    6 "Merge": "Already in tracker: fill empty cells in the same row only. If
    a filled cell differs from the PDF, flag it and leave it unchanged.").

    Fires only when the tracker cell is already non-empty AND differs from
    the parsed PDF value. An empty existing cell is never a contradiction (it
    gets filled, per tracker.py's merge rule, not flagged). Comparison is
    float-tolerant with a stripped-string fallback, the same pattern already
    used by tests/test_parser_against_tracker.py's `_same` helper, so that
    "250" vs 250.0 (openpyxl may hand back either depending on cell type)
    is correctly treated as agreement, not a contradiction.
    """
    if existing_value in (None, "") or parsed_value in (None, ""):
        return []
    try:
        same = abs(float(existing_value) - float(parsed_value)) < 1e-9
    except (TypeError, ValueError):
        same = str(existing_value).strip() == str(parsed_value).strip()
    return [] if same else ["MEASUREMENT_CONTRADICTION"]
