"""A13: a backup is a distinct, non-overwriting copy of its input."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import os
from threading import Barrier

import pytest

from oilapp import tracker


@pytest.fixture
def fixed_clock(monkeypatch):
    class Clock:
        @staticmethod
        def now():
            return datetime(2026, 12, 31, 12, 34, 56)
    monkeypatch.setattr(tracker, "datetime", Clock)


def test_same_second_backups_keep_both_original_versions(tmp_path, fixed_clock):
    source = tmp_path / "tracker.xlsx"
    source.write_bytes(b"version one")
    first = tracker.backup(source, tmp_path / "Backups")
    source.write_bytes(b"version two")
    second = tracker.backup(source, tmp_path / "Backups")
    assert first != second
    assert first.read_bytes() == b"version one"
    assert second.read_bytes() == b"version two"
    assert source.read_bytes() == b"version two"


def test_concurrent_same_basename_backups_do_not_overwrite(tmp_path, fixed_clock):
    sources = []
    for i in range(8):
        folder = tmp_path / str(i)
        folder.mkdir()
        path = folder / "tracker.xlsx"
        path.write_bytes(bytes([i]) * 10000)
        sources.append(path)
    barrier = Barrier(len(sources))

    def take_backup(source):
        barrier.wait(timeout=15)
        return tracker.backup(source, tmp_path / "Backups")

    with ThreadPoolExecutor(max_workers=len(sources)) as pool:
        results = list(pool.map(take_backup, sources))
    assert len(set(results)) == len(sources)
    for source, dest in zip(sources, results):
        assert dest.read_bytes() == source.read_bytes()


def test_existing_hardlink_collision_never_overwrites_other_file(tmp_path, fixed_clock):
    source = tmp_path / "tracker.xlsx"
    source.write_bytes(b"new tracker")
    other = tmp_path / "other.xlsx"
    other.write_bytes(b"protected")
    backups = tmp_path / "Backups"
    backups.mkdir()
    collision = backups / "tracker_20261231_123456.xlsx"
    os.link(other, collision)
    result = tracker.backup(source, backups)
    assert result != collision
    assert collision.read_bytes() == other.read_bytes() == b"protected"
    assert result.read_bytes() == b"new tracker"


def test_failed_backup_cleans_only_new_file(tmp_path, fixed_clock, monkeypatch):
    source = tmp_path / "tracker.xlsx"
    source.write_bytes(b"first")
    backups = tmp_path / "Backups"
    first = tracker.backup(source, backups)
    source.write_bytes(b"second")

    def fail(*args, **kwargs):
        raise OSError("metadata failure")

    monkeypatch.setattr(tracker.shutil, "copystat", fail)
    with pytest.raises(OSError, match="metadata failure"):
        tracker.backup(source, backups)
    assert list(backups.iterdir()) == [first]
    assert first.read_bytes() == b"first"
    assert source.read_bytes() == b"second"


def test_backup_copies_bytes_and_mtime(tmp_path, fixed_clock):
    source = tmp_path / "tracker.xlsx"
    source.write_bytes(b"data")
    os.utime(source, (1700000000, 1700000000))
    dest = tracker.backup(source, tmp_path / "Backups")
    assert dest.read_bytes() == source.read_bytes()
    assert dest.stat().st_mtime_ns == source.stat().st_mtime_ns
