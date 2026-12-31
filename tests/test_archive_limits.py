"""A11: stop unsafe ZIPs before loading workbooks or extracting PDFs."""
import shutil
import warnings
import zipfile
from pathlib import Path

import pytest

from oilapp.intake import IntakeError, intake_sources
from oilapp.tracker import merge_groups, read_rows
from oilapp.xlsxio import Book

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx"


def _workbook(tmp_path, kind):
    path = tmp_path / "tracker.xlsx"
    shutil.copy2(SOURCE, path)
    with zipfile.ZipFile(path, "a", compression=zipfile.ZIP_DEFLATED) as archive:
        if kind == "ratio":
            archive.writestr("xl/extra.bin", b"0" * (4 * 1024 * 1024))
        elif kind == "duplicate":
            data = archive.read("xl/workbook.xml")
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                archive.writestr("xl/workbook.xml", data)
        elif kind == "unsafe":
            archive.writestr("../other.xml", b"<x/>")
    return path


@pytest.mark.parametrize("kind", ["ratio", "duplicate", "unsafe"])
@pytest.mark.parametrize("reader", ["book", "rows", "merge"])
def test_workbook_preflight_rejects_unsafe_archive(tmp_path, kind, reader):
    path = _workbook(tmp_path, kind)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="tracker.xlsx"):
        if reader == "book":
            Book(path)
        elif reader == "rows":
            read_rows(path, "Oil samples", 3)
        else:
            merge_groups(path, [], tmp_path / "Backups")
    assert path.read_bytes() == before
    assert not (tmp_path / "Backups").exists()


def test_pdf_zip_quota_refusal_before_any_extraction(tmp_path):
    path = tmp_path / "batch.zip"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("ordinary.pdf", b"%PDF-normal")
        archive.writestr("large.pdf", b"%PDF-" + b"0" * (4 * 1024 * 1024))
    root = tmp_path / "app"
    with pytest.raises(IntakeError, match="batch.zip"):
        intake_sources(root, [path])
    assert not list((root / "Inbox").iterdir())


def test_corrupt_later_member_does_not_publish_partial_batch(tmp_path):
    path = tmp_path / "batch.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("first.pdf", b"%PDF-valid")
        archive.writestr("later.pdf", b"%PDF-corrupt-me")
    path.write_bytes(path.read_bytes().replace(b"%PDF-corrupt-me", b"%PDF-corrupt-xx"))
    root = tmp_path / "app"
    with pytest.raises(IntakeError, match="batch.zip"):
        intake_sources(root, [path])
    assert not list((root / "Inbox").iterdir())


def test_invalid_workbook_has_clear_controlled_error(tmp_path):
    path = tmp_path / "broken.xlsx"
    path.write_bytes(b"not zip")
    with pytest.raises(ValueError, match="broken.xlsx"):
        Book(path)


@pytest.mark.parametrize("limit,expected", [
    ("archive_bytes", "archive exceeds"),
    ("members", "central directory"),
    ("directory_bytes", "central directory"),
    ("member_bytes", "member exceeds"),
    ("total_bytes", "total uncompressed"),
])
def test_small_quota_limits_refuse_before_member_read(tmp_path, monkeypatch, limit, expected):
    from dataclasses import replace
    from oilapp import archive_guard

    path = tmp_path / "bounded.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("a", b"1234")
        archive.writestr("b", b"5678")
    value = 6 if limit == "total_bytes" else 1
    monkeypatch.setattr(archive_guard, "WORKBOOK_LIMITS",
                        replace(archive_guard.WORKBOOK_LIMITS, **{limit: value}))

    def unexpected_read(*args, **kwargs):
        pytest.fail("member opened before quota rejection")
    monkeypatch.setattr(zipfile.ZipFile, "open", unexpected_read)
    with pytest.raises(ValueError, match=expected):
        with archive_guard.checked_archive(path):
            pytest.fail("archive accepted")


def test_central_directory_count_checked_before_zipfile_construction(tmp_path, monkeypatch):
    from dataclasses import replace
    from oilapp import archive_guard
    path = tmp_path / "many.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("a", b"")
        archive.writestr("b", b"")
    monkeypatch.setattr(archive_guard, "WORKBOOK_LIMITS",
                        replace(archive_guard.WORKBOOK_LIMITS, members=1))
    monkeypatch.setattr(zipfile, "ZipFile", lambda *_: pytest.fail("directory allocated"))
    with pytest.raises(ValueError, match="central directory"):
        with archive_guard.checked_archive(path):
            pass


def test_unsupported_compression_rejected(tmp_path):
    from oilapp.archive_guard import checked_archive
    path = tmp_path / "bzip.zip"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_BZIP2) as archive:
        archive.writestr("data", b"normal")
    with pytest.raises(ValueError, match="unsupported compression"):
        with checked_archive(path):
            pass


def test_index_reader_and_writer_guarded(tmp_path):
    from oilapp.indexer import append_index_rows
    from oilapp.organizer import _index_state, recover_unindexed, start_over
    from oilapp.review import build_cases

    path = tmp_path / "Index.xlsx"
    append_index_rows(path, [{"Lab ID": "123", "SHA-256": "abc"}])
    with zipfile.ZipFile(path, "a", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("extra.bin", b"0" * (4 * 1024 * 1024))
    before = path.read_bytes()
    for call in (lambda: append_index_rows(path, []), lambda: _index_state(path),
                 lambda: recover_unindexed(tmp_path), lambda: start_over(tmp_path),
                 lambda: build_cases(tmp_path)):
        with pytest.raises(ValueError, match="Index.xlsx"):
            call()
        assert path.read_bytes() == before
    assert not (tmp_path / "Index.xlsx.tmp").exists()


def test_rawdata_tracker_lookup_guarded(tmp_path):
    from oilapp.rawdata import _existing_tracker_lab_ids
    path = _workbook(tmp_path, "ratio")
    with pytest.raises(ValueError, match="tracker.xlsx"):
        _existing_tracker_lab_ids(path)


def test_valid_pdf_zip_with_same_basename_keeps_both(tmp_path):
    path = tmp_path / "batch.zip"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("a/نمونه.pdf", b"%PDF-first")
        archive.writestr("b/نمونه.pdf", b"%PDF-second")
    result = intake_sources(tmp_path / "app", [path])
    assert {p.read_bytes() for p in result.placed} == {b"%PDF-first", b"%PDF-second"}


def test_output_quota_failure_preserves_destination(tmp_path, monkeypatch):
    from oilapp import archive_guard
    from dataclasses import replace
    path = tmp_path / "tracker.xlsx"
    shutil.copy2(SOURCE, path)
    book = Book(path)
    before = path.read_bytes()
    monkeypatch.setattr(archive_guard, "WORKBOOK_LIMITS",
                        replace(archive_guard.WORKBOOK_LIMITS, member_bytes=1))
    with pytest.raises(ValueError, match="member exceeds"):
        book.save()
    assert path.read_bytes() == before
    assert list(tmp_path.glob("*.xlsx")) == [path]
