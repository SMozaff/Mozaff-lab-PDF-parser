import json
import shutil
from pathlib import Path

import pytest

from oilapp import parsecache
from oilapp.organizer import organize
from oilapp.parser import parse_file
from oilapp.progress import Cancelled
from oilapp.review import build_cases
from oilapp.workers import parse_many

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
PDFS = sorted(EXAMPLES.glob("*.pdf"))


def _inbox(root, n):
    (root / "Inbox").mkdir(parents=True)
    for pdf in PDFS[:n]:
        shutil.copy(pdf, root / "Inbox" / pdf.name)


def test_cached_result_equals_a_fresh_parse(tmp_path):
    for pdf in PDFS:
        fresh = parse_file(pdf)
        parsecache.store(tmp_path, pdf, fresh)
        assert parsecache.load(tmp_path, pdf) == fresh


def test_damaged_cache_is_parsed_again(tmp_path):
    parsecache.store(tmp_path, PDFS[0], parse_file(PDFS[0]))
    next(tmp_path.glob("*.json")).write_text("{half")
    assert parsecache.load(tmp_path, PDFS[0]) is None


def test_build_review_does_not_parse_again(tmp_path):
    _inbox(tmp_path, 2)
    organize(tmp_path)
    messages = []
    assert build_cases(tmp_path, progress=lambda e: messages.append(e.message))
    assert sum(m.startswith("already parsed") for m in messages) == 2
    assert not any(m.startswith("parsed:") for m in messages)


def test_cancel_keeps_finished_parses(tmp_path):
    def stop(_event):
        raise Cancelled()

    with pytest.raises(Cancelled):
        parse_many(PDFS[:3], "extract", stop, cache_dir=tmp_path)
    assert len(list(tmp_path.glob("*.json"))) >= 1


def test_cancel_during_organize_can_be_resumed(tmp_path):
    _inbox(tmp_path, 3)

    def stop_after_first_move(event):
        if event.outcome == "moved":
            raise Cancelled()

    with pytest.raises(Cancelled):
        organize(tmp_path, progress=stop_after_first_move)
    assert [r.action for r in organize(tmp_path)] == ["moved", "moved"]
    assert len({c["_serial"] for c in build_cases(tmp_path)}) == 3


def test_file_moved_but_not_indexed_is_recovered(tmp_path):
    lost = tmp_path / "Archive" / "1405-08" / "OA-000009.pdf"
    lost.parent.mkdir(parents=True)
    shutil.copy(PDFS[0], lost)
    assert [r.action for r in organize(tmp_path)] == ["moved"]
    assert not lost.exists()
