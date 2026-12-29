"""Parsed PDFs saved to disk, keyed by file content.

Build review reuses what Organize already parsed, and a run that was cancelled
or lost power continues from the last finished file. The key includes the
parser's own build, so an updated app parses everything again.
"""
import hashlib
import json
import os
import sys
from functools import lru_cache
from pathlib import Path

from .safeio import write_text_atomic


@lru_cache(maxsize=None)
def _build_stamp() -> str:
    h = hashlib.sha256()
    if getattr(sys, "frozen", False):  # packaged app: any new build is a new file
        info = os.stat(sys.executable)
        h.update(f"{info.st_size}:{info.st_mtime_ns}".encode())
    else:
        from .config import ROOT

        for path in sorted(Path(__file__).parent.glob("*.py")) + sorted((ROOT / "config").glob("*.json")):
            if path.name != "memory.json":
                h.update(path.read_bytes())
    return h.hexdigest()[:16]


def _file(cache_dir: Path, pdf: Path) -> Path:
    h = hashlib.sha256()
    with open(pdf, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return Path(cache_dir) / f"{h.hexdigest()}-{_build_stamp()}.json"


def load(cache_dir: Path, pdf: Path):
    """(cases, flags), or None when there is nothing usable."""
    try:
        data = json.loads(_file(cache_dir, pdf).read_text(encoding="utf-8"))
        return data["cases"], data["flags"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def store(cache_dir: Path, pdf: Path, value) -> None:
    """Best effort: a result that cannot be saved is just parsed again later."""
    try:
        cases, flags = value
        write_text_atomic(_file(cache_dir, pdf),
                          json.dumps({"cases": cases, "flags": flags}, ensure_ascii=False))
    except (OSError, TypeError, ValueError):
        pass
