# Oil Analysis Importer (Maintenance Tracker)

Offline desktop app: imports lab oil-analysis PDFs into the Excel tracker.
Two stages: Organize (serial, rename, archive, Index.xlsx) and Scan/Review/Merge (RawData.xlsx, then selected rows into the tracker).

- Spec: `docs/blueprint.md`
- Parsing contract (machine-readable): `config/Oil_Analysis_PDF_Scanning_Manifest.json` (v1.2)
- Audit of the parser against the tracker: `docs/audit_summary.md`

Status: implemented. The parser (`src/oilapp/parser.py`, `layout.py`), the Persian decoder (`textdecode.py`) and the validation flags (`flags.py`) are in place; no `NotImplementedError` stubs remain. Golden and flag tests pass locally. The end-to-end parser test against the sample PDFs skips when those PDFs are absent, so run it with the sample files present before relying on it.

## Language

English and Farsi (menu **Language / زبان**, applies after restart). Excel output is always the same.
Farsi text is in `src/oilapp/fa.py`; the bundled font is Yekan (`assets/fonts/Yekan.ttf`).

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
