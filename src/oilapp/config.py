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
    # A regular wheel contains a private, read-only resource tree. Editable
    # installs still resolve the original checkout's files.
    package_resources = Path(__file__).resolve().parent / "_resources"
    if package_resources.is_dir():
        return package_resources
    return Path(__file__).resolve().parents[2]


ROOT = _default_root()
MANIFEST_PATH = ROOT / "config" / "Oil_Analysis_PDF_Scanning_Manifest.json"

# Default schema SOURCE for "New file" (oilapp.tracker.derive_blank_template):
# the real tracker, bundled read-only purely to copy its sheet/table
# structure from -- never written to, never the user's own data. The user
# can override this with a different schema file via Memory.schema_source
# (decision for the user, 2026-12-19): "by default and by change in the
# settings we must be able to change it and apply the new file and give it
# the reshaped one."
DEFAULT_SCHEMA_SOURCE = ROOT / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx"


def load_manifest(path: Path = MANIFEST_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)

# Product identity shown in the window title, splash and About dialog.
# APP_VERSION is kept in step with pyproject.toml by hand.
APP_NAME = "Mozaff PDF Parser"
APP_VERSION = "0.1.0"
