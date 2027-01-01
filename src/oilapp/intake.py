"""Source picking: let the user point at individual PDF files, a zip of PDFs,
or a folder of PDFs, and land them in root/Inbox so the existing organize()
pipeline (serials, Archive, Index.xlsx, dedupe-by-SHA256) runs completely
unchanged (user decision, 2026-12-18/19: Archive/Index/serial mechanism
stays; only how files GET INTO Inbox changes).

Nothing here decides anything about parsing, dedup, or the tracker -- it is
purely "take these picked paths, end up with PDFs sitting in Inbox/".
"""
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .archive_guard import ArchiveValidationError, checked_archive
from .progress import Event, noop, check_cancelled
from .i18n import tr


class IntakeError(RuntimeError):
    """Raised when a picked source cannot be safely placed in Inbox."""


@dataclass
class IntakeResult:
    placed: list = field(default_factory=list)   # Path objects, inside Inbox
    skipped: list = field(default_factory=list)  # (name, reason) tuples


def _unique_dest(folder: Path, name: str) -> Path:
    dest = folder / name
    stem, suffix = Path(name).stem, Path(name).suffix
    i = 1
    while dest.exists():
        dest = folder / f"{stem} ({i}){suffix}"
        i += 1
    return dest


def _write_pdf(dest: Path, fill):
    """Write under a temporary name first, so a half-copied PDF is never seen."""
    part = dest.with_name(dest.name + ".part")
    try:
        fill(part)
        os.replace(part, dest)
    finally:
        if part.exists():
            part.unlink()


def _skip(result, name, reason, emit):
    result.skipped.append((name, reason))
    emit(Event("intake", reason, level="warn", outcome="skipped", item=name, reason=reason))


def _copy_pdf(src: Path, inbox: Path, result: IntakeResult, emit=noop):
    if src.suffix.lower() != ".pdf":
        _skip(result, src.name, tr("not a .pdf file"), emit)
        return
    dest = _unique_dest(inbox, src.name)
    _write_pdf(dest, lambda part: shutil.copy2(src, part))
    result.placed.append(dest)
    emit(Event("intake", tr("added: {name}").format(name=dest.name), level="ok", outcome="added", item=dest.name))


def _extract_zip(src: Path, inbox: Path, result: IntakeResult, emit=noop):
    """Extract only .pdf members, flattened into Inbox (no subfolders kept --
    Inbox is a flat drop zone, same as the manual-drop workflow already was).
    Rejects path traversal (.. or absolute members) defensively, since zip
    contents are untrusted input."""
    try:
        with checked_archive(src, workbook=False) as (_, zf):
            for info in zf.infolist():
                check_cancelled(emit)
                if info.is_dir():
                    continue
                member_path = Path(info.filename)
                if member_path.is_absolute() or ".." in member_path.parts:
                    _skip(result, info.filename, tr("unsafe path inside zip, skipped"), emit)
                    continue
                if member_path.suffix.lower() != ".pdf":
                    _skip(result, info.filename, tr("not a .pdf file"), emit)
                    continue
                dest = _unique_dest(inbox, member_path.name)
                def unzip(part, info=info):
                    with zf.open(info) as fsrc, open(part, "wb") as fdst:
                        shutil.copyfileobj(fsrc, fdst)

                _write_pdf(dest, unzip)
                result.placed.append(dest)
                emit(Event("intake", tr("added: {name}").format(name=dest.name), level="ok", outcome="added", item=dest.name))

    except ArchiveValidationError as exc:
        raise IntakeError(str(exc)) from exc


def _copy_folder(src: Path, inbox: Path, result: IntakeResult, emit=noop):
    """Non-recursive: only *.pdf directly inside the picked folder, matching
    the existing organize() behaviour of scanning Inbox with a flat glob."""
    for item in sorted(src.iterdir()):
        check_cancelled(emit)
        if item.is_file() and item.suffix.lower() == ".pdf":
            dest = _unique_dest(inbox, item.name)
            _write_pdf(dest, lambda part, item=item: shutil.copy2(item, part))
            result.placed.append(dest)
            emit(Event("intake", tr("added: {name}").format(name=dest.name), level="ok", outcome="added", item=dest.name))
        elif item.is_file():
            _skip(result, item.name, tr("not a .pdf file"), emit)


def intake_sources(root: Path, sources: list, progress=None) -> IntakeResult:
    """sources: a list of Path (or str) pointing at PDF files, .zip files,
    and/or folders, in any combination. Copies/extracts PDFs into root/Inbox.
    Never touches organize()'s dedupe/serial/Archive logic -- that still runs
    exactly as before, reading whatever ends up in Inbox.
    """
    root = Path(root)
    inbox = root / "Inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    result = IntakeResult()
    emit = progress or noop

    for raw in sources:
        check_cancelled(emit)
        src = Path(raw)
        if not src.exists():
            _skip(result, str(src), tr("does not exist"), emit)
            continue
        if src.is_dir():
            _copy_folder(src, inbox, result, emit)
        elif src.suffix.lower() == ".zip":
            _extract_zip(src, inbox, result, emit)
        elif src.suffix.lower() == ".pdf":
            _copy_pdf(src, inbox, result, emit)
        else:
            _skip(result, src.name, tr("not a .pdf or .zip file or a folder"), emit)

    return result
