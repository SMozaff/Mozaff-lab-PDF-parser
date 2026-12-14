"""Compare current parser output with the frozen goldens (tests/golden)."""
import json, pathlib, hashlib, sys
import pytest
ROOT = pathlib.Path(__file__).resolve().parents[1]
GOLD = ROOT / "tests" / "golden"
SAMPLES = pathlib.Path(__import__("os").environ.get("OILAPP_SAMPLES", "/mnt/user-data/uploads"))


def _run_all():
    sys.path.insert(0, str(ROOT / "src"))
    from oilapp.parser import parse_file
    got = {}
    for pdf in sorted(SAMPLES.glob("*.pdf")):
        cases, flags = parse_file(pdf)
        for c in cases:
            got[c["lab_id"]] = (hashlib.sha256(pdf.read_bytes()).hexdigest(), c, flags.get(c["lab_id"], []))
    return got


@pytest.mark.skipif(not SAMPLES.exists() or not any(SAMPLES.glob("*.pdf")), reason="sample PDFs not present")
def test_parser_output_matches_goldens():
    got = _run_all()
    golden = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in GOLD.glob("*.json")}
    assert set(got) == set(golden), "case set changed"
    diffs = []
    for lid, (sha, case, flags) in got.items():
        g = golden[lid]
        if g["source_sha256"] != sha:
            diffs.append((lid, "source PDF changed"))
        if json.loads(json.dumps(case, default=str)) != g["case"]:
            diffs.append((lid, "case output changed"))
        if sorted(flags) != sorted(g["flags"]):
            diffs.append((lid, "flags changed", flags, g["flags"]))
    assert not diffs, diffs
