# Oil Analysis Importer (Maintenance Tracker)

Offline desktop app: imports lab oil-analysis PDFs into the Excel tracker.
Two stages: Organize (serial, rename, archive, Index.xlsx) and Scan/Review/Merge (RawData.xlsx, then selected rows into the tracker).

- Spec: `docs/blueprint.md`
- Parsing contract (machine-readable): `config/Oil_Analysis_PDF_Scanning_Manifest.json` (v1.2)
- Audit of the parser against the tracker: `docs/audit_summary.md`

Status: implemented. The parser (`src/oilapp/parser.py`, `layout.py`), the Persian decoder (`textdecode.py`) and the validation flags (`flags.py`) are in place; no `NotImplementedError` stubs remain. Golden and flag tests pass locally. The end-to-end parser test against the sample PDFs skips when those PDFs are absent, so run it with the sample files present before relying on it.

## Language

English and Farsi (menu **Language / زبان**, applies after restart). Excel output is always the same.
Farsi text is in `src/oilapp/fa.py`; the bundled Vazirmatn font is under the SIL Open Font License (`assets/fonts/OFL.txt`).
