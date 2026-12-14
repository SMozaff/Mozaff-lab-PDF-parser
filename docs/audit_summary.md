# Oil analysis importer: golden comparison audit

**Scope.** Five sample PDFs (18 cases, 45 sample columns) compared with the tracker rows holding the same Lab IDs. Denominator: 860 cells, each one PDF value checked against one tracker cell.

## Result

| Population | Cells | Meaning |
|---|---|---|
| Both sides populated | 765 | comparable cells |
| Agree | 756 | 98.8% of comparable cells |
| Disagree | 9 | all tracker-side entry errors (see mismatch_audit.csv) |
| Tracker blank, PDF has value | 93 | tracker holes; PDF fills them (gaps_to_fill.csv) |
| Both blank | 2 | nothing to compare |

No disagreement was found on the parser side. Every one of the 9 is consistent with the PDF; the tracker holds the wrong value.

## Method

1. Parser run on all sample PDFs using the manifest only (no tracker values used in parsing).
2. Each parsed sample column compared field by field with the tracker row for the same Lab ID.
3. Mismatches bucketed by cause: parser bug (a), tracker entry error (b), ambiguous (c). Result: 0 / 9 / 0.
4. Tracker-blank cells separated from disagreements.

## Scope of the claim

The comparison covers the 765 cells with values on both sides. It checks value agreement, not the full set of validation flags in the manifest. Flag coverage is not tested by this audit: the reference parser emits none of the flags listed in `validation.flag_case` (for example HOURS_NOT_MONOTONIC, DATE_ORDER, TOP_BLOCK_VS_TABLE_MISMATCH). Those are required in the production parser and need their own tests.

## Denominator history (superseded figures)

Earlier figures (764/773, then "9 mismatches") are superseded. Three causes:
- **Different denominator:** earlier counts mixed blank-tracker cells into the total.
- **Unmapped منفی:** the Persian word for "negative" was not mapped to the tracker's `Negative`, so 26 water cells were counted as mismatches. The manifest already specifies this (`value_parsing.text.water_persian_negative`, after decoding: "Negative"); the comparison script was not applying it. No manifest change is needed.
- **Blanks not separated:** tracker-blank cells were not separated from disagreements.

## Evidence

All 9 PDF values were checked against the rendered page image, not only the text layer. Each one matched the image. The parser and the image agree; the tracker is the outlier. Evidence level is recorded per row in mismatch_audit.csv. Buckets and counts did not change.

- Date rows (64790232, 64820129, 64400160, 65040202): checked in the header table.
- Numeric rows (65040198 Al, 64530126 Na, 64670056 SMR and Bottle, 65040189 SMR): checked in the measurement rows or the header table. For 65040189 the header-row Unit Hours was read directly from the image and equals the top-block Hours (25455). The manifest's top-block/header invariant was not run by the comparison code; the direct read is the basis for this row.

## Action

Nothing is changed in the tracker by this audit. The 9 rows are for the operator to decide. Three date rows may reflect a verbal correction by the lab that the PDF predates, so they are not pre-filled.

## TODO (parser side, not part of this audit)

- The reference parser emits an ad hoc `MISSING_ROW` string. It overlaps the manifest flag `MISSING_REQUIRED_ROW`. When the production parser is written, retire `MISSING_ROW` and implement `MISSING_REQUIRED_ROW` per `validation.acceptance_test`. Do not keep two vocabularies.
