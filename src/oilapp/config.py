"""Paths and manifest loading."""
import json
import sys
from pathlib import Path


def _default_root() -> Path:
    # In a PyInstaller one-folder build, config/ is bundled inside the
    # _internal data dir next to this file, not at the source repo root
    # (blueprint section 13: config travels with the app).
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parents[2]


ROOT = _default_root()
MANIFEST_PATH = ROOT / "config" / "Oil_Analysis_PDF_Scanning_Manifest.json"


def load_manifest(path: Path = MANIFEST_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)
