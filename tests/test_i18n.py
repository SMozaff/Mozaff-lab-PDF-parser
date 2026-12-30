"""Every on-screen string has Farsi text; the language choice persists."""
import ast
import string
from pathlib import Path

from oilapp import flag_guide, i18n
from oilapp.fa import FA

SRC = Path(__file__).resolve().parents[1] / "src" / "oilapp"


def _fields(text):
    return sorted(f for _, f, _, _ in string.Formatter().parse(text) if f is not None)


def test_every_literal_passed_to_tr_has_farsi():
    missing = [(p.name, n.args[0].value)
               for p in SRC.rglob("*.py") for n in ast.walk(ast.parse(p.read_text(encoding="utf-8")))
               if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "tr"
               and n.args and isinstance(n.args[0], ast.Constant) and n.args[0].value not in FA]
    assert not missing


def test_flag_guide_has_farsi():
    texts = [t for title, rows in flag_guide.GROUPS for t in [title, *(x for r in rows for x in r[1:])]]
    texts += [t for row in flag_guide.FILE_OUTCOMES for t in row] + [flag_guide.NOT_SHOWN]
    assert [t for t in texts if t not in FA] == []


def test_placeholders_match():
    assert [k for k, v in FA.items() if _fields(k) != _fields(v)] == []


def test_switching_and_saving(tmp_path):
    path = tmp_path / "config" / "ui.json"
    i18n.save_setting(path, "first_run_done", True)
    i18n.save_setting(path, "language", "fa")
    assert i18n.read_settings(path) == {"first_run_done": True, "language": "fa"}
    try:
        i18n.set_language("fa")
        assert i18n.tr("Close") == "بستن"
        assert "اقدام پیشنهادی" in flag_guide.describe("DUPLICATE_ID_IN_BATCH")
        assert "DUPLICATE_ID_IN_BATCH" in flag_guide.search_markdown("تكراري")
        assert "DATE_ORDER" in flag_guide.search_markdown("نمونه گيري")
        assert i18n.tr("current") == "جاری"
        assert i18n.tr("history") == "سابقه"
        assert "خانه‌های پرشده" in i18n.tr("merged: {serial} - new rows {new}, filled cells {filled}")
        assert i18n.display_number(12) == "۱۲"
    finally:
        i18n.set_language("en")
    assert i18n.tr("Close") == "Close"
