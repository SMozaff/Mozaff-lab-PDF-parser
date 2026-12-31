"""Atomic replacement with file and, on POSIX, directory synchronization.

The caller supplies a completed temporary file in the destination directory.
On platforms without portable directory fsync (notably Windows) only file
synchronization and atomic replacement are provided. This does not guarantee
crash durability on every filesystem, or persist newly created ancestors.
"""
import os
import tempfile
from pathlib import Path


_SYNC_DIRECTORIES = os.name == "posix"


class ReplacementDurabilityError(OSError):
    """Replacement completed, but persistence of its directory entry is unconfirmed."""


def replace_durably(tmp: Path, dest: Path, *, before_replace=None) -> None:
    """Optionally check a precondition after file sync, just before replacement."""
    tmp, dest = Path(tmp), Path(dest)
    if tmp.parent.resolve() != dest.parent.resolve():
        raise ValueError("temporary and destination files must be in the same directory")

    with open(tmp, "rb+") as f:
        os.fsync(f.fileno())  # data must be on disk before the name points at it

    if not _SYNC_DIRECTORIES:
        if before_replace is not None:
            before_replace()
        os.replace(tmp, dest)
        return

    # Open the directory before replacing: failures to obtain its descriptor
    # must leave the existing destination untouched. O_DIRECTORY is not
    # available on every POSIX platform.
    directory_fd = os.open(dest.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    replaced = False
    try:
        try:
            if before_replace is not None:
                before_replace()
            os.replace(tmp, dest)
            replaced = True
            os.fsync(directory_fd)  # persist the rename, not just file contents
        finally:
            os.close(directory_fd)
    except OSError as exc:
        if replaced:
            raise ReplacementDurabilityError(
                f"{dest}: replacement completed, but directory synchronization failed; "
                f"crash durability is unconfirmed. Verify the destination before retrying: {exc}"
            ) from exc
        raise


def write_text_atomic(dest: Path, text: str) -> None:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(suffix=".tmp", dir=str(dest.parent))
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        replace_durably(tmp, dest)
    finally:
        if tmp.exists():
            tmp.unlink()
