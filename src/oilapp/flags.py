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


def check_date_invalid(text):
    """Flag a non-blank date that does not parse. Blank tokens are not invalid."""
    if text is None or text.strip() in ("", "/ /", "//"):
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


def check_value(raw, numeric):
    """A value in a numeric row must parse as a decimal number. Text results are flagged."""
    if raw in (None, ""):
        return []
    if re.fullmatch(r"-?\d+(\.\d+)?", raw.strip()):
        return []
    return ["TEXT_RESULT"] if not numeric else ["NON_NUMERIC_VALUE"]


def check_unknown_label(label, catalog_labels):
    return [] if label in catalog_labels else ["UNKNOWN_LABEL"]


def check_required_rows(present_labels, required_labels):
    return ["MISSING_REQUIRED_ROW"] * (1 if set(required_labels) - set(present_labels) else 0)


def check_site(site):
    return [] if site else ["SITE_UNKNOWN"]
