"""Stage 2 review backend tests. Real example PDFs and a tmp copy of the real tracker."""
import hashlib
import shutil
from pathlib import Path

import pytest

from oilapp.organizer import organize
from oilapp.tracker import derive_blank_template
from oilapp.review import Memory, apply_overrides, build_items, extract, merge_items

REPO = Path(__file__).resolve().parent.parent
EXAMPLES = REPO / "examples"
TRACKER = REPO / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx"
PDF_A = EXAMPLES / "d19-6504_261107_202710.pdf"
PDF_B = EXAMPLES / "کانساران آنومالی 6504_261107_202813.pdf"


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_tracker_path_persists_across_memory_instances(tmp_path):
    m = Memory(tmp_path)
    assert m.tracker_path() is None
    m.set_tracker_path(TRACKER)
    again = Memory(tmp_path)  # new instance reads the saved file
    assert again.tracker_path() == TRACKER


def test_text_memory_stores_but_never_resolves_without_a_key(tmp_path):
    m = Memory(tmp_path)
    m.set_text("glyph-seq-1", "نمونه")
    assert Memory(tmp_path).text_for("glyph-seq-1") == "نمونه"
    assert m.text_for(None) is None  # no reliable key: never auto-resolves
    with pytest.raises(ValueError):
        m.set_text(None, "x")


def test_apply_overrides_reports_keys_not_in_case():
    eff, unapplied = apply_overrides({"device_name": "A"}, {"device_name": "B", "bogus": "C"})
    assert eff["device_name"] == "B"
    assert unapplied == ["bogus"]


def test_pipeline_selection_defaults_and_merge_leaves_committed_tracker_untouched(tmp_path):
    root = tmp_path / "OilApp"
    (root / "Inbox").mkdir(parents=True)
    shutil.copy(PDF_A, root / "Inbox" / "a.pdf")
    shutil.copy(PDF_B, root / "Inbox" / "b.pdf")
    organize(root)

    # An output file that already holds the current samples, so both paths run.
    filled = derive_blank_template(TRACKER, tmp_path / "filled.xlsx")
    seed = extract(root, tracker_path=filled)
    for case in seed:
        case["samples"] = case["samples"][:1]  # older samples stay new to the file
    merge_items(build_items(seed, tracker_path=filled), seed, filled, tmp_path / "SeedBackups",
                exclude_duplicates=False)

    cases = extract(root, tracker_path=filled)
    assert (root / "RawData.xlsx").exists()
    assert cases, "expected archived cases"

    items = build_items(cases, tracker_path=filled, memory=Memory(root))
    assert items
    for it in items:
        if it.is_history or it.is_duplicate:
            assert not it.selected, f"{it.lab_id} must not be pre-selected"
        else:
            assert it.selected

    # Current samples already in the file are pre-selected so blanks get filled.
    # Start from nothing ticked. The reviewer's choices are simulated here:
    # one history sample not in the tracker (must become a new row) and one current
    # sample already in the tracker (fill-empty path only).
    for it in items:
        it.selected = False
    new_history = next(it for it in items if it.is_history and not it.already_in_tracker)
    in_tracker_current = next(it for it in items if not it.is_history and it.already_in_tracker)
    new_history.selected = True
    in_tracker_current.selected = True

    committed_before = _sha(TRACKER)
    tracker_copy = tmp_path / "tracker_copy.xlsx"
    shutil.copy(filled, tracker_copy)
    reports = merge_items(items, cases, tracker_copy, tmp_path / "Backups")

    assert _sha(TRACKER) == committed_before, "committed tracker must never be modified"
    assert any((tmp_path / "Backups").iterdir()), "every merge is preceded by a backup"
    assert reports, "selected items must produce at least one merge"
    merged_history = [h for _, _, rep in reports for h in rep.history_new]
    assert new_history.lab_id in merged_history
    # Every merged group carries its Stage-1 serial and archive path.
    for serial, archive_path, _rep in reports:
        assert serial.startswith("OA-") and archive_path.startswith("Archive/")
