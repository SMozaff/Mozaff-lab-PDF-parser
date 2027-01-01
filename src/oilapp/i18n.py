"""English / Farsi. Source strings are English and double as the keys; Farsi is
in fa.py. The choice is saved in config/ui.json and can change live.
Excel output is never translated."""
import json
import logging
from pathlib import Path

from .fa import FA
from .safeio import write_text_atomic

LANGUAGES = {"en": "English", "fa": "فارسی"}
_language = "en"
_missing = set()
_logger = logging.getLogger(__name__)


def language() -> str:
    return _language


def set_language(code: str) -> None:
    global _language
    _language = code if isinstance(code, str) and code in LANGUAGES else "en"


def tr(text: str) -> str:
    if _language != "fa":
        return text
    if text in FA:
        return FA[text]
    # Unknown dynamic codes stay visible; missing translations are not silent.
    if text not in _missing:
        _missing.add(text)
        _logger.warning("Missing Farsi translation: %r", text)
    return text


def startup_language(settings: dict, locale_name: str) -> str:
    """Honor explicit preferences; otherwise use Persian only on a Persian OS."""
    saved = settings.get("language")
    if isinstance(saved, str) and saved in LANGUAGES:
        return saved
    return "fa" if locale_name.replace("-", "_").split("_")[0].lower() == "fa" else "en"


def technical_detail(detail) -> str:
    """Mark the unchanged diagnostic as technical rather than translated prose."""
    return tr("Technical details: {detail}").format(detail=detail) if _language == "fa" else str(detail)


def explain_error(error: Exception, *, include_type=False) -> str:
    """Actionable localized guidance; retain original exception text verbatim."""
    detail = f"{type(error).__name__}: {error}" if include_type else str(error)
    if _language != "fa":
        return detail
    name = type(error).__name__
    if name == "ReplacementDurabilityError":
        guidance = tr("The file may already have been replaced. Verify it before retrying.")
    elif name == "TrackerLockedError" or isinstance(error, PermissionError):
        guidance = tr("Check file access and close other programs using the file before retrying.")
    elif name == "DuplicateTrackerLabIDError":
        guidance = tr("The output contains repeated Lab IDs. Resolve them in the workbook before retrying.")
    elif name in ("ArchiveValidationError", "IntakeError", "BadZipFile"):
        guidance = tr("The archive or workbook could not be read safely. Check the source file.")
    elif name == "SampleAnchorError":
        guidance = tr("The report layout or sample identity is unsupported. Check the PDF; it was not imported.")
    elif isinstance(error, FileNotFoundError):
        guidance = tr("Check that the file exists and the correct working folder is selected.")
    elif isinstance(error, FileExistsError):
        guidance = tr("Choose a different file name; an existing file will not be overwritten.")
    else:
        guidance = tr("Check the file and the technical details before retrying.")
    return f"{guidance}\n{technical_detail(detail)}"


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
