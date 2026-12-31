"""Parser entry point: layout + decoding + value rules + flags (manifest v1.2).

parse_file(path) returns (cases, flags_by_lab_id):
  cases: list of case dicts (see layout.parse_case)
  flags: dict Lab ID -> sorted unique flag names across all occurrences
"""
import collections
import re
from . import textdecode
from .layout import SampleAnchorError, run as _run, page_kinds

from .config import load_manifest
from . import flags as F
from .asset import resolve_site as _site

MAN = load_manifest()
_WATER_NEGATIVE = "منفی"
_CAT = {r["label"]: r for r in MAN["measurement_catalog"]["rows"]}
_REQUIRED = MAN["validation"]["required_rows"]
_SAMPLE_ROWS = {label: spec["key"] for label, spec in MAN["sample_columns"]["rows"].items()
                if label != "Lab ID"}  # identity is validated by layout (A08)


def _norm_value(v):
    v = (v or "").strip()
    if v == _WATER_NEGATIVE:
        return "Negative"
    if re.fullmatch(r"%?[\d.]+\s*<<", v):
        return re.sub(r"\s+", "", v)
    return v


def _apply_value_rules(case):
    for m in case["meas"]:
        if m["label"] == "Water":
            m["vals"] = [_norm_value(v) for v in m["vals"]]
    return case


def _case_flags(case):
    out = set()
    out.update(F.check_site(_site(case.get("job_project"))))
    samples = case["samples"]
    if not samples:
        raise SampleAnchorError(f"LAYOUT_NOT_RECOGNISED: page {case.get('start', '?')}, "
                                f"Lab ID {case.get('lab_id', '')!r}: no sample Lab ID anchors")
    # Layout records the exact missing label and omits that field from each
    # sample dict. Promote those diagnostics to the manifest flag; a missing
    # key is also structural evidence, even if the diagnostic was lost.
    # Do not treat a present but empty cell as a missing row.
    diagnostics = set(case.get("flags") or ())
    if any(f"MISSING_ROW {label}" in diagnostics or any(key not in s for s in samples)
           for label, key in _SAMPLE_ROWS.items()):
        out.add("MISSING_REQUIRED_ROW")
    s0 = samples[0]
    out.update(F.check_hours_monotonic([s.get("unit_hours") for s in samples]))
    for s in samples:
        out.update(F.check_date_invalid(s.get("date_sampled")))
        out.update(F.check_date_invalid(s.get("received_date")))
        out.update(F.check_date_invalid(s.get("oil_change_date")))
        out.update(F.check_date_invalid(s.get("analyse_date")))
        out.update(F.check_date_order(s.get("date_sampled"), s.get("received_date"), s.get("oil_change_date")))
    out.update(F.check_top_block_vs_table(case.get("device_hours"), s0.get("unit_hours"),
                                          case.get("oil_hours"), s0.get("oil_hours")))
    letters = list(s0.get("rating") or "")
    out.update(F.check_status_letters(_status_label(case.get("device_status")), letters))
    labels = {m["label"] for m in case["meas"]}
    out.update(F.check_required_rows(labels, _REQUIRED))
    for m in case["meas"]:
        out.update(F.check_unknown_label(m["label"], _CAT))
        for v in m["vals"]:
            if v:
                spec = _CAT.get(m["label"], {})
                out.update(F.check_value(v, numeric=(spec.get("kind") == "number")))
    if any("\ufffd" in str(v) for v in case.values() if isinstance(v, str)):
        out.add("UNMAPPED_GLYPH")
    return sorted(out)


def _status_label(text):
    t = (text or "").strip().lower()
    return {"normal": "Normal", "caution": "Caution", "warning": "Warning"}.get(t, t)


_BRAND = MAN["config_seeds"]["brand_lookup"]
_SECTIONS_REQUIRED = MAN["sections"]["required"]


def _brand_flags(case):
    printed = (case.get("oil_name") or "").strip() or (case.get("oil_producer") or "").strip()
    site = _site(case.get("job_project"))
    for row in _BRAND:
        if row["printed"] == printed and row["site"] in (site, "*"):
            return []
    return ["BRAND_NOT_IN_LOOKUP"] if printed else []


def _section_flags(case):
    titles = {m["title"] for m in case["meas"]}
    return ["MISSING_REQUIRED_SECTION"] if not set(_SECTIONS_REQUIRED[1:]) <= titles else []


def parse_file(path):
    textdecode.install()
    cases = [_apply_value_rules(c) for c in _run(str(path))]
    flags = {}
    seen = collections.Counter(c["lab_id"] for c in cases)
    for c in cases:
        f = set(_case_flags(c)) | set(_brand_flags(c)) | set(_section_flags(c))
        if seen[c["lab_id"]] > 1:
            f.add("DUPLICATE_LAB_ID_IN_FILE")
        flags.setdefault(c["lab_id"], set()).update(f)
    unknown = [i + 1 for i, (k, _) in enumerate(page_kinds(path)) if k == "unknown"]
    if unknown:
        flags.setdefault("__file__", set()).add("UNKNOWN_PAGE")
    dates = {c["report_date"][:7] for c in cases if c.get("report_date")}
    if len(dates) > 1:
        for lab_id in seen:
            flags[lab_id].add("MULTI_DATE_FILE")
    return cases, {lab_id: sorted(names) for lab_id, names in flags.items()}
