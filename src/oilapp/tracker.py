"""Tracker writer. Safety rules only for now (blueprint section 11).

Writing is not implemented. Before any write the tracker must be backed up, Excel must not hold the file open, and writes go to a temp file then replace.
"""
import shutil
from datetime import datetime
from pathlib import Path


def backup(tracker: Path, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    dest = backup_dir / f"{tracker.stem}_{datetime.now():%Y%m%d_%H%M%S}{tracker.suffix}"
    shutil.copy2(tracker, dest)
    return dest


def merge_selected(tracker: Path, cases):
    raise NotImplementedError("tracker merge not implemented (blueprint section 11)")
