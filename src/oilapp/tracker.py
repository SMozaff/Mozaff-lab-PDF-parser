"""Tracker writer (blueprint Sec. 11 "Writing to the tracker safely").

The tracker is never saved through openpyxl (it can drop charts and metadata);
xlsxio.py rewrites only the sheets named here. 'Oil samples' holds one row per
Lab ID and 'PDF Import Log' one row per write; 'Sample report', 'Machine
history' and 'Machine index' are rebuilt from 'Oil samples' (views.py).

One merge writes the file once, at the very end, so a half-finished merge is
never mistaken for a finished tracker.
"""
import hashlib
import os
import re
import shutil
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .archive_guard import checked_workbook
from .flags import check_measurement_contradiction
from .i18n import tr
from .mapping import OIL_SAMPLES_HEADERS, NEVER_FILLED, sample_records
from .views import OIL_HEADER_ROW, rebuild
from .xlsxio import Book, SheetRow

IMPORT_LOG_HEADERS = [
    "Lab ID", "Import result", "Record ID", "PDF Serial Number", "PDF Starting Page",
    "PDF Archive Path", "Report Date (Jalali)", "Updated column numbers", "Fields to review",
]

PROVENANCE = {"PDF Serial Number", "PDF Starting Page"}


def read_rows(tracker: Path, sheet: str, header_row: int):
    """(headers, rows as {header: value}) with blank rows left out. Read-only."""
    with checked_workbook(tracker, data_only=True, read_only=True) as wb:
        values = wb[sheet].iter_rows(min_row=header_row, values_only=True)
        columns = [(i, str(v)) for i, v in enumerate(next(values)) if v not in (None, "")]
        headers = [h for _, h in columns]
        rows = []
        for row in values:
            record = {h: ("" if i >= len(row) or row[i] is None else row[i]) for i, h in columns}
            if any(v != "" for v in record.values()):
                rows.append(record)
    return headers, rows


def oil_headers(tracker: Path) -> list:
    """The Oil samples header row. Any other layout is refused."""
    found, _ = read_rows(tracker, "Oil samples", OIL_HEADER_ROW)
    _validate_oil_headers(tracker, found)
    return found


def _validate_oil_headers(tracker, found):
    if found != OIL_SAMPLES_HEADERS:
        raise ValueError(
            tr("{name} uses an older or unknown column layout. "
               "Choose 'New file' and import the PDFs again.").format(name=Path(tracker).name)
        )


class DuplicateTrackerLabIDError(ValueError):
    """Existing Oil samples rows do not have unique identities."""


def _lab_id_key(value):
    """Compare numeric integral Excel IDs with their literal decimal text.

    Do not reinterpret textual IDs: leading zeros, whitespace and punctuation
    remain significant. Blank cells do not identify a sample.
    """
    if value in (None, ""):
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _oil_identity_rows(book):
    """Return physical rows and a validated unique Lab ID index."""
    headers, rows = book.read_table("Oil samples", OIL_HEADER_ROW,
                                    identifier_headers=("Lab ID", "Record ID"))
    _validate_oil_headers(book.path, headers)
    by_id = {}
    locations = {}
    for row in rows:
        key = _lab_id_key(row["Lab ID"])
        if key is None:
            continue
        raw = row.raw_cells.get("Lab ID", "")
        match = re.search(r'\br="([A-Z]+[0-9]+)"', raw.split(">", 1)[0])
        ref = match.group(1) if match else tr("row {row}").format(row=row.row_number)
        locations.setdefault(key, []).append(ref)
        by_id.setdefault(key, row)
    duplicates = {key: refs for key, refs in locations.items() if len(refs) > 1}
    if duplicates:
        detail = "; ".join(f"{key!r}: {', '.join(refs)}" for key, refs in duplicates.items())
        raise DuplicateTrackerLabIDError(
            tr("{name}: duplicate Lab IDs in Oil samples ({detail}). "
               "Resolve the duplicate rows in the tracker before retrying.").format(
                name=book.path.name, detail=detail))
    return rows, by_id


def existing_tracker_lab_ids(tracker):
    """Read-only review/RawData lookup using exactly the merge identity rules."""
    oil_headers(tracker)
    _, by_id = _oil_identity_rows(Book(tracker))
    return set(by_id)


def backup(tracker: Path, backup_dir: Path) -> Path:
    """Copy the pre-write version to a newly reserved, never reused name."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{tracker.stem}_{datetime.now():%Y%m%d_%H%M%S}"
    number = 0
    with tracker.open("rb") as source:
        while True:
            suffix = f"_{number}" if number else ""
            dest = backup_dir / f"{stem}{suffix}{tracker.suffix}"
            try:
                # Exclusive creation is the collision decision, not exists():
                # another tracker/process may use this directory concurrently.
                target = dest.open("xb")
            except FileExistsError:
                number += 1
                continue
            break
        try:
            with target:
                shutil.copyfileobj(source, target)
                target.flush()
                os.fsync(target.fileno())
            shutil.copystat(tracker, dest)
        except BaseException:
            # Only remove the reservation made by this call.
            dest.unlink()
            raise
    return dest


def _lock_file(tracker: Path) -> Path:
    return tracker.with_name(f"~${tracker.name}")


class TrackerLockedError(RuntimeError):
    pass


@contextmanager
def _write_lock(tracker: Path):
    """Nonblocking OS lock on a stable sibling, not the replaceable XLSX.

    Keep the sidecar in place even after release: unlinking it could let a
    second process lock a different inode. Closing the handle (including on
    process exit) releases the OS lock. Callers must use the resolved path.
    """
    lock_path = tracker.with_name(f".{tracker.name}.oilapp.lock")
    try:
        handle = lock_path.open("a+b")
    except OSError as exc:
        raise TrackerLockedError(
            tr("Cannot obtain the write lock for {name}: {reason}").format(
                name=tracker.name, reason=exc)) from exc
    with handle:
        try:
            if os.name == "nt":
                import msvcrt
                # Windows permits locking a byte beyond the end of a file.
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise TrackerLockedError(
                tr("Cannot obtain the write lock for {name}; another writer may be active: {reason}").format(
                    name=tracker.name, reason=exc)) from exc
        yield


def _fingerprint(tracker: Path):
    digest = hashlib.sha256()
    with tracker.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.digest()


def _check_unchanged(tracker: Path, expected):
    # Detect external edits, including replacement/deletion, not simply mtime.
    # This is a best-effort check for programs that do not acquire our lock.
    try:
        unchanged = _fingerprint(tracker) == expected
    except OSError:
        unchanged = False
    if not unchanged:
        raise TrackerLockedError(
            tr("{name} changed or became unavailable during the merge. Reload it before retrying.").format(
                name=tracker.name))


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
            tr("{name} appears to be open in Excel (lock file {lock} present)").format(
                name=tracker.name, lock=lf.name)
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
    flags: dict = field(default_factory=dict)  # lab_id -> [flag, ...]
    history_skipped: list = field(default_factory=list)  # lab_ids: history + already in tracker, no write at all
    history_new: list = field(default_factory=list)  # lab_ids: history + new row added, but caller/review must
                                                        # NEVER pre-select these (blueprint Sec. 6 "Older samples":
                                                        # "Not in tracker: imported as a History case (own row at
                                                        # the end of the table). Never pre-selected in review.")


_NUMERIC = {
    h for h in OIL_SAMPLES_HEADERS
    if h.endswith(("(ppm)", "(h)", "(cSt)", "(source unit)", "(source units)", "temperature unspecified)"))
} | {"PDF Starting Page"}


def _number(value):
    """Plain printed numbers become real numbers so Excel can plot and compare
    them. Anything else ("<1", "Negative", a leading zero) stays as printed."""
    if isinstance(value, str) and re.fullmatch(r"-?(0|[1-9]\d*)(\.\d+)?", value):
        return float(value) if "." in value else int(value)
    return value


def _write(book: Book, oil_rows, log_rows):
    old_oil_row_numbers = [
        row.row_number for row in oil_rows if hasattr(row, "row_number")]
    if not oil_rows:
        try:
            _, existing_rows = book.read_table("Oil samples", OIL_HEADER_ROW)
        except ValueError:
            existing_rows = []
        old_oil_row_numbers = [row.row_number for row in existing_rows]
    for r in oil_rows:
        for h in list(r):
            if h in _NUMERIC:
                r[h] = _number(r[h])
    for name, header_row, headers, rows in (
        ("Oil samples", OIL_HEADER_ROW, OIL_SAMPLES_HEADERS, oil_rows),
        ("PDF Import Log", 1, IMPORT_LOG_HEADERS, log_rows),
    ):
        styles = {h: v[1:] for h, v in book.layout(name, header_row).items()}
        cf = []
        if name == "Oil samples":
            cf = [("Lab status", [('OR({c}="Warning",{c}="Critical")', 8),
                                  ('{c}="Caution / Borderline"', 7)])]
        preserved = [r if isinstance(r, SheetRow) else None for r in rows]
        book.set_table(name, header_row, headers,
                       [[r.get(h, "") for h in headers] for r in rows], styles=styles, cf=cf,
                       preserved=preserved if any(preserved) else None)
    rebuild(book, oil_rows, old_oil_row_numbers=old_oil_row_numbers)


def derive_blank_template(source_tracker: Path, dest: Path) -> Path:
    """A new, empty tracker with the same sheets and formatting as source_tracker.
    The source is only read."""
    source_tracker, dest = Path(source_tracker), Path(dest)
    # Use the same lock as a merge targeting this path, while retaining the
    # original return path for callers. Recheck existence at commit time.
    target = dest.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)

    def require_absent():
        if target.exists() or dest.is_symlink():
            raise FileExistsError(tr("refusing to overwrite an existing file: {path}").format(path=dest))

    with _write_lock(target):
        require_absent()
        oil_headers(source_tracker)
        book = Book(source_tracker)
        _write(book, [], [])
        book.save(target, before_replace=require_absent)
    return dest


def merge_groups(tracker: Path, groups, backups_dir: Path, *, progress=None,
                 skip_history_in_tracker=True) -> list:
    """Merge groups of (cases, serial, archive_path) and save the file once.

    Returns [(serial, archive_path, MergeReport)]. Rules (blueprint Sec. 6):
      - Lab ID not in Oil samples: a new row at the end.
      - Lab ID already there: only EMPTY cells are filled. A filled cell that
        disagrees with the PDF is kept and reported as a contradiction.
      - An older (history) sample whose Lab ID is already there is skipped.
    A case may carry `_selected_sample_indexes` (positions in sample_records)
    from review.merge_items; those cases write only the selected sample records.
    Direct callers without that key import every sample record as before.
    A timestamped backup is made after preflight validation of existing rows.
    Nothing is written to the tracker until
    every group has been merged. Errors before replacement leave the file as
    it was (except for independent external edits); a post-replacement
    directory-sync error instead reports that the replacement completed but
    crash durability could not be confirmed. A per-path OS lock covers the
    entire transaction, and a final fingerprint check detects external edits.
    """
    tracker = Path(tracker).resolve()
    with _write_lock(tracker):
        return _merge_locked(tracker, groups, backups_dir, progress, skip_history_in_tracker)


def _merge_locked(tracker, groups, backups_dir, progress, skip_history_in_tracker):
    check_not_locked(tracker)
    expected = _fingerprint(tracker)
    oil_headers(tracker)
    book = Book(tracker)
    _check_unchanged(tracker, expected)
    oil_rows, by_lab_id = _oil_identity_rows(book)
    _, log_rows = book.read_table("PDF Import Log", 1,
                                  identifier_headers=("Lab ID", "Record ID"))
    _check_unchanged(tracker, expected)
    backup(tracker, Path(backups_dir))
    _check_unchanged(tracker, expected)

    reports = []
    for i, (cases, serial, archive_path) in enumerate(groups, 1):
        report = MergeReport()
        for case in cases:
            selected = case.get("_selected_sample_indexes")
            if selected is not None:
                selected = set(selected)
            for index, rec in enumerate(sample_records(case, serial=serial, archive_path=archive_path)):
                if selected is not None and index not in selected:
                    continue
                _merge_record(rec, case, serial, archive_path, oil_rows, log_rows, by_lab_id,
                              report, skip_history_in_tracker)
        reports.append((serial, archive_path, report))
        if progress:
            progress(i, len(groups), serial, archive_path, report)

    _write(book, oil_rows, log_rows)

    def before_replace():
        check_not_locked(tracker)
        _check_unchanged(tracker, expected)

    book.save(tracker, before_replace=before_replace)
    return reports


def merge_selected(tracker: Path, cases, backups_dir: Path, *, serial=None, archive_path=None,
                   skip_history_in_tracker=True) -> MergeReport:
    """merge_groups for a single archived file."""
    return merge_groups(tracker, [(cases, serial, archive_path)], backups_dir,
                        skip_history_in_tracker=skip_history_in_tracker)[0][2]


def _merge_record(rec, case, serial, archive_path, oil_rows, log_rows, by_lab_id, report, skip_history):
    lab_id = rec["_lab_id"]
    if not lab_id or lab_id in case.get("_skip_lab_ids", ()):
        return
    row = by_lab_id.get(lab_id)
    if rec["_is_history"] and skip_history and row is not None:
        report.history_skipped.append(lab_id)
        return
    if not rec.get("Asset code"):
        report.flags.setdefault(lab_id, []).append("ASSET_UNMATCHED")

    updated = []
    if row is None:
        result = "New"
        row = {h: ("" if h in NEVER_FILLED else rec.get(h, "")) for h in OIL_SAMPLES_HEADERS}
        row["Record ID"] = f"PDF-{lab_id}"
        oil_rows.append(row)
        by_lab_id[lab_id] = row
        updated = [i for i, h in enumerate(OIL_SAMPLES_HEADERS, 1) if row[h] != ""]
        report.new_rows += 1
        if rec["_is_history"]:
            report.history_new.append(lab_id)
    else:
        result = "Existing"
        for i, h in enumerate(OIL_SAMPLES_HEADERS, 1):
            parsed = rec.get(h, "")
            if h in NEVER_FILLED or h == "Record ID" or parsed == "":
                continue
            existing = row.get(h, "")
            if existing == "":
                row[h] = parsed
                if hasattr(row, "updated"):
                    row.updated.add(h)
                report.filled_cells += 1
                updated.append(i)
            elif h not in PROVENANCE:  # where a copy came from is not a disagreement
                contradiction = check_measurement_contradiction(str(existing), str(parsed))
                if contradiction:
                    report.contradictions.append((lab_id, h, str(existing), str(parsed)))
                    report.flags.setdefault(lab_id, []).extend(contradiction)

    missing = [h for h in OIL_SAMPLES_HEADERS if h not in NEVER_FILLED and row.get(h, "") == ""]
    log_rows.append({
        "Lab ID": lab_id,
        "Import result": result,
        "Record ID": row.get("Record ID") or f"PDF-{lab_id}",
        "PDF Serial Number": serial or "",
        "PDF Starting Page": rec.get("_start_page") or "",
        "PDF Archive Path": archive_path or "",
        "Report Date (Jalali)": rec.get("_report_date") or "",
        "Updated column numbers": ", ".join(str(c) for c in updated),
        "Fields to review": ("Missing: " + ", ".join(missing)) if missing else "",
    })
    report.import_log_rows += 1
