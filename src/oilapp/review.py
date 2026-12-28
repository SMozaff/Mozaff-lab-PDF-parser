"""Stage 2 backend: Verify, Extract, review model, memories, merge (blueprint Sec. 6, 9, 10).

Everything the review window needs lives here so it can be tested without Qt.

Config: <root>/config/memory.json, written atomically:
  {"text": {"<glyph key>": "<typed text>"},
   "asset": {"<site>\\x1f<Code text>": "<asset code>"},
   "tracker_path": "<absolute path to the last-used output .xlsx, or absent>"}

tracker_path ("last output path", superseding the 2026-12-18 "one tracker
forever" note this replaces, per user decision 2026-12-19): there can be
MANY output files over time -- a new one per project, or the same one
appended to repeatedly. This key remembers only the last path used, offered
as a convenient DEFAULT next time, never forced: the UI always asks New file
vs. Existing file on every run, and "Existing file" can point anywhere,
including the real hand-maintained tracker. This is a remembered FILE PATH
only -- it never changes what is written or how (schema, sheet names,
column layout all stay hardcoded in mapping.py/tracker.py, by design, so the
user cannot alter the output structure).

Limits (decisions for the user):
- Text memory is stored but NOT auto-resolved. Only U+FFFD text is available
  in the case dict; the raw CID sequence that Sec. 9 says to key on is lost in
  textdecode.to_unichr. Keying on U+FFFD text would merge different unknown
  glyphs. Auto-resolution needs raw CID capture in textdecode (out of scope
  of the merge stage -- it is parser-layer work; see the project handoff's
  deferred-flags item for CHART_TITLES_NOT_FOUND/RATING_SHAPE_MISMATCH, which
  is the same kind of change).
- Asset memory IS now auto-resolved: merge_items/merge_selected take the
  reviewer's Memory and replay a saved (site, Code text) -> asset code choice,
  but only where resolve_asset_code itself returned nothing (None or
  ASSET_UNMATCHED/ASSET_AMBIGUOUS) -- memory never overrides a match the
  tracker candidates already produced.
- Reviewer overrides apply only to top-level keys already present in the case
  dict (apply_overrides). The review window's table has no per-field edit
  control yet, so nothing currently populates ReviewItem.overrides from user
  input -- the backend plumbing is ready but there is no UI path into it.
"""
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from openpyxl import load_workbook

from .asset import resolve_site
from .mapping import sample_records
from .parser import parse_file
from .rawdata import _existing_tracker_lab_ids, write_rawdata
from .progress import Event, noop
from .tracker import merge_selected

MEMORY_REL = Path("config") / "memory.json"


class Memory:
    def __init__(self, root: Path):
        self.path = Path(root) / MEMORY_REL
        self.data = {"text": {}, "asset": {}, "tracker_path": None, "schema_source": None}
        if self.path.exists():
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            self.data["text"] = dict(loaded.get("text", {}))
            self.data["asset"] = dict(loaded.get("asset", {}))
            self.data["tracker_path"] = loaded.get("tracker_path")
            self.data["schema_source"] = loaded.get("schema_source")

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    # Text memory (Sec. 9). key None means "no reliable key": never stored, never resolved.
    def text_for(self, key):
        if key is None:
            return None
        return self.data["text"].get(key)

    def set_text(self, key, text):
        if key is None:
            raise ValueError("text memory needs a glyph-sequence key")
        self.data["text"][key] = text
        self._save()

    # Asset memory (Sec. 10): (site, Code text) -> asset code.
    @staticmethod
    def _asset_key(site, code):
        return f"{site}\x1f{code}"

    def asset_for(self, site, code):
        if not site or not code:
            return None
        return self.data["asset"].get(self._asset_key(site, code))

    def set_asset(self, site, code, asset_code):
        if not site or not code or not asset_code:
            raise ValueError("asset memory needs site, Code text and asset code")
        self.data["asset"][self._asset_key(site, code)] = asset_code
        self._save()

    # Last output path used: a DEFAULT for the next run's picker, never a
    # forced/sole path (2026-12-19 decision; see module docstring).
    def tracker_path(self):
        p = self.data.get("tracker_path")
        return Path(p) if p else None

    def set_tracker_path(self, path):
        self.data["tracker_path"] = str(path) if path else None
        self._save()

    # Schema source override for "New file" (derive_blank_template): the file
    # whose sheet/table structure is copied when creating a new output. None
    # means "use the bundled default real tracker" (config.DEFAULT_SCHEMA_SOURCE).
    # Set via "Change schema source..." (decision for the user, 2026-12-19).
    def schema_source(self):
        p = self.data.get("schema_source")
        return Path(p) if p else None

    def set_schema_source(self, path):
        self.data["schema_source"] = str(path) if path else None
        self._save()


def build_cases(root: Path, progress=None):
    """Verify + load: every Index row with status Moved, parsed from its archive file.

    Returns a list of case dicts. Each carries _serial, _archive_path, _source_file
    and _flags (the parser's flags for that Lab ID).
    """
    root = Path(root)
    ws = load_workbook(root / "Index.xlsx", read_only=True).active
    rows = list(ws.iter_rows(values_only=True))
    headers = list(rows[0])
    col = {h: headers.index(h) for h in headers}
    by_archive = {}
    for r in rows[1:]:
        status = str(r[col["Status"]] or "")
        if not status.startswith("Moved"):
            continue
        by_archive.setdefault(r[col["Archive path"]], []).append(r)

    cases_out = []
    emit = progress or noop
    total = len(by_archive)
    for archive_rel in by_archive:
        if not (root / archive_rel).exists():
            emit(Event("extract", f"error: missing archive file {archive_rel}", index=1, total=total,
                       level="error", outcome="error"))
            raise FileNotFoundError(f"Index row points to a missing archive file: {root / archive_rel}")
    from .workers import parse_many

    parsed = parse_many([root / a for a in by_archive], "extract", emit)
    for i, (archive_rel, index_rows) in enumerate(by_archive.items(), 1):
        kind, value = parsed[root / archive_rel]
        if kind == "err":
            emit(Event("extract", f"error: {archive_rel}: {value}", index=i, total=total,
                       level="error", outcome="error"))
            raise value
        cases, flags = value
        emit(Event("extract", f"extracted: {archive_rel} - {len(cases)} case(s)", index=i, total=total,
                   level="ok", outcome="extracted"))
        serial_by_lab = {str(r[col["Lab ID"]]): r for r in index_rows}
        for c in cases:
            r = serial_by_lab.get(c["lab_id"])
            if r is None:
                continue  # case in PDF but no Index row: Verify failure, left out
            c = dict(c)
            c["_serial"] = r[col["Serial"]]
            c["_archive_path"] = archive_rel
            c["_source_file"] = r[col["Original file name"]]
            c["_flags"] = list(flags.get(c["lab_id"], []))
            c["_index_duplicate"] = "DUPLICATE_LAB_ID_IN_BATCH" in str(r[col["Status"]])
            cases_out.append(c)
    return cases_out


def extract(root: Path, tracker_path=None, progress=None):
    """Extract: write RawData.xlsx for every archived case. Returns the cases."""
    root = Path(root)
    if not (root / "Index.xlsx").exists():
        raise FileNotFoundError(
            f"No Index.xlsx in {root}. Run step 1 (Organize Inbox) on your "
            "PDFs first, and make sure the working folder is the one where "
            "Organize put them.")
    cases = build_cases(root, progress=progress)
    flags_by_lab = {c["lab_id"]: c["_flags"] for c in cases}
    write_rawdata(root / "RawData.xlsx", cases, tracker_path=tracker_path,
                  flags_by_lab_id=flags_by_lab)
    return cases


@dataclass
class ReviewItem:
    lab_id: str
    case_index: int
    is_history: bool
    already_in_tracker: bool
    flags: list
    selected: bool
    site: str = ""
    code: str = ""
    asset_suggestion: str = ""
    needs_text: bool = False
    page: int = 1  # starting page of the case inside its archived PDF (1-based)
    archive_path: str = ""
    overrides: dict = field(default_factory=dict)
    is_duplicate: bool = False


def mark_duplicates(items, cases) -> None:
    """Flag every repeat, checking both the file index and the Lab IDs.

    - DUPLICATE_FILE_IN_INDEX: Index.xlsx marked this file's current sample as
      a Lab ID that an earlier file already holds.
    - DUPLICATE_ID_IN_BATCH: the same Lab ID appears more than once here. One
      copy stays the original: a current sample before an older-sample copy,
      then the earliest file.
    - ALREADY_IN_TRACKER: the output file already holds the Lab ID. Not treated
      as a duplicate: the row stays usable so its blank cells get filled.
    """
    def indexed(it):
        return not it.is_history and bool(cases[it.case_index].get("_index_duplicate"))

    original = {}
    for it in sorted(items, key=lambda i: (indexed(i), i.is_history)):
        original.setdefault(it.lab_id, it)
    for it in items:
        reasons = []
        if indexed(it):
            reasons.append("DUPLICATE_FILE_IN_INDEX")
        if it.lab_id and original[it.lab_id] is not it:
            reasons.append("DUPLICATE_ID_IN_BATCH")
        if reasons:
            it.is_duplicate = True
            it.selected = False
        if it.already_in_tracker:
            reasons.append("ALREADY_IN_TRACKER")
        it.flags = it.flags + reasons


def build_items(cases, tracker_path=None, memory: Memory = None):
    """One item per sample record (current and older samples), in case order.

    Default selection: current samples are selected, including ones already in
    the tracker so their blank cells get filled (user decision 2026-12-28).
    History samples and duplicates are not pre-selected.
    """
    known = _existing_tracker_lab_ids(tracker_path) if tracker_path else set()
    items = []
    for idx, c in enumerate(cases):
        site = resolve_site(c.get("job_project") or "") or ""
        code = c.get("code") or ""
        for rec in sample_records(c, serial=c.get("_serial"), archive_path=c.get("_archive_path")):
            lab_id = rec["_lab_id"]
            is_history = bool(rec["_is_history"])
            already = lab_id in known
            flags = list(c.get("_flags", []))
            items.append(ReviewItem(
                lab_id=lab_id,
                case_index=idx,
                is_history=is_history,
                already_in_tracker=already,
                flags=flags,
                selected=not is_history,  # current samples: new rows, or fill blanks
                site=site,
                code=code,
                asset_suggestion=(memory.asset_for(site, code) or "") if memory else "",
                # No reliable key exists yet, so text memory never auto-resolves.
                needs_text="UNMAPPED_GLYPH" in flags,
                page=int(c.get("start") or 1),
                archive_path=c.get("_archive_path") or "",
            ))
    mark_duplicates(items, cases)
    return items


def render_page(root: Path, archive_rel: str, page: int, dpi: int = 110) -> bytes:
    """PNG bytes of one page of an archived PDF (PyMuPDF). page is 1-based."""
    import fitz  # imported here so the rest of the module works without PyMuPDF

    with fitz.open(Path(root) / archive_rel) as doc:
        pix = doc[page - 1].get_pixmap(dpi=dpi)
        return pix.tobytes("png")


def apply_overrides(case: dict, overrides: dict) -> tuple[dict, list]:
    """Return (effective case, list of override keys that were not applied)."""
    out = dict(case)
    unapplied = []
    for k, v in overrides.items():
        if k in out:
            out[k] = v
        else:
            unapplied.append(k)
    return out, unapplied


def merge_items(items, cases, tracker_copy: Path, backups_dir: Path, memory: Memory = None, progress=None,
                exclude_duplicates: bool = True):
    """Merge the selected items. One merge per archived file.

    exclude_duplicates: rows marked as duplicates are never written. Either way,
    each Lab ID is written from one copy only, so copies cannot contradict.

    Each merge_selected call makes its own backup (Sec. 11). Returns a list of
    (serial, archive_path, MergeReport) tuples.

    memory, if given, is consulted for asset-memory auto-resolution (Sec. 10):
    a (site, Code text) pair the reviewer has previously confirmed via "Save
    asset choice..." is replayed automatically here, but only where
    resolve_asset_code itself found nothing -- see tracker.merge_selected's
    asset_memory parameter for the exact precedence.
    """
    def usable(it):
        return not (exclude_duplicates and it.is_duplicate)

    picked = {it.case_index for it in items if it.selected and usable(it)}
    owner = {}
    for it in sorted(items, key=lambda i: (not i.selected, i.is_duplicate, i.is_history)):
        if it.case_index in picked and usable(it):
            owner.setdefault(it.lab_id, it.case_index)
    groups = {}
    for it in items:
        # Only the reviewer's selection decides. A selected current sample already in
        # the tracker goes through fill-empty-only (Sec. 6); a selected history sample
        # already in the tracker is skipped by merge_selected itself (Sec. 6 "Older samples").
        if not it.selected or not usable(it):
            continue
        case = cases[it.case_index]
        eff, _ = apply_overrides(case, it.overrides)
        eff["_skip_lab_ids"] = {o.lab_id for o in items
                                if o.case_index == it.case_index and owner.get(o.lab_id) != it.case_index}
        key = (case["_serial"], case["_archive_path"])
        groups.setdefault(key, {})[it.case_index] = eff
    reports = []
    emit = progress or noop
    total = len(groups)
    for i, ((serial, archive_path), by_idx) in enumerate(groups.items(), 1):
        emit(Event("merge", f"Merging {serial} ({archive_path})", index=i, total=total))
        try:
            rep = merge_selected(tracker_copy, list(by_idx.values()), backups_dir,
                                 serial=serial, archive_path=archive_path, asset_memory=memory)
        except Exception as exc:  # noqa: BLE001 - reported per group, then re-raised
            emit(Event("merge", f"error: {serial}: {exc}", index=i, total=total,
                       level="error", outcome="error"))
            raise
        emit(Event("merge", f"merged: {serial} - new rows {rep.new_rows}, filled cells {rep.filled_cells}",
                   index=i, total=total, level="ok", outcome="merged"))
        reports.append((serial, archive_path, rep))
    return reports
