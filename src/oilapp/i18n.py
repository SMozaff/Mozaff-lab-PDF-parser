"""English / Farsi. Source strings are English and double as the keys; Farsi is
in fa.py. The choice is saved in config/ui.json and applied at the next start.
Excel output is never translated."""
import json
from pathlib import Path

from .fa import FA
from .safeio import write_text_atomic

LANGUAGES = {"en": "English", "fa": "فارسی"}
_language = "en"


def language() -> str:
    return _language


def set_language(code: str) -> None:
    global _language
    _language = code if code in LANGUAGES else "en"


def tr(text: str) -> str:
    return FA.get(text, text) if _language == "fa" else text


def display_number(value: int | str) -> str:
    """Format a UI count or step number while leaving data identifiers untouched."""
    text = str(value)
    return text.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")) if _language == "fa" else text


def read_settings(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_setting(path: Path, key: str, value) -> None:
    data = read_settings(path)
    data[key] = value
    write_text_atomic(Path(path), json.dumps(data) + "\n")
