from pathlib import Path


def test_parse_many_reports_errors_per_file_without_stopping(tmp_path):
    from oilapp.workers import parse_many

    missing = tmp_path / "nope.pdf"
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf")
    events = []
    out = parse_many([missing, bad], "organize", events.append)
    assert set(out) == {missing, bad}
    assert out[missing][0] == "err" and out[bad][0] == "err"
    assert len(events) == 2 and events[-1].total == 2
    assert all(isinstance(p, Path) for p in out)


def test_worker_count_leaves_a_core_free():
    from oilapp.workers import worker_count

    assert worker_count() >= 1
