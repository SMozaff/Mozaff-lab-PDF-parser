import shutil
from pathlib import Path

from oilapp.organizer import organize, start_over

PDF = Path(__file__).resolve().parent.parent / "examples" / "d19-6504_261107_202710.pdf"


def test_start_over_lets_the_same_files_be_organized_again(tmp_path):
    (tmp_path / "Inbox").mkdir()
    shutil.copy(PDF, tmp_path / "Inbox" / PDF.name)
    assert [r.action for r in organize(tmp_path)] == ["moved"]

    assert start_over(tmp_path) == [PDF.name]
    assert not (tmp_path / "Index.xlsx").exists()
    assert len(list(tmp_path.glob("Index_*.xlsx"))) == 1
    assert (tmp_path / "Inbox" / PDF.name).read_bytes() == PDF.read_bytes()

    assert [r.action for r in organize(tmp_path)] == ["moved"]
    assert start_over(tmp_path) == [PDF.name]


def test_start_over_on_an_empty_folder_does_nothing(tmp_path):
    assert start_over(tmp_path) == []
