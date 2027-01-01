"""Stage 1: Organize (blueprint Sec. 5).

Layout under a root folder (blueprint Sec. 4):
  Inbox/            raw PDFs dropped here
  Inbox/Duplicates/ files whose SHA-256 is already in Index.xlsx
  Archive/YYYY-MM/OA-NNNNNN.pdf
  Index.xlsx        append-only, one row per case
  config/serial_counter.json

Deviation from Sec. 5.7 (decision for the user): Sec. 5.7 asks for Pending
rows before the move and Moved rows after it. indexer.py intentionally has no
update function (append-only), so this module appends each case's row ONCE,
after the move succeeds, with status "Moved". A crash before the move leaves
no index rows and the file stays in Inbox; the next run processes it again
(the serial already consumed is a gap, never reused). No "Pending" rows exist.

Serial counter: read and incremented BEFORE the move, persisted atomically,
so a serial is never handed out twice even across runs or crashes.
"""
import datetime
import hashlib
import json
import os
import re
import shutil
from collections import Counter
from .flag_guide import explain_file
from .i18n import explain_error, display_number, tr
from .progress import Event, noop
from dataclasses import dataclass, field
from pathlib import Path

from .archive_guard import checked_workbook

from .indexer import append_index_rows
from .parser import parse_file
from .layout import SampleAnchorError
from .safeio import ReplacementDurabilityError, write_text_atomic

_JALALI_DATE = re.compile(r"^(\d{4})/(\d{2})/(\d{2})$")
COUNTER_REL = Path("config") / "serial_counter.json"
CACHE_REL = Path("config") / "parse_cache"


class OrganizeError(RuntimeError):
    """Raised when the counter file is corrupt or an archive target exists."""


@dataclass
class FileResult:
    name: str
    action: str  # "moved", "duplicate", "held", "error"
    detail: str = ""
    serial: str = ""
    archive_path: str = ""
    flags: list = field(default_factory=list)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_counter(root: Path) -> int:
    p = root / COUNTER_REL
    if not p.exists():
        return 1
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        nxt = int(data["next"])
    except (ValueError, KeyError, TypeError) as exc:
        # Fail closed: never silently restart numbering.
        raise OrganizeError(tr("serial counter unreadable, not overwriting: {path}").format(path=p)) from exc
    if nxt < 1:
        raise OrganizeError(tr("serial counter invalid, not overwriting: {path}").format(path=p))
    return nxt


def _write_counter(root: Path, nxt: int) -> None:
    p = root / COUNTER_REL
    write_text_atomic(p, json.dumps({"next": nxt}))


def next_serial(root: Path) -> str:
    """Return the next OA-NNNNNN and persist the incremented counter."""
    n = _read_counter(root)
    _write_counter(root, n + 1)
    return f"OA-{n:06d}"


def _index_state(index_path: Path):
    """Return (sha256 set, lab_id set) of existing Index.xlsx rows."""
    shas, labs = set(), set()
    if not index_path.exists():
        return shas, labs
    with checked_workbook(index_path, read_only=True) as wb:
        ws = wb.active
        headers = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
        lab_col = headers.index("Lab ID")
        sha_col = headers.index("SHA-256")
        for row in ws.iter_rows(min_row=2, values_only=True):
            if row[sha_col]:
                shas.add(str(row[sha_col]))
            if row[lab_col]:
                labs.add(str(row[lab_col]))
    return shas, labs


def _month_folder(jalali_date: str) -> str:
    m = _JALALI_DATE.match(jalali_date or "")
    if not m:
        raise ValueError(tr("report date not a Jalali date: {date}").format(date=repr(jalali_date)))
    return f"{m.group(1)}-{m.group(2)}"


def _unique_dest(folder: Path, name: str) -> Path:
    dest = folder / name
    stem, suffix = Path(name).stem, Path(name).suffix
    i = 1
    while dest.exists():
        dest = folder / f"{stem} ({i}){suffix}"
        i += 1
    return dest


def recover_unindexed(root: Path) -> list:
    """A power cut between moving a PDF into Archive and writing its Index rows
    would hide that file for good. Put such files back into Inbox."""
    root = Path(root)
    known = set()
    index_path = root / "Index.xlsx"
    if index_path.exists():
        with checked_workbook(index_path, read_only=True) as wb:
            rows = wb.active.iter_rows(values_only=True)
            col = list(next(rows)).index("Archive path")
            known = {str(r[col]) for r in rows if r[col]}
    back = []
    for src in sorted((root / "Archive").rglob("*.pdf")):
        if src.relative_to(root).as_posix() not in known:
            dest = _unique_dest(root / "Inbox", src.name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dest))
            back.append(dest.name)
    return back


def organize(root: Path, now=None, progress=None) -> list:
    """Process every PDF in root/Inbox. Returns one FileResult per file.

    Never overwrites an archived file. Files that cannot be placed safely
    (no cases, unreadable date, duplicate Lab ID inside the file) stay in Inbox
    and are reported as "held" or "error".
    """
    root = Path(root)
    inbox = root / "Inbox"
    archive = root / "Archive"
    index_path = root / "Index.xlsx"
    now = now or datetime.datetime.now()
    results = []
    emit = progress or noop

    inbox.mkdir(parents=True, exist_ok=True)
    for name in recover_unindexed(root):
        emit(Event("organize", tr("recovered after an interrupted run: {name}").format(name=name), level="warn"))
    existing_shas, existing_labs = _index_state(index_path)
    pdfs = sorted(inbox.glob("*.pdf"))
    total = len(pdfs)

    # Parse every Inbox PDF in worker processes first (the slow part); the loop
    # below stays sequential because it moves files and appends to Index.xlsx.
    from .workers import parse_many

    parsed = parse_many(pdfs, "organize", emit, cache_dir=root / CACHE_REL)

    def add(fr):
        results.append(fr)
        level = {"moved": "ok", "duplicate": "warn", "held": "warn"}.get(fr.action, "error")
        emit(Event("organize", f"{tr(fr.action)}: {fr.name} - {fr.detail}".rstrip(" -"),
                   index=i, total=total, level=level, outcome=fr.action, item=fr.name,
                   reason="" if fr.action == "moved" else explain_file(fr.action, fr.detail)))

    for i, src in enumerate(pdfs, 1):
        emit(Event("organize", tr("Checking {name}").format(name=src.name), index=i, total=total))
        try:
            sha = _sha256(src)
            size = src.stat().st_size

            if sha in existing_shas:
                dup_dir = inbox / "Duplicates"
                dup_dir.mkdir(exist_ok=True)
                shutil.move(str(src), str(_unique_dest(dup_dir, src.name)))
                add(FileResult(src.name, "duplicate", tr("SHA-256 already in Index")))
                continue

            kind, value = parsed[src]
            if kind == "err":
                raise value
            cases, _flags = value
            if not cases:
                add(FileResult(src.name, "held", tr("no cases found")))
                continue

            lab_counts = Counter(c["lab_id"] for c in cases)
            dup_in_file = [k for k, v in lab_counts.items() if v > 1]
            if dup_in_file:
                add(FileResult(
                    src.name, "held", "DUPLICATE_LAB_ID_IN_FILE: " + ", ".join(dup_in_file)))
                continue

            folders = set()
            for c in cases:
                folders.add(_month_folder(c.get("report_date")))
            first_folder = _month_folder(cases[0].get("report_date"))
            file_flags = []
            if len(folders) > 1:
                file_flags.append("MULTI_DATE_FILE")

            serial = next_serial(root)
            folder_path = archive / first_folder
            folder_path.mkdir(parents=True, exist_ok=True)
            dest = folder_path / f"{serial}.pdf"
            if dest.exists():
                raise OrganizeError(tr("archive target already exists, not overwriting: {path}").format(path=dest))
            archive_rel = f"Archive/{first_folder}/{serial}.pdf"

            shutil.move(str(src), str(dest))

            rows = []
            for c in cases:
                row_flags = list(file_flags)
                if c["lab_id"] in existing_labs:
                    row_flags.append("DUPLICATE_LAB_ID_IN_BATCH")
                status = "; ".join(["Moved"] + row_flags)
                rows.append({
                    "Lab ID": c["lab_id"],
                    "Serial": serial,
                    "Starting page": c.get("start", ""),
                    "Page count": c.get("pages", ""),
                    "Archive path": archive_rel,
                    "Report date (Jalali)": c.get("report_date", ""),
                    "Original file name": src.name,
                    "File size": size,
                    "SHA-256": sha,
                    "Time": now.strftime("%Y-%m-%d %H:%M:%S"),
                    "Status": status,
                })
            append_index_rows(index_path, rows)

            existing_shas.add(sha)
            existing_labs.update(c["lab_id"] for c in cases)
            add(FileResult(
                src.name, "moved", tr("{n} case(s)").format(n=display_number(len(cases))), serial, archive_rel, file_flags))
        except (OrganizeError, ReplacementDurabilityError):
            # A counter/index replacement may already be visible. Stop rather
            # than continue with stale in-memory index state or retry a write.
            raise
        except SampleAnchorError as exc:
            add(FileResult(src.name, "held", str(exc)))
        except Exception as exc:  # noqa: BLE001 - report per file, keep going
            add(FileResult(src.name, "error", explain_error(exc, include_type=True)))

    return results


def start_over(root: Path, now=None) -> list:
    """Undo Organize: move every archived PDF back to Inbox under its original
    name and set Index.xlsx aside (renamed, never deleted), so the same files
    can be organized again. Output files and the serial counter are not touched.
    Returns the names now waiting in Inbox."""
    root = Path(root)
    now = now or datetime.datetime.now()
    index_path = root / "Index.xlsx"
    names = {}
    if index_path.exists():
        with checked_workbook(index_path, read_only=True) as wb:
            rows = wb.active.iter_rows(values_only=True)
            headers = list(next(rows))
            path_col, name_col = headers.index("Archive path"), headers.index("Original file name")
            names = {str(r[path_col]): str(r[name_col]) for r in rows if r[path_col] and r[name_col]}

    inbox = root / "Inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    moved = []
    for src in sorted((root / "Archive").rglob("*.pdf")):
        # Path(...).name: an edited Index must not send a file outside Inbox.
        name = Path(names.get(src.relative_to(root).as_posix(), src.name)).name
        dest = _unique_dest(inbox, name)
        shutil.move(str(src), str(dest))
        moved.append(dest.name)
    # Last, so an interrupted run can simply be repeated.
    if index_path.exists():
        os.replace(index_path, _unique_dest(root, f"Index_{now:%Y%m%d_%H%M%S}.xlsx"))
    return moved
