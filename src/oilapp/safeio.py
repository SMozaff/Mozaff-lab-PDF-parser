"""Writes that survive a power cut: the old file or the new one, never half."""
import os
import tempfile
from pathlib import Path


def replace_durably(tmp: Path, dest: Path) -> None:
    with open(tmp, "rb+") as f:
        os.fsync(f.fileno())  # data must be on disk before the name points at it
    os.replace(tmp, dest)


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
