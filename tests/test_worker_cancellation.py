"""A04: actual spawn workers, cancellation, resumable cache and Qt delivery."""
import multiprocessing
import os
import threading
import time
from pathlib import Path

import pytest

from oilapp import parsecache, workers
from oilapp.progress import Cancelled

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

RESULT = ([{"lab_id": "65040189"}], {})


def _fake_parse(path):
    """Importable spawn target; marker files make cancellation observable."""
    p = Path(path)
    p.with_suffix(".started").touch()
    if p.stem.startswith("crash"):
        os._exit(7)
    if p.stem.startswith("slow"):
        time.sleep(3)
    p.with_suffix(".finished").touch()
    return RESULT


def _inputs(tmp_path, *names):
    paths = [tmp_path / (name + ".pdf") for name in names]
    for path in paths:
        path.write_text(path.stem, encoding="utf-8")
    return paths


def _children():
    return {p.pid for p in multiprocessing.active_children()}


class _Progress:
    def __init__(self):
        self.cancelled = threading.Event()
        self.events = []

    def check_cancelled(self):
        if self.cancelled.is_set():
            raise Cancelled()

    def __call__(self, event):
        self.check_cancelled()
        self.events.append(event)


@pytest.fixture
def fake_workers(monkeypatch):
    monkeypatch.setattr(workers, "_parse", _fake_parse)
    monkeypatch.setattr(workers, "worker_count", lambda: 1)


def test_cancel_before_start_does_not_spawn_or_touch_cache(tmp_path, fake_workers):
    path, = _inputs(tmp_path, "fast")
    reporter = _Progress()
    reporter.cancelled.set()
    before = _children()
    with pytest.raises(Cancelled):
        workers.parse_many([path], "extract", reporter, cache_dir=tmp_path / "cache")
    assert not path.with_suffix(".started").exists()
    assert parsecache.load(tmp_path / "cache", path) is None
    assert _children() == before


def test_cancel_while_waiting_for_running_process(tmp_path, fake_workers):
    path, queued = _inputs(tmp_path, "slow", "queued")
    reporter = _Progress()
    before = _children()

    def request_cancel():
        deadline = time.monotonic() + 15
        while not path.with_suffix(".started").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        reporter.cancelled.set()

    timer = threading.Thread(target=request_cancel, daemon=True)
    timer.start()
    try:
        with pytest.raises(Cancelled):
            workers.parse_many([path, queued], "extract", reporter)
    finally:
        timer.join(timeout=16)
    assert path.with_suffix(".started").exists()
    assert not path.with_suffix(".finished").exists()
    assert not queued.with_suffix(".started").exists()
    assert reporter.events == []
    assert _children() == before


def test_callback_cancel_keeps_finished_cache_and_does_not_run_queue(tmp_path, fake_workers):
    first, slow, queued = _inputs(tmp_path, "fast", "slow", "queued")
    cache = tmp_path / "cache"
    before = _children()

    def stop(_event):
        raise Cancelled()

    with pytest.raises(Cancelled):
        workers.parse_many([first, slow, queued], "extract", stop, cache_dir=cache)
    assert parsecache.load(cache, first) == RESULT
    assert parsecache.load(cache, slow) is None
    assert not slow.with_suffix(".started").exists()
    assert not queued.with_suffix(".started").exists()
    assert _children() == before
    first.with_suffix(".started").unlink()
    result = workers.parse_many([first, queued], "extract", cache_dir=cache)
    assert result == {first: ("ok", RESULT), queued: ("ok", RESULT)}
    assert not first.with_suffix(".started").exists()
    assert _children() == before


def test_unexpected_worker_exit_is_error_and_next_file_can_finish(tmp_path, fake_workers):
    crash, good = _inputs(tmp_path, "crash", "good")
    before = _children()
    events = []
    result = workers.parse_many([crash, good], "extract", events.append)
    assert result[crash][0] == "err"
    assert result[good] == ("ok", RESULT)
    assert len(events) == 2
    assert _children() == before


def test_real_qt_cancel_stops_parser_before_file_finishes(tmp_path, fake_workers):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from oilapp.ui.progress_dialog import ProgressDialog

    app = QApplication.instance() or QApplication([])
    dialog = ProgressDialog("A04")
    path, queued = _inputs(tmp_path, "slow", "queued")
    before = _children()
    done, failed = [], []
    timer = QTimer(dialog)
    timer.setInterval(20)
    deadline = time.monotonic() + 15

    def tick():
        if not dialog._running:
            dialog.accept()
        elif path.with_suffix(".started").exists() or time.monotonic() >= deadline:
            dialog.cancel()

    timer.timeout.connect(tick)
    timer.start()
    try:
        dialog.run(lambda emit: workers.parse_many([path, queued], "extract", emit),
                   done.append, failed.append)
    finally:
        timer.stop()
    assert path.with_suffix(".started").exists()
    assert not path.with_suffix(".finished").exists()
    assert not queued.with_suffix(".started").exists()
    assert done == [] and len(failed) == 1
    assert not dialog._worker.isRunning()
    assert _children() == before


def test_cancel_reaps_all_parallel_children_without_starting_queued_work(tmp_path, fake_workers, monkeypatch):
    monkeypatch.setattr(workers, "worker_count", lambda: 2)
    a, b, queued = _inputs(tmp_path, "slow-a", "slow-b", "queued")
    reporter = _Progress()
    before = _children()

    def request_cancel():
        deadline = time.monotonic() + 15
        while not all(p.with_suffix(".started").exists() for p in (a, b)):
            if time.monotonic() >= deadline:
                break
            time.sleep(0.01)
        reporter.cancelled.set()

    timer = threading.Thread(target=request_cancel, daemon=True)
    timer.start()
    try:
        with pytest.raises(Cancelled):
            workers.parse_many([a, b, queued], "extract", reporter)
    finally:
        timer.join(timeout=16)
    assert all(p.with_suffix(".started").exists() for p in (a, b))
    assert not any(p.with_suffix(".finished").exists() for p in (a, b))
    assert not queued.with_suffix(".started").exists()
    assert _children() == before
