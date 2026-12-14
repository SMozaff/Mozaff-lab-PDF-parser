"""Freeze parser output on the sample PDFs into tests/golden/<lab_id>.json.

Run only after the parser has been reviewed. Goldens lock whatever the parser produces,
so a change in output must be a deliberate regeneration, reviewed in the diff.
Usage: python tests/make_goldens.py /path/to/sample_pdfs
"""
import hashlib, json, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from oilapp.parser import parse_file


def _sha(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def main(samples):
    out = ROOT / "tests" / "golden"
    out.mkdir(parents=True, exist_ok=True)
    for pdf in sorted(pathlib.Path(samples).glob("*.pdf")):
        cases, flags = parse_file(pdf)
        for c in cases:
            rec = {"source_sha256": _sha(pdf), "lab_id": c["lab_id"], "case": c,
                   "flags": flags.get(c["lab_id"], [])}
            (out / f"{c['lab_id']}.json").write_text(
                json.dumps(rec, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
            print("golden", c["lab_id"], rec["flags"])


if __name__ == "__main__":
    main(sys.argv[1])
