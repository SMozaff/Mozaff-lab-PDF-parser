"""A02: synchronize replacement-directory metadata and report failure stage."""
import errno
import json
import os
import shutil
import stat
from pathlib import Path

import pytest

from oilapp import safeio


def _files(tmp_path):
    tmp, dest = tmp_path / "source.tmp", tmp_path / "target.txt"
    tmp.write_bytes(b"new")
    dest.write_bytes(b"old")
    return tmp, dest


def _instrument(monkeypatch, *, fail=None, fail_dir=None, supports=True):
    """Simulate POSIX directory descriptors even on Windows, but really rename.

    File fsyncs and actual filename replacement use the OS. Directory fsync
    ordering and injected failures are independent of the platform.
    """
    monkeypatch.setattr(safeio, "_SYNC_DIRECTORIES", supports, raising=False)
    real_open, real_close = os.open, os.close
    real_fsync, real_replace = os.fsync, os.replace
    trace = []
    directories = {}

    def open_dir(path, flags, *args, **kwargs):
        if Path(path).is_dir():
            trace.append(("open-dir", Path(path)))
            if fail == "open-dir":
                raise OSError(errno.EACCES, "directory denied")
            fd = 900000 + len(directories)
            directories[fd] = Path(path)
            return fd
        return real_open(path, flags, *args, **kwargs)

    def sync(fd):
        if fd in directories:
            path = directories[fd]
            trace.append(("sync-dir", path))
            if fail == "sync-dir" and (fail_dir is None or path == fail_dir):
                raise OSError(errno.EIO, "directory I/O failure")
        else:
            trace.append(("sync-file", None))
            if fail == "sync-file":
                raise OSError(errno.EIO, "file I/O failure")
            real_fsync(fd)

    def close(fd):
        if fd in directories:
            trace.append(("close-dir", directories.pop(fd)))
        else:
            real_close(fd)

    def replace(src, dest):
        trace.append(("replace", Path(dest)))
        if fail == "replace":
            raise OSError(errno.EACCES, "replacement denied")
        real_replace(src, dest)

    monkeypatch.setattr(safeio.os, "open", open_dir)
    monkeypatch.setattr(safeio.os, "fsync", sync)
    monkeypatch.setattr(safeio.os, "close", close)
    monkeypatch.setattr(safeio.os, "replace", replace)
    return trace, directories


def test_directory_synced_after_file_and_replace(tmp_path, monkeypatch):
    tmp, dest = _files(tmp_path)
    trace, descriptors = _instrument(monkeypatch)
    safeio.replace_durably(tmp, dest)
    assert trace == [
        ("sync-file", None), ("open-dir", tmp_path), ("replace", dest),
        ("sync-dir", tmp_path), ("close-dir", tmp_path),
    ]
    assert not descriptors
    assert dest.read_bytes() == b"new" and not tmp.exists()


@pytest.mark.parametrize("stage", ["sync-file", "open-dir", "replace"])
def test_failure_before_replacement_preserves_old_file(tmp_path, monkeypatch, stage):
    tmp, dest = _files(tmp_path)
    trace, descriptors = _instrument(monkeypatch, fail=stage)
    with pytest.raises(OSError):
        safeio.replace_durably(tmp, dest)
    assert dest.read_bytes() == b"old"
    assert tmp.read_bytes() == b"new"
    assert not descriptors
    assert not any(kind == "sync-dir" for kind, _ in trace)
    if stage == "replace":
        assert trace[-1] == ("close-dir", tmp_path)


def test_failed_directory_sync_reports_replacement_already_happened(tmp_path, monkeypatch):
    tmp, dest = _files(tmp_path)
    trace, descriptors = _instrument(monkeypatch, fail="sync-dir")
    with pytest.raises(OSError, match="replacement completed") as exc:
        safeio.replace_durably(tmp, dest)
    assert "durability" in str(exc.value)
    assert isinstance(exc.value.__cause__, OSError)
    assert dest.read_bytes() == b"new" and not tmp.exists()
    assert trace[-1] == ("close-dir", tmp_path)
    assert not descriptors


def test_platform_without_directory_fsync_still_syncs_and_replaces(tmp_path, monkeypatch):
    tmp, dest = _files(tmp_path)
    trace, descriptors = _instrument(monkeypatch, supports=False)
    safeio.replace_durably(tmp, dest)
    assert trace == [("sync-file", None), ("replace", dest)]
    assert not descriptors and dest.read_bytes() == b"new"


def test_reject_cross_directory_source_before_replacement(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    tmp = other / "source.tmp"
    tmp.write_bytes(b"new")
    dest = tmp_path / "target.txt"
    dest.write_bytes(b"old")
    with pytest.raises(ValueError, match="same directory"):
        safeio.replace_durably(tmp, dest)
    assert dest.read_bytes() == b"old" and tmp.read_bytes() == b"new"


def test_real_platform_replacement_and_sync(tmp_path, monkeypatch):
    tmp, dest = _files(tmp_path)
    real_fsync = os.fsync
    synced = []

    def spy(fd):
        synced.append(stat.S_ISDIR(os.fstat(fd).st_mode))
        real_fsync(fd)

    monkeypatch.setattr(safeio.os, "fsync", spy)
    safeio.replace_durably(tmp, dest)
    assert dest.read_bytes() == b"new" and not tmp.exists()
    assert synced == ([False, True] if os.name == "posix" else [False])


@pytest.mark.parametrize("stage,expected", [("replace", "old"), ("sync-dir", "new")])
def test_atomic_text_cleans_temp_files_on_failure(tmp_path, monkeypatch, stage, expected):
    dest = tmp_path / "settings.json"
    dest.write_text("old", encoding="utf-8")
    _, descriptors = _instrument(monkeypatch, fail=stage)
    with pytest.raises(OSError):
        safeio.write_text_atomic(dest, "new")
    assert dest.read_text(encoding="utf-8") == expected
    assert list(tmp_path.iterdir()) == [dest]
    assert not descriptors


def test_counter_and_memory_use_durable_writer(tmp_path, monkeypatch):
    from oilapp.organizer import next_serial
    from oilapp.review import Memory

    trace, descriptors = _instrument(monkeypatch)
    assert next_serial(tmp_path) == "OA-000001"
    memory = Memory(tmp_path)
    memory.set_tracker_path(tmp_path / "tracker.xlsx")
    assert json.loads((tmp_path / "config/serial_counter.json").read_text()) == {"next": 2}
    assert Memory(tmp_path).tracker_path() == tmp_path / "tracker.xlsx"
    assert [kind for kind, _ in trace].count("sync-file") == 2
    assert [kind for kind, _ in trace].count("sync-dir") == 2
    assert not descriptors


def test_review_does_not_claim_nothing_saved_after_directory_failure(tmp_path, monkeypatch):
    from oilapp.review import build_items, merge_items
    from oilapp.tracker import read_rows

    root = Path(__file__).resolve().parents[1]
    tracker = tmp_path / "tracker.xlsx"
    shutil.copy2(root / "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx", tracker)
    case = json.loads((root / "tests/golden/65040189.json").read_text(encoding="utf-8"))["case"]
    case.update(_serial="OA-000001", _archive_path="Archive/1405-08/OA-000001.pdf")
    items = build_items([case], tracker_path=tracker)
    for item in items:
        item.selected = not item.is_history
    events = []
    _instrument(monkeypatch, fail="sync-dir")
    with pytest.raises(OSError, match="replacement completed"):
        merge_items(items, [case], tracker, tmp_path / "Backups", progress=events.append)
    assert read_rows(tracker, "Oil samples", 3)[1]
    errors = [event.message for event in events if event.level == "error"]
    assert any("replacement completed" in message for message in errors)
    assert not any("nothing was saved" in message for message in errors)


def test_organize_aborts_batch_after_index_replacement_sync_failure(tmp_path, monkeypatch):
    from oilapp import organizer, workers

    inbox = tmp_path / "Inbox"
    inbox.mkdir()
    for name in ("a.pdf", "b.pdf"):
        (inbox / name).write_bytes(name.encode())

    def parse_many(paths, *_args, **_kwargs):
        return {p: ("ok", ([{"lab_id": "12340001", "report_date": "1405/08/01",
                             "start": 1, "pages": 1}], [])) for p in paths}

    monkeypatch.setattr(workers, "parse_many", parse_many)
    _instrument(monkeypatch, fail="sync-dir", fail_dir=tmp_path)
    with pytest.raises(OSError, match="replacement completed"):
        organizer.organize(tmp_path)
    assert (tmp_path / "Index.xlsx").exists()
    assert len(list(inbox.glob("*.pdf"))) == 1
    assert len(list((tmp_path / "Archive").rglob("*.pdf"))) == 1
