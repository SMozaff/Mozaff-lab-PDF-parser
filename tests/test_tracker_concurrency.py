"""A10: concurrent writers must never silently discard another import."""
import json
import multiprocessing
import shutil
import zipfile
from pathlib import Path

import pytest

from oilapp.mapping import sample_records
from oilapp.tracker import (TrackerLockedError, derive_blank_template, merge_groups,
                            read_rows)
from oilapp.xlsxio import Book

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx"


def _case(name):
    return json.loads((ROOT / "tests/golden" / f"{name}.json").read_text(encoding="utf-8"))["case"]


def _ids(name):
    return {r["_lab_id"] for r in sample_records(_case(name), serial=name, archive_path="x")}


def _merge(path, name, backup_dir, progress=None):
    return merge_groups(path, [([_case(name)], name, "x")], backup_dir, progress=progress)


def _assert_ids(path, expected):
    for sheet, header in [("Oil samples", 3), ("PDF Import Log", 1)]:
        rows = read_rows(path, sheet, header)[1]
        assert {str(row["Lab ID"]) for row in rows} == expected
        assert len(rows) == len(expected)


@pytest.fixture
def tracker(tmp_path):
    path = tmp_path / "tracker.xlsx"
    shutil.copy2(SOURCE, path)
    return path


def test_nested_merge_refused_before_backup_then_retry_preserves_both(tracker, tmp_path):
    original = tracker.read_bytes()
    second_backups = tmp_path / "second"

    def overlap(*_):
        with pytest.raises(TrackerLockedError, match="another"):
            _merge(tracker, "65040191", second_backups)
        assert not second_backups.exists()
        assert tracker.read_bytes() == original

    _merge(tracker, "65040189", tmp_path / "first", overlap)
    _assert_ids(tracker, _ids("65040189"))
    _merge(tracker, "65040191", second_backups)
    _assert_ids(tracker, _ids("65040189") | _ids("65040191"))


def _paused_writer(path, backups, ready, resume):
    def pause(*_):
        ready.set()
        if not resume.wait(30):
            raise RuntimeError("test did not release writer")
    _merge(Path(path), "65040189", Path(backups), pause)


@pytest.mark.parametrize("terminate", [False, True])
def test_real_process_lock_and_release(tracker, tmp_path, terminate):
    ctx = multiprocessing.get_context("spawn")
    ready, resume = ctx.Event(), ctx.Event()
    before = tracker.read_bytes()
    child = ctx.Process(target=_paused_writer,
                        args=(str(tracker), str(tmp_path / "first"), ready, resume))
    child.start()
    try:
        assert ready.wait(30), "first process did not reach merge callback"
        with pytest.raises(TrackerLockedError, match="another"):
            _merge(tracker, "65040191", tmp_path / "second")
        assert tracker.read_bytes() == before
        assert not (tmp_path / "second").exists()
        if terminate:
            child.terminate()
        else:
            resume.set()
        child.join(30)
        assert not child.is_alive()
        if not terminate:
            assert child.exitcode == 0
        _merge(tracker, "65040191", tmp_path / "second")
        expected = _ids("65040191")
        if not terminate:
            expected |= _ids("65040189")
        _assert_ids(tracker, expected)
    finally:
        # Do not touch a synchronization primitive after terminating its
        # owner; a process can die holding its internal semaphore.
        if child.is_alive():
            child.terminate()
        child.join(10)
        child.close()


def test_different_trackers_do_not_block_one_another(tracker, tmp_path):
    other = tmp_path / "other.xlsx"
    shutil.copy2(SOURCE, other)
    _merge(tracker, "65040189", tmp_path / "first",
           lambda *_: _merge(other, "65040191", tmp_path / "second"))
    _assert_ids(tracker, _ids("65040189"))
    _assert_ids(other, _ids("65040191"))


def _external_edit(path):
    with zipfile.ZipFile(path, "a") as archive:
        archive.comment = b"external workbook edit"
    return path.read_bytes()


@pytest.mark.parametrize("stage", ["progress", "validation"])
def test_external_edit_is_not_overwritten(tracker, tmp_path, monkeypatch, stage):
    saved = []
    progress = None
    if stage == "progress":
        progress = lambda *_: saved.append(_external_edit(tracker))
    else:
        original = Book._validate_output

        def edit_after_validation(self, tmp, dest):
            original(self, tmp, dest)
            saved.append(_external_edit(tracker))

        monkeypatch.setattr(Book, "_validate_output", edit_after_validation)

    with pytest.raises(TrackerLockedError, match="changed"):
        _merge(tracker, "65040189", tmp_path / "backups", progress)
    assert saved and tracker.read_bytes() == saved[0]
    assert list(tmp_path.glob("*.xlsx")) == [tracker]


def test_deleted_tracker_is_not_recreated(tracker, tmp_path):
    with pytest.raises(TrackerLockedError, match="changed"):
        _merge(tracker, "65040189", tmp_path / "backups", lambda *_: tracker.unlink())
    assert not tracker.exists()


def test_excel_lock_appearing_during_validation_is_respected(tracker, tmp_path, monkeypatch):
    before = tracker.read_bytes()
    original = Book._validate_output

    def lock_after_validation(self, tmp, dest):
        original(self, tmp, dest)
        tracker.with_name(f"~${tracker.name}").touch()

    monkeypatch.setattr(Book, "_validate_output", lock_after_validation)
    with pytest.raises(TrackerLockedError, match="Excel"):
        _merge(tracker, "65040189", tmp_path / "backups")
    assert tracker.read_bytes() == before


def test_failed_merge_releases_lock(tracker, tmp_path):
    def fail(*_):
        raise RuntimeError("cancelled")
    with pytest.raises(RuntimeError, match="cancelled"):
        _merge(tracker, "65040189", tmp_path / "first", fail)
    _merge(tracker, "65040191", tmp_path / "second")
    _assert_ids(tracker, _ids("65040191"))


def test_new_tracker_does_not_overwrite_file_created_during_validation(tmp_path, monkeypatch):
    dest = tmp_path / "new.xlsx"
    original = Book._validate_output
    external = SOURCE.read_bytes()

    def create_after_validation(self, tmp, target):
        original(self, tmp, target)
        dest.write_bytes(external)

    monkeypatch.setattr(Book, "_validate_output", create_after_validation)
    with pytest.raises(FileExistsError):
        derive_blank_template(SOURCE, dest)
    assert dest.read_bytes() == external


def test_relative_alias_uses_same_lock(tracker, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def overlap(*_):
        with pytest.raises(TrackerLockedError, match="another"):
            _merge(Path(tracker.name), "65040191", tmp_path / "second")

    _merge(tracker, "65040189", tmp_path / "first", overlap)
    _assert_ids(tracker, _ids("65040189"))


def test_concurrent_new_tracker_creation_refused(tmp_path, monkeypatch):
    dest = tmp_path / "new.xlsx"
    original = Book._validate_output
    entered = False

    def overlap(self, tmp, target):
        nonlocal entered
        if not entered:
            entered = True
            with pytest.raises(TrackerLockedError, match="another"):
                derive_blank_template(SOURCE, dest)
        original(self, tmp, target)

    monkeypatch.setattr(Book, "_validate_output", overlap)
    assert derive_blank_template(SOURCE, dest) == dest
    _assert_ids(dest, set())
