"""Parse PDFs in worker processes so the GUI process is never starved.

- Separate processes (not threads): parsing never holds the GUI's interpreter lock.
- "spawn" start method: safe to start from a thread that runs Qt (fork is not).
- cores - 1 workers, lowered priority: the OS keeps a free core and stays responsive.
"""
import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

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


def parse_many(paths, stage: str, progress=None) -> dict:
    """Parse each PDF in a worker process.

    Returns {path: ("ok", (cases, flags)) | ("err", exception)} for every input.
    Emits one progress event per finished file, in completion order.
    """
    emit = progress or noop
    paths = [Path(p) for p in paths]
    total = len(paths)
    out = {}
    if total == 0:
        return out
    ctx = multiprocessing.get_context("spawn")
    workers = min(worker_count(), total)
    with ProcessPoolExecutor(max_workers=workers, mp_context=ctx, initializer=_lower_priority) as ex:
        futures = {ex.submit(_parse, str(p)): p for p in paths}
        done = 0
        for fut in as_completed(futures):
            p = futures[fut]
            done += 1
            try:
                out[p] = ("ok", fut.result())
            except Exception as exc:  # noqa: BLE001 - the caller decides what to do
                out[p] = ("err", exc)
            emit(Event(stage, f"parsed: {p.name}", index=done, total=total))
    return out
