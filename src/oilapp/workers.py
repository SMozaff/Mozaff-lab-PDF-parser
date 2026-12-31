"""Parse PDFs in bounded, disposable worker processes.

- Separate processes (not threads): parsing never holds the GUI's interpreter lock.
- "spawn" start method: safe to start from a thread that runs Qt (fork is not).
- cores - 1 workers, lowered priority: the OS keeps a free core and stays responsive.
- Workers only parse; the parent owns caching, progress and cancellation.
"""
import multiprocessing
import os
from multiprocessing.connection import wait
from pathlib import Path

from . import parsecache
from .i18n import tr
from .progress import Event, check_cancelled, noop


def worker_count() -> int:
    count = max(1, (os.cpu_count() or 2) - 1)
    # Keep Windows wait handles within the portable multiprocessing limit.
    return min(count, 60) if os.name == "nt" else count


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


def _parse_job(send, parse, path):
    """One read-only parse per child; no child touches cache or workbook files."""
    try:
        _lower_priority()
        try:
            result = ("ok", parse(path))
        except Exception as exc:  # noqa: BLE001 - reported for this file
            result = ("err", exc)
        try:
            send.send(result)
        except Exception as exc:  # e.g. an exception that cannot be pickled
            send.send(("err", RuntimeError(f"Cannot transfer parse result: {type(exc).__name__}: {exc}")))
    finally:
        send.close()


def _start_job(ctx, path):
    reader, sender = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_parse_job, args=(sender, _parse, str(path)))
    try:
        process.start()
    except BaseException:
        reader.close()
        process.close()
        raise
    finally:
        sender.close()
    return reader, process


def _reap(process, *, stop=False):
    """Reap a finished child or stop it, escalating if termination stalls."""
    if stop and process.is_alive():
        process.terminate()
    process.join(timeout=1)
    if process.is_alive():
        process.terminate()
        process.join(timeout=1)
    if process.is_alive():
        process.kill()
        process.join()
    process.close()


def parse_many(paths, stage: str, progress=None, cache_dir=None) -> dict:
    """Parse each PDF in a worker process.

    Returns {path: ("ok", (cases, flags)) | ("err", exception)} for every input.
    Emits one progress event per finished file, in completion order. With a
    cache_dir, files parsed before are read back instead of parsed again.

    With a cancellation-aware progress sink, polling also works when no child
    has finished. On cancellation, stop only read-only parse children and keep
    results already cached by the parent. Never queue more than the active slots.
    """
    emit = progress or noop
    paths = [Path(p) for p in paths]
    total = len(paths)
    out = {}
    todo = []
    check_cancelled(emit)
    for p in paths:
        check_cancelled(emit)
        cached = parsecache.load(cache_dir, p) if cache_dir else None
        if cached is None:
            todo.append(p)
            continue
        out[p] = ("ok", cached)
        emit(Event(stage, tr("already parsed: {name}").format(name=p.name), index=len(out), total=total))
    if not todo:
        return out

    ctx = multiprocessing.get_context("spawn")
    pending = iter(todo)
    active = {}
    limit = min(worker_count(), len(todo))
    try:
        while True:
            while len(active) < limit:
                check_cancelled(emit)
                p = next(pending, None)
                if p is None:
                    break
                pipe, process = _start_job(ctx, p)
                active[pipe] = (p, process)
            if not active:
                break
            check_cancelled(emit)
            for pipe in wait(active, timeout=0.1):
                p, process = active[pipe]
                try:
                    result = pipe.recv()
                except Exception as exc:  # noqa: BLE001 - malformed/failed child result
                    result = ("err", RuntimeError(f"PDF worker returned no usable result: {p.name} ({type(exc).__name__}: {exc})"))
                pipe.close()
                _reap(process)
                del active[pipe]
                out[p] = result
                if cache_dir and result[0] == "ok":
                    parsecache.store(cache_dir, p, result[1])
                emit(Event(stage, tr("parsed: {name}").format(name=p.name), index=len(out), total=total))
    finally:
        # Stop every running child before joining any of them (whose teardown
        # may be slow). No asynchronous pool or queue is left behind.
        for pipe, (_, process) in active.items():
            pipe.close()
            if process.is_alive():
                process.terminate()
        for _, process in active.values():
            _reap(process, stop=True)
    return out
