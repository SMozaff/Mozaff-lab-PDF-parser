"""Asset code resolution (manifest derived_fields.asset_resolution) and site lookup.

Rule: filters apply in order. A filter that matches exactly one candidate narrows to it.
A filter that matches none (or several) leaves the set unchanged.
After both filters: one candidate -> fill; more than one -> ASSET_AMBIGUOUS;
ASSET_UNMATCHED only when the unit filter itself yields no candidate.
"""
import re

from .config import load_manifest

_SITES = load_manifest()["config_seeds"]["site_lookup"]["rows"]


def resolve_site(job_project):
    """Site name from Job Project text, via config_seeds.site_lookup token-set matching.
    Shared by parser.py (flagging) and tracker.py (Oil samples column C)."""
    if not job_project:
        return None
    toks = set(job_project.split())
    for row in _SITES:
        if set(row["tokens"]) <= toks:
            return row["site"]
    return None


def _tokens(code):
    return [t for t in re.split(r"[-\s]+", code) if t]


def _norm_num(tok):
    return tok.lstrip("0") or "0"


def code_parts(code):
    """manifest derived_fields.code_parts: split top_block.code at '-', drop a
    trailing 'ENG' token, first numeric token = unit, a second numeric token
    (if any) = model. Returns {'unit': str|None, 'model': str|None}."""
    if not code:
        return {"unit": None, "model": None}
    toks = [t for t in code.split("-") if t]
    if toks and toks[-1] == "ENG":
        toks = toks[:-1]
    if toks:
        toks = toks[1:]  # drop customer prefix (first token)
    nums = [t for t in toks if t.isdigit()]
    return {"unit": nums[0] if nums else None, "model": nums[1] if len(nums) > 1 else None}


def model_digits(model_text):
    """manifest derived_fields.model_digits: digits of the printed model
    (PC850-8 -> '850', 'GD 825 A-2' -> '825', HD785-7 -> '785', 1250-11 -> '1250').
    Rule as given: the first run of digits in the text."""
    if not model_text:
        return None
    m = re.search(r"\d+", model_text)
    return m.group(0) if m else None


def resolve_asset(unit, model_priority, candidates):
    """
    unit: unit number string from the Code, e.g. '2'.
    model_priority: list of model-digit strings to try in order, e.g. [pdf_model, code_model].
    candidates: tracker asset codes at the same site, e.g. ['850-2', '2-850'].
    Returns (asset_code_or_None, flag_or_None).
    """
    unit_set = [c for c in candidates if any(_norm_num(t) == _norm_num(unit) for t in _tokens(c))]
    if not unit_set:
        return None, "ASSET_UNMATCHED"
    current = unit_set
    for model in model_priority:
        if not model:
            continue
        hits = [c for c in current if any(_norm_num(t) == _norm_num(model) for t in _tokens(c)
                                          if _norm_num(t) != _norm_num(unit))]
        if len(hits) == 1:
            current = hits
            break
    if len(current) == 1:
        return current[0], None
    return None, "ASSET_AMBIGUOUS"
