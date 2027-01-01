# Oil Analysis Importer (Maintenance Tracker)

Offline desktop app: imports lab oil-analysis PDFs into the Excel tracker.
Two stages: Organize (serial, rename, archive, Index.xlsx) and Scan/Review/Merge (RawData.xlsx, then selected rows into the tracker).

- Spec: `docs/blueprint.md`
- Parsing contract (machine-readable): `config/Oil_Analysis_PDF_Scanning_Manifest.json` (v1.2)
- Audit of the parser against the tracker: `docs/audit_summary.md`

Status: implemented. The parser (`src/oilapp/parser.py`, `layout.py`), the Persian decoder (`textdecode.py`) and the validation flags (`flags.py`) are in place; no `NotImplementedError` stubs remain. Golden and flag tests pass locally. The end-to-end parser test against the sample PDFs skips when those PDFs are absent, so run it with the sample files present before relying on it.

## Language

English and Farsi (menu **Language / زبان**, updates the interface immediately). Excel output is always the same.
Farsi text is in `src/oilapp/fa.py`; the bundled font is Yekan (`assets/fonts/Yekan.ttf`).

## Archive safety limits

XLSX reads and PDF ZIP intake check the ZIP directory and member integrity
before parsing or extraction. The default limits are deliberately conservative:

| Limit | XLSX | PDF ZIP |
| --- | ---: | ---: |
| Compressed archive | 128 MiB | 1 GiB |
| Members | 10,000 | 10,000 |
| Central directory | 8 MiB | 8 MiB |
| Uncompressed member | 64 MiB | 256 MiB |
| Total uncompressed size | 256 MiB | 2 GiB |

Both reject compression ratios above 1000:1 for members larger than 1 MiB,
encrypted members, corrupt CRC/size records, unsupported compression (only
stored/DEFLATE accepted), ZIP64 and multi-disk archives. Workbooks additionally
reject unsafe and duplicate part names. An archive refused during preflight
does not publish any of its PDFs or overwrite the tracker. Earlier independent
sources in the same intake are not rolled back. Split oversized PDF batches
into smaller ZIPs or select PDF files individually. These limits are not a
complete XML/PDF sandbox and do not bound every parser allocation.

## Duplicate Lab IDs in an existing tracker

Oil samples must contain at most one row for each nonblank Lab ID. Review,
RawData lookup, and the final merge refuse ambiguous trackers, naming the
conflicting IDs and physical Excel cells (or row numbers). Resolve the
duplicates manually and rebuild the review; the app never chooses, deletes
or consolidates an existing row automatically. The PDF Import Log may
legitimately repeat Lab IDs, and duplicate PDF handling is unchanged.

Integral numeric Excel IDs compare with equivalent decimal text (including
scientific notation stored as numbers). Literal text is not reformatted:
leading zeros, whitespace, punctuation and other characters remain
significant. Blank IDs are ignored for uniqueness. A new blank tracker
may still use the existing workbook as a schema-only source.

## Concurrent tracker writes

Only one importer can write to the same resolved tracker path at a time.
An overlapping merge or new-tracker creation fails immediately; let the
active operation finish, reload the tracker, and retry. The empty sibling
`.TRACKER.xlsx.oilapp.lock` file is intentional: its OS lock is released when
the operation/process exits, but the file remains so writers always lock
the same object. Do not delete or rename it while an importer may be running.

The importer also checks the original workbook's contents and Excel lock
file immediately before replacement, refusing if an external change is
detected. This is not an atomic compare-and-swap with Excel or other programs:
do not edit a tracker concurrently outside the importer. Hard-link aliases,
moving the file/sidecar during a merge, older importer versions and network
filesystem locking semantics are not guaranteed by this safeguard.

## Reproducible dependency inputs (CI and local development)

Official test/build environments are x86-64 Python 3.12: 3.12.16 on Linux,
3.12.10 on Windows (the versions used by the passing A04 jobs). The
`requirements/` profiles pin the complete dependency graph and SHA-256
hashes for compatible Python 3.12 Linux/Windows wheels. Use an empty virtual
environment; activate it using your platform's normal activation command.

```sh
python -m venv .venv
# Linux: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install --force-reinstall --no-deps --only-binary=:all: --require-hashes -r requirements/test.txt
python -m pip install --no-deps --no-build-isolation -e ".[dev]"
python -m pip check
python -m pytest -q
```

For packaging, use a separate empty environment, install
`requirements/build.txt` instead of the test profile, and install the project
with `python -m pip install --no-deps --no-build-isolation -e .`. Run
`python -m pip check` then `python -m PyInstaller --noconfirm --clean OilApp.spec`.
The Linux AppImage script downloads a fixed appimagetool release and a fixed
type-2 runtime with SHA-256 checks before executing or embedding them.
Explicit local `APPIMAGETOOL` and `APPIMAGE_RUNTIME_FILE` overrides are trusted
inputs supplied by the caller, not used by CI.

Maintain the shared runtime profile and the separate test/build profiles
together. When updating dependencies, resolve in clean Python 3.12 environments,
record all transitive pins and approved wheel hashes from PyPI, run `pip check`,
and rerun both CI matrices before merging. The initial lock is based on
successful A04 test run 52972388734 and build run 52974322001.
The general package metadata remains compatible with its declared Python range;
unlocked installs are not the validated build path. These locks reproduce
dependency inputs, not bit-identical binaries: hosted OS images, system
libraries, and build timestamps can still change.

## Build validation gate

The build workflow calls `.github/workflows/tests.yml` from the same revision
and waits for both Ubuntu and Windows to pass before starting either packaging
job. This applies to main pushes, relevant pull requests, and manual builds.
The standalone tests workflow also runs on every pull request; repeated tests
on build-triggering commits intentionally ensure the artifact-producing run
has its own successful validation of that commit. Missing artifacts fail the
upload step rather than silently producing a successful build.

Run `python tests/release_gate.py` in the locked test environment to reproduce
the gate locally. It runs the full suite with the committed reference PDFs
regardless of any `OILAPP_SAMPLES` override, requires both golden and tracker
regressions to pass, and fails unexpected skips, expected failures, collection
skips or deselections. The only permitted skip is the optional actual
LibreOffice round trip when LibreOffice is not installed. Existing parser
fixtures and comparisons are unchanged.

CI uploads build artifacts only; it does not publish a GitHub Release.
Use artifacts from a successful gated run rather than older ungated builds.
Repository-level branch protection or manual release publication permissions
are separate from this workflow gate.
