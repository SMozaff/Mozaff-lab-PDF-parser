"""Stage 1 organizer tests. Run against tmp copies of real example PDFs."""
import json
import shutil
from pathlib import Path

import pytest
from openpyxl import load_workbook

from oilapp.organizer import OrganizeError, organize

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
PDF_A = EXAMPLES / "d19-6504_261107_202710.pdf"
PDF_B = EXAMPLES / "کانساران آنومالی 6504_261107_202813.pdf"


def _index_rows(root):
    ws = load_workbook(root / "Index.xlsx", read_only=True).active
    rows = list(ws.iter_rows(values_only=True))
    return rows[0], rows[1:]


def _counter(root):
    return json.loads((root / "config" / "serial_counter.json").read_text(encoding="utf-8"))["next"]


def _drop(root, src, name):
    inbox = root / "Inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    shutil.copy(src, inbox / name)


def test_serial_counter_never_reused_across_runs(tmp_path):
    root = tmp_path / "OilApp"
    _drop(root, PDF_A, "run1.pdf")
    first = organize(root)
    assert [r.action for r in first] == ["moved"]
    assert first[0].serial == "OA-000001"
    assert _counter(root) == 2

    _drop(root, PDF_B, "run2.pdf")
    second = organize(root)
    assert [r.action for r in second] == ["moved"]
    assert second[0].serial == "OA-000002"
    assert _counter(root) == 3

    # A run with nothing to do must not advance the counter.
    assert organize(root) == []
    assert _counter(root) == 3


def test_archive_path_uses_jalali_month_folder_and_serial(tmp_path):
    root = tmp_path / "OilApp"
    _drop(root, PDF_A, "a.pdf")
    res = organize(root)[0]
    assert res.archive_path == "Archive/1405-08/OA-000001.pdf"
    assert (root / "Archive" / "1405-08" / "OA-000001.pdf").exists()
    assert not (root / "Inbox" / "a.pdf").exists()


def test_index_rows_appended_with_moved_status(tmp_path):
    root = tmp_path / "OilApp"
    _drop(root, PDF_A, "a.pdf")
    organize(root)
    headers, rows = _index_rows(root)
    assert headers[0] == "Lab ID" and headers[-1] == "Status"
    assert len(rows) >= 1
    status_col = headers.index("Status")
    serial_col = headers.index("Serial")
    lab_col = headers.index("Lab ID")
    for r in rows:
        assert r[serial_col] == "OA-000001"
        assert r[status_col].startswith("Moved")
        assert len(r[lab_col]) == 8 and r[lab_col].isdigit()


def test_duplicate_hash_moved_to_duplicates_and_not_reserialed(tmp_path):
    root = tmp_path / "OilApp"
    _drop(root, PDF_A, "first.pdf")
    organize(root)
    rows_before = len(_index_rows(root)[1])
    counter_before = _counter(root)

    _drop(root, PDF_A, "same_content.pdf")
    res = organize(root)
    assert [r.action for r in res] == ["duplicate"]
    assert (root / "Inbox" / "Duplicates" / "same_content.pdf").exists()
    assert len(_index_rows(root)[1]) == rows_before
    assert _counter(root) == counter_before


def test_corrupt_counter_fails_closed_and_leaves_file_in_inbox(tmp_path):
    root = tmp_path / "OilApp"
    (root / "config").mkdir(parents=True)
    (root / "config" / "serial_counter.json").write_text("{not json", encoding="utf-8")
    _drop(root, PDF_A, "a.pdf")
    with pytest.raises(OrganizeError):
        organize(root)
    assert (root / "Inbox" / "a.pdf").exists()
    assert (root / "config" / "serial_counter.json").read_text(encoding="utf-8") == "{not json"
