"""Source picking: let the user point at individual PDF files, a zip of PDFs,
or a folder of PDFs, and land them in root/Inbox so the existing organize()
pipeline (serials, Archive, Index.xlsx, dedupe-by-SHA256) runs completely
unchanged (user decision, 2026-12-18/19: Archive/Index/serial mechanism
stays; only how files GET INTO Inbox changes).

Nothing here decides anything about parsing, dedup, or the tracker -- it is
purely "take these picked paths, end up with PDFs sitting in Inbox/".
"""
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path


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


def _copy_pdf(src: Path, inbox: Path, result: IntakeResult):
    if src.suffix.lower() != ".pdf":
        result.skipped.append((src.name, "not a .pdf file"))
        return
    dest = _unique_dest(inbox, src.name)
    shutil.copy2(src, dest)
    result.placed.append(dest)


def _extract_zip(src: Path, inbox: Path, result: IntakeResult):
    """Extract only .pdf members, flattened into Inbox (no subfolders kept --
    Inbox is a flat drop zone, same as the manual-drop workflow already was).
    Rejects path traversal (.. or absolute members) defensively, since zip
    contents are untrusted input."""
    try:
        zf = zipfile.ZipFile(src)
    except zipfile.BadZipFile as exc:
        raise IntakeError(f"{src.name}: not a valid zip file") from exc

    with zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            member_path = Path(info.filename)
            if member_path.is_absolute() or ".." in member_path.parts:
                result.skipped.append((info.filename, "unsafe path inside zip, skipped"))
                continue
            if member_path.suffix.lower() != ".pdf":
                result.skipped.append((info.filename, "not a .pdf file"))
                continue
            dest = _unique_dest(inbox, member_path.name)
            with zf.open(info) as fsrc, open(dest, "wb") as fdst:
                shutil.copyfileobj(fsrc, fdst)
            result.placed.append(dest)


def _copy_folder(src: Path, inbox: Path, result: IntakeResult):
    """Non-recursive: only *.pdf directly inside the picked folder, matching
    the existing organize() behaviour of scanning Inbox with a flat glob."""
    for item in sorted(src.iterdir()):
        if item.is_file() and item.suffix.lower() == ".pdf":
            dest = _unique_dest(inbox, item.name)
            shutil.copy2(item, dest)
            result.placed.append(dest)
        elif item.is_file():
            result.skipped.append((item.name, "not a .pdf file"))


def intake_sources(root: Path, sources: list) -> IntakeResult:
    """sources: a list of Path (or str) pointing at PDF files, .zip files,
    and/or folders, in any combination. Copies/extracts PDFs into root/Inbox.
    Never touches organize()'s dedupe/serial/Archive logic -- that still runs
    exactly as before, reading whatever ends up in Inbox.
    """
    root = Path(root)
    inbox = root / "Inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    result = IntakeResult()

    for raw in sources:
        src = Path(raw)
        if not src.exists():
            result.skipped.append((str(src), "does not exist"))
            continue
        if src.is_dir():
            _copy_folder(src, inbox, result)
        elif src.suffix.lower() == ".zip":
            _extract_zip(src, inbox, result)
        elif src.suffix.lower() == ".pdf":
            _copy_pdf(src, inbox, result)
        else:
            result.skipped.append((src.name, "not a .pdf or .zip file or a folder"))

    return result
