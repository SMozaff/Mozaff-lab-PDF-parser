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
"""
import json
from dataclasses import dataclass, field
from pathlib import Path

from .archive_guard import checked_workbook

from .asset import resolve_site
from .i18n import explain_error, display_number, tr
from .mapping import sample_records
from .parser import parse_file
from .organizer import CACHE_REL
from .rawdata import _existing_tracker_lab_ids, write_rawdata
from .progress import Event, noop, Cancelled
from .tracker import merge_groups
from .safeio import ReplacementDurabilityError, write_text_atomic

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
        write_text_atomic(self.path, json.dumps(self.data, ensure_ascii=False, indent=1))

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
    with checked_workbook(root / "Index.xlsx", read_only=True) as wb:
        rows = list(wb.active.iter_rows(values_only=True))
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
            emit(Event("extract", tr("error: missing archive file {path}").format(path=archive_rel), index=1, total=total,
                       level="error", outcome="error"))
            raise FileNotFoundError(tr("Index row points to a missing archive file: {path}").format(path=root / archive_rel))
    from .workers import parse_many

    parsed = parse_many([root / a for a in by_archive], "extract", emit, cache_dir=root / CACHE_REL)
    for i, (archive_rel, index_rows) in enumerate(by_archive.items(), 1):
        kind, value = parsed[root / archive_rel]
        if kind == "err":
            emit(Event("extract", tr("error: {name}: {msg}").format(name=archive_rel, msg=explain_error(value)), index=i, total=total,
                       level="error", outcome="error"))
            raise value
        cases, flags = value
        emit(Event("extract", tr("extracted: {path} - {n} case(s)").format(path=archive_rel, n=display_number(len(cases))), index=i, total=total,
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
            tr("No Index.xlsx in {root}. Run step 1 (Organize Inbox) on your "
               "PDFs first, and make sure the working folder is the one where "
               "Organize put them.").format(root=root))
    cases = build_cases(root, progress=progress)
    # Keep flags attached to their source case; a Lab ID may occur in multiple PDFs.
    write_rawdata(root / "RawData.xlsx", cases, tracker_path=tracker_path)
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
    needs_text: bool = False
    page: int = 1  # starting page of the case inside its archived PDF (1-based)
    archive_path: str = ""
    overrides: dict = field(default_factory=dict)
    is_duplicate: bool = False
    sample_index: int = 0  # exact position in case["samples"] / sample_records()


def mark_duplicates(items, cases, fresh_output: bool = False) -> None:
    """Flag every repeat, checking both the file index and the Lab IDs.

    - DUPLICATE_FILE_IN_INDEX: Index.xlsx marked this file's current sample as
      a Lab ID that an earlier file already holds. Not applied when the output
      file is empty (fresh_output): a new file starts with no history.
    - DUPLICATE_ID_IN_BATCH: the same Lab ID appears more than once here. One
      copy stays the original: a current sample before an older-sample copy,
      then the earliest file.
    - ALREADY_IN_TRACKER: the output file already holds the Lab ID. Not treated
      as a duplicate: the row stays usable so its blank cells get filled.
    """
    def indexed(it):
        return not fresh_output and not it.is_history and bool(cases[it.case_index].get("_index_duplicate"))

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
        for sample_index, rec in enumerate(
                sample_records(c, serial=c.get("_serial"), archive_path=c.get("_archive_path"))):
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
                # No reliable key exists yet, so text memory never auto-resolves.
                needs_text="UNMAPPED_GLYPH" in flags,
                page=int(c.get("start") or 1),
                archive_path=c.get("_archive_path") or "",
                sample_index=sample_index,
            ))
    mark_duplicates(items, cases, fresh_output=bool(tracker_path) and not known)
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


def case_overrides(items, case_index):
    """Combine corrections for one case, independently of sample selection.

    A correction belongs to the PDF's top block, not to an individual sample.
    Never silently choose between contradictory values from sibling rows.
    """
    combined = {}
    for item in items:
        if item.case_index != case_index:
            continue
        for key, value in item.overrides.items():
            if key in combined and combined[key] != value:
                raise ValueError(tr("Conflicting corrections for {field} in case {case}. Correct the field before merging.").format(
                    field=tr(key), case=display_number(case_index + 1)))
            combined[key] = value
    return combined


def merge_owners(items, exclude_duplicates=True):
    """The exact selected sample identity that may write each Lab ID."""
    def usable(it):
        return not (exclude_duplicates and it.is_duplicate)

    def writable(it):
        return it.selected and usable(it)

    # Only checked, eligible ReviewItems compete to own a Lab ID. Among checked
    # copies, keep the established order: non-duplicates first, then current
    # samples before history; Python's stable sort preserves input order for
    # remaining ties. The identity is the exact sample position, not just the
    # case: one case may legally contain repeated Lab IDs.
    owner = {}
    for it in sorted((it for it in items if writable(it)),
                     key=lambda i: (i.is_duplicate, i.is_history)):
        owner.setdefault(it.lab_id, (it.case_index, it.sample_index))

    return owner


def merge_items(items, cases, tracker_copy: Path, backups_dir: Path, memory: Memory = None, progress=None,
                exclude_duplicates: bool = True):
    """Merge the selected items in one write.

    exclude_duplicates: rows marked as duplicates are never written. Either way,
    each Lab ID is written from one copy only, so copies cannot contradict.
    Only checked, eligible ReviewItems are candidates; each selected case carries
    the exact sample positions approved for writing.

    The tracker is backed up once and saved once (tracker.merge_groups). Returns a list of
    (serial, archive_path, MergeReport) tuples.
    """
    owner = merge_owners(items, exclude_duplicates)

    def writable(it):
        return it.selected and not (exclude_duplicates and it.is_duplicate)

    # Preflight all participating cases before opening or backing up the
    # workbook. Corrections from another case (even the same Lab ID) never
    # enter the winning case.
    effective = {}
    for case_index, _ in owner.values():
        if case_index not in effective:
            case = cases[case_index]
            eff, unapplied = apply_overrides(case, case_overrides(items, case_index))
            if unapplied:
                raise ValueError(tr("Correction fields not present in case {case}: {fields}").format(
                    case=display_number(case_index + 1), fields=", ".join(map(tr, unapplied))))
            effective[case_index] = eff

    groups = {}
    for it in items:
        # Only the reviewer's selection decides. A selected current sample already in
        # the tracker goes through fill-empty-only (Sec. 6); a selected history sample
        # already in the tracker is skipped by merge_groups itself (Sec. 6 "Older samples").
        if not writable(it):
            continue
        if owner.get(it.lab_id) != (it.case_index, it.sample_index):
            continue
        case = cases[it.case_index]
        eff = dict(effective[it.case_index])
        key = (case["_serial"], case["_archive_path"])
        by_idx = groups.setdefault(key, {})
        selected_indexes = {it.sample_index}
        previous = by_idx.get(it.case_index)
        if previous is not None:
            selected_indexes.update(previous.get("_selected_sample_indexes", ()))
        eff["_selected_sample_indexes"] = selected_indexes
        by_idx[it.case_index] = eff
    emit = progress or noop

    def merged(i, total, serial, archive_path, rep):
        emit(Event("merge", tr("merged: {serial} - new rows {new}, filled cells {filled}").format(
            serial=serial, new=display_number(rep.new_rows), filled=display_number(rep.filled_cells)),
                   index=i, total=total, level="ok", outcome="merged"))

    batch = [(list(by_idx.values()), serial, archive_path)
             for (serial, archive_path), by_idx in groups.items()]
    emit(Event("merge", tr("Merging {n} file(s); the tracker is saved once, at the end").format(n=display_number(len(batch))),
               index=0, total=len(batch)))
    try:
        reports = merge_groups(tracker_copy, batch, backups_dir, progress=merged)
    except ReplacementDurabilityError as exc:
        # The new tracker is already installed; do not claim no write occurred.
        emit(Event("merge", explain_error(exc), level="error", outcome="error"))
        raise
    except Exception as exc:  # noqa: BLE001 - reported, then re-raised
        emit(Event("merge", tr("error: nothing was saved: {msg}").format(msg=explain_error(exc)), level="error", outcome="error"))
        raise
    try:
        emit(Event("merge", tr("Tracker saved"), level="ok"))
    except Cancelled:
        pass  # too late to cancel: the file is already saved
    return reports
