"""Parse PDFs in worker processes so the GUI process is never starved.

- Separate processes (not threads): parsing never holds the GUI's interpreter lock.
- "spawn" start method: safe to start from a thread that runs Qt (fork is not).
- cores - 1 workers, lowered priority: the OS keeps a free core and stays responsive.
"""
import multiprocessing
import os
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from . import parsecache
from .i18n import tr
from .progress import Event, noop


def worker_count() -> int:
    return max(1, (os.cpu_count() or 2) - 1)


def _lower_priority():
    try:
        if os.name == "nt":
            import ctypes
            BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
            k32 = ctypes.windll.kernel32
            k32.SetPriorityClass(k32.GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS)
        else:
            os.nice(5)
    except Exception:  # noqa: BLE001 - priority is a nice-to-have
        pass


def _parse(path: str):
    from oilapp.parser import parse_file

    return parse_file(path)


def parse_many(paths, stage: str, progress=None, cache_dir=None) -> dict:
    """Parse each PDF in a worker process.

    Returns {path: ("ok", (cases, flags)) | ("err", exception)} for every input.
    Emits one progress event per finished file, in completion order. With a
    cache_dir, files parsed before are read back instead of parsed again.
    """
    emit = progress or noop
    paths = [Path(p) for p in paths]
    total = len(paths)
    out = {}
    todo = []
    for p in paths:
        cached = parsecache.load(cache_dir, p) if cache_dir else None
        if cached is None:
            todo.append(p)
            continue
        out[p] = ("ok", cached)
        emit(Event(stage, tr("already parsed: {name}").format(name=p.name), index=len(out), total=total))
    if not todo:
        return out
    ctx = multiprocessing.get_context("spawn")
    options = {}
    if sys.version_info >= (3, 11):
        options["max_tasks_per_child"] = 40  # a worker's memory grows with every PDF
    ex = ProcessPoolExecutor(max_workers=min(worker_count(), len(todo)), mp_context=ctx,
                             initializer=_lower_priority, **options)
    try:
        futures = {ex.submit(_parse, str(p)): p for p in todo}
        for fut in as_completed(futures):
            p = futures[fut]
            try:
                out[p] = ("ok", fut.result())
                if cache_dir:
                    parsecache.store(cache_dir, p, out[p][1])
            except Exception as exc:  # noqa: BLE001 - the caller decides what to do
                out[p] = ("err", exc)
            emit(Event(stage, tr("parsed: {name}").format(name=p.name), index=len(out), total=total))
    finally:
        ex.shutdown(cancel_futures=True)  # on cancel: drop the queue
    return out
