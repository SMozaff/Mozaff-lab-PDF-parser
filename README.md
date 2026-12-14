# Oil Analysis Importer (Maintenance Tracker)

Offline desktop app: imports lab oil-analysis PDFs into the Excel tracker.
Two stages: Organize (serial, rename, archive, Index.xlsx) and Scan/Review/Merge (RawData.xlsx, then selected rows into the tracker).

- Spec: `docs/blueprint.md`
- Parsing contract (machine-readable): `config/Oil_Analysis_PDF_Scanning_Manifest.json` (v1.2)
- Audit of the parser against the tracker: `docs/audit_summary.md`

Status: skeleton only. The parser, the Persian decoder and the flags are not implemented yet (see `NotImplementedError` stubs).
