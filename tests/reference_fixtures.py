"""Shared discovery and validation for committed parser reference fixtures.

C04: the parser regression tests must run against the reference files in the
repository by default, from any working directory, on Linux and Windows.  A
missing, empty, malformed, or mismatched fixture is a test failure, never a
skip.  OILAPP_SAMPLES remains supported as an explicit override.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SAMPLES = ROOT / "examples"
GOLDEN_DIR = ROOT / "tests" / "golden"
TRACKER_FIXTURE = ROOT / "tests" / "fixtures" / "tracker_1405_old_layout.xlsx"


class ReferenceFixtureError(RuntimeError):
    """The committed reference fixtures are missing or invalid."""


@dataclass(frozen=True)
class ReferenceFixtures:
    samples_dir: Path
    pdfs: tuple[Path, ...]
    goldens: dict
    pdf_hashes: dict


def resolve_samples_dir(env=None) -> Path:
    """Return the reference PDF directory, honoring an explicit override.

    No OILAPP_SAMPLES means the committed examples/ directory beside the
    tests.  An explicit invalid override raises instead of falling back.
    """
    env = os.environ if env is None else env
    if "OILAPP_SAMPLES" in env:
        raw = env["OILAPP_SAMPLES"]
        label = "OILAPP_SAMPLES override"
        if raw is None or not str(raw).strip():
            raise ReferenceFixtureError(
                f"{label} is empty; expected a directory containing the reference PDFs "
                f"(default: {DEFAULT_SAMPLES})."
            )
        path = Path(str(raw)).expanduser()
    else:
        label = "default reference directory"
        path = DEFAULT_SAMPLES
    path = path.resolve()
    if not path.exists():
        raise ReferenceFixtureError(
            f"{label} does not exist: {path}. Expected the committed reference PDFs in "
            f"{DEFAULT_SAMPLES}, or a valid OILAPP_SAMPLES override."
        )
    if not path.is_dir():
        raise ReferenceFixtureError(
            f"{label} is not a directory: {path}. Expected a directory containing the "
            f"reference PDFs (default: {DEFAULT_SAMPLES})."
        )
    return path


def reference_pdfs(samples_dir=None, env=None) -> list[Path]:
    path = resolve_samples_dir(env) if samples_dir is None else Path(samples_dir).resolve()
    if not path.exists():
        raise ReferenceFixtureError(
            f"Reference PDF directory does not exist: {path}. Expected the committed "
            f"reference PDFs in {DEFAULT_SAMPLES} (or a valid OILAPP_SAMPLES override)."
        )
    if not path.is_dir():
        raise ReferenceFixtureError(
            f"Reference PDF path is not a directory: {path}. Expected a directory "
            f"containing the committed reference PDFs."
        )
    pdfs = sorted(
        p for p in path.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"
    )
    if not pdfs:
        raise ReferenceFixtureError(
            f"No reference PDF files found in {path}. Expected the committed reference "
            f"PDFs whose SHA-256 digests are recorded in {GOLDEN_DIR} "
            f"(default directory: {DEFAULT_SAMPLES})."
        )
    return pdfs


def load_goldens(golden_dir=None) -> dict:
    path = GOLDEN_DIR if golden_dir is None else Path(golden_dir).resolve()
    if not path.exists():
        raise ReferenceFixtureError(
            f"Golden results directory does not exist: {path}. Expected the frozen "
            f"golden JSON files in {GOLDEN_DIR}."
        )
    if not path.is_dir():
        raise ReferenceFixtureError(
            f"Golden results path is not a directory: {path}. Expected the frozen "
            f"golden JSON files in {GOLDEN_DIR}."
        )
    files = sorted(
        p for p in path.iterdir() if p.is_file() and p.suffix.lower() == ".json"
    )
    if not files:
        raise ReferenceFixtureError(
            f"No golden JSON files found in {path}. Expected the frozen golden results "
            f"in {GOLDEN_DIR}."
        )

    golden = {}
    sources = {}
    for p in files:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 - report the exact malformed file
            raise ReferenceFixtureError(f"Invalid golden JSON at {p}: {exc}") from exc
        if not isinstance(data, dict):
            raise ReferenceFixtureError(
                f"Invalid golden JSON at {p}: expected a JSON object with "
                f"source_sha256, lab_id, case, and flags."
            )
        missing_keys = [
            key for key in ("source_sha256", "lab_id", "case", "flags")
            if key not in data
        ]
        if missing_keys:
            raise ReferenceFixtureError(
                f"Invalid golden JSON at {p}: missing required field(s) "
                f"{', '.join(missing_keys)}."
            )
        lid = data["lab_id"]
        if not isinstance(lid, str) or not lid:
            raise ReferenceFixtureError(
                f"Invalid golden JSON at {p}: lab_id must be a non-empty string."
            )
        if lid in golden:
            raise ReferenceFixtureError(
                f"Duplicate golden lab_id {lid!r} in {sources[lid]} and {p}; "
                f"refusing to overwrite golden results silently."
            )
        if p.stem != lid:
            raise ReferenceFixtureError(
                f"Golden file {p} has lab_id {lid!r}, expected filename {lid}.json."
            )
        if not isinstance(data["case"], dict) or data["case"].get("lab_id") != lid:
            raise ReferenceFixtureError(
                f"Invalid golden JSON at {p}: case.lab_id does not match lab_id {lid!r}."
            )
        if not isinstance(data["source_sha256"], str) or not data["source_sha256"]:
            raise ReferenceFixtureError(
                f"Invalid golden JSON at {p}: source_sha256 must be a non-empty string."
            )
        if not isinstance(data["flags"], list):
            raise ReferenceFixtureError(
                f"Invalid golden JSON at {p}: flags must be a list."
            )
        golden[lid] = data
        sources[lid] = p
    return golden


def validate_reference_pdfs(pdfs, goldens) -> dict:
    """Hash the supplied PDFs and require exact golden source-hash coverage."""
    pdfs = list(pdfs)
    if not pdfs:
        raise ReferenceFixtureError(
            f"No reference PDF files were supplied; expected the committed PDFs in "
            f"{DEFAULT_SAMPLES} matching {GOLDEN_DIR}."
        )
    hashes = {}
    for pdf in pdfs:
        pdf = Path(pdf)
        try:
            data = pdf.read_bytes()
        except OSError as exc:
            raise ReferenceFixtureError(f"Could not read reference PDF {pdf}: {exc}") from exc
        if not data:
            raise ReferenceFixtureError(f"Reference PDF is empty: {pdf}")
        if not data.startswith(b"%PDF-"):
            raise ReferenceFixtureError(
                f"Reference PDF is malformed or not a PDF (missing %PDF- header): {pdf}"
            )
        digest = hashlib.sha256(data).hexdigest()
        if digest in hashes:
            raise ReferenceFixtureError(
                f"Duplicate reference PDF content: {hashes[digest]} and {pdf} "
                f"(SHA-256 {digest})."
            )
        hashes[digest] = pdf

    expected = {g["source_sha256"] for g in goldens.values()}
    missing = sorted(expected - set(hashes))
    extra = sorted(set(hashes) - expected)
    if missing or extra:
        missing_bits = [
            f"{sha} (needed by {', '.join(sorted(lid for lid, g in goldens.items() if g['source_sha256'] == sha))})"
            for sha in missing
        ]
        extra_bits = [f"{hashes[sha]} ({sha})" for sha in extra]
        raise ReferenceFixtureError(
            "Reference PDF set does not match golden source_sha256 values. "
            f"Missing expected PDF content: {'; '.join(missing_bits) or 'none'}. "
            f"Unexpected PDF content: {'; '.join(extra_bits) or 'none'}."
        )
    return hashes


def load_reference_fixtures(samples_dir=None, env=None, golden_dir=None) -> ReferenceFixtures:
    if samples_dir is None:
        path = resolve_samples_dir(env)
        pdfs = reference_pdfs(path)
    else:
        path = Path(samples_dir).resolve()
        pdfs = reference_pdfs(path)
    goldens = load_goldens(golden_dir)
    hashes = validate_reference_pdfs(pdfs, goldens)
    return ReferenceFixtures(
        samples_dir=path,
        pdfs=tuple(pdfs),
        goldens=goldens,
        pdf_hashes=hashes,
    )


def require_tracker_fixture(path=None) -> Path:
    tracker = TRACKER_FIXTURE if path is None else Path(path).resolve()
    if not tracker.exists():
        raise ReferenceFixtureError(
            f"Reference tracker fixture does not exist: {tracker}. Expected the "
            f"historical comparison workbook at {TRACKER_FIXTURE}."
        )
    if not tracker.is_file():
        raise ReferenceFixtureError(
            f"Reference tracker fixture is not a file: {tracker}. Expected the "
            f"historical comparison workbook at {TRACKER_FIXTURE}."
        )
    if tracker.stat().st_size == 0:
        raise ReferenceFixtureError(f"Reference tracker fixture is empty: {tracker}")
    if not zipfile.is_zipfile(tracker):
        raise ReferenceFixtureError(
            f"Reference tracker fixture is not a valid .xlsx workbook: {tracker}"
        )
    return tracker


def collect_case_results(pdfs, parse_fn=None) -> dict:
    """Parse reference PDFs, rejecting empty output and duplicate case IDs."""
    if parse_fn is None:
        from oilapp.parser import parse_file as parse_fn

    results = {}
    sources = {}
    for pdf in pdfs:
        pdf = Path(pdf)
        try:
            cases, flags = parse_fn(pdf)
        except Exception as exc:  # noqa: BLE001 - identify the failing fixture
            raise ReferenceFixtureError(f"Failed to parse reference PDF {pdf}: {exc}") from exc
        if not cases:
            raise ReferenceFixtureError(f"Parser produced no cases for reference PDF: {pdf}")
        try:
            digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
        except OSError as exc:
            raise ReferenceFixtureError(f"Could not read reference PDF {pdf}: {exc}") from exc
        for case in cases:
            lid = case.get("lab_id")
            if not lid:
                raise ReferenceFixtureError(f"Parser produced a case with no lab_id from {pdf}")
            if lid in results:
                raise ReferenceFixtureError(
                    f"Duplicate case ID {lid!r} produced by {sources[lid]} and {pdf}; "
                    f"refusing to overwrite parsed results silently."
                )
            results[lid] = (digest, case, flags.get(lid, []))
            sources[lid] = pdf
    if not results:
        raise ReferenceFixtureError(
            f"No parsed cases were produced from reference PDFs: {list(pdfs)}"
        )
    return results


def check_case_sets(got_ids, golden_ids) -> None:
    got = set(got_ids)
    expected = set(golden_ids)
    missing = sorted(expected - got)
    unexpected = sorted(got - expected)
    if missing or unexpected:
        raise ReferenceFixtureError(
            "Golden case set changed. "
            f"Missing parsed cases: {missing or 'none'}. "
            f"Unexpected parsed cases: {unexpected or 'none'}."
        )
