# Oil Analysis PDF Importer: Technical Blueprint

> **Changed 2026-12-28 (overrides the text below):** 'Oil samples' has one row per Lab ID with every element across; the PDF Measurements, System dashboard and Projects sheets are gone; Asset code is always the full PDF Code (no asset memory or short-code matching); Sample report, Machine history and Machine index are rebuilt on every merge; the file is saved once per merge.

*Draft 3. All decisions closed. Revised to manifest v1.2. Each decision is backed by what the existing tracker already does; the sample Lab IDs in the tracker were used as an answer key. No code yet.*

## 1. Goal

Raw lab PDFs go in. The app organizes and archives them, builds a reviewable raw datasheet, and after your approval merges the selected cases into the main Excel tracker. Portable desktop app, Windows and Linux, offline, no OCR.

## 2. Principles

- Lab ID (8 digits, no hyphen) is the only key.
- Nothing is guessed. Unknown or doubtful values stay blank and are flagged.
- Nothing reaches the tracker without review and selection.
- Existing tracker values are never overwritten. Empty cells are filled, differences are flagged.
- Every merge is preceded by a backup and recorded in a log.
- Every value printed on the PDF is captured, even when the tracker has no column for it.

## 3. Lessons from the existing tracker (defects the app must not repeat)

- Iron, Magnesium, Water Crackle Test and Viscosity @ 100 C are printed on the PDF glued to the word `Value` (for example `22.81Value`). The earlier import lost them: PDF Measurements has Iron for 25 of 433 Lab IDs, no Magnesium and no Water rows at all, and Viscosity @ 100 C for 371 of 433. The parser must split the glued word and read these rows like any other.
- Viscosity went to different columns for different rows. This app uses one rule (section 7).
- Anomaly rows were imported without Lab status, Asset code, Sampling system, Oil grade and Oil brand. The app must fill what is printed on the PDF.
- Water test was left blank on imported rows. The app fills it.

## 4. Folder layout and modules

```
OilApp/
  OilApp (.exe on Windows)
  config/      site lookup, text memory, asset memory, settings (Excel)
  Inbox/       raw PDFs dropped here
  Archive/     1405-08/OA-000123.pdf
  Index.xlsx   appended on every Stage 1 run
  RawData.xlsx built by Stage 2
  Backups/     tracker copy before every merge
  Logs/
```

Modules: Reader (PDF to cases), Parser (case to fields), Organizer (Stage 1), Verifier, Datasheet builder, Review window, Merger and Writer, Lookups.

## 5. Stage 1: Organize

1. Scan Inbox for PDFs.
2. Read every page and group pages into cases by the Lab ID in the page header. The first page of a case is the page that holds the Header table. A case is 1 or 2 pages (data page, optional chart page).
3. One PDF file gets one serial (OA-000001, next number from a saved counter, never reused). Each case records the starting page inside that file.
4. Folder is taken from the report date of the file's first data page (1405/08/16 gives folder 1405-08). Each case keeps its own report date on its Index row. A file whose cases span more than one month is archived under the first page's month and every affected Index row is flagged MULTI_DATE_FILE.
5. Rename and move the file to Archive/1405-08/OA-xxxxxx.pdf.
6. Append one row per case to Index.xlsx: Lab ID, serial, starting page, page count (of the case: 1 or 2), archive path, report date (of the case, from its own page header), original file name, file size, SHA-256, time, status. Rows are only appended, never rewritten.
7. Order of operations: append an index row per case as Pending, move the file once, then mark every row Moved. A crash leaves Pending rows that Stage 2 reports.
8. Duplicates:
   - A file whose SHA-256 matches an existing Index row is moved whole to Inbox/Duplicates and logged. Nothing is re-serialed.
   - A new file (different hash) containing Lab IDs already in the index is imported normally. Those duplicate cases are flagged DUPLICATE_LAB_ID_IN_BATCH on their Index rows, skipped at extract time, and shown in review as Skipped (duplicate). Other cases in the file are still processed.
   - A Lab ID that appears twice inside one file is a hard hold: DUPLICATE_LAB_ID_IN_FILE.

## 6. Stage 2: Scan, review, merge

**Verify.** Every index row has its file. The file hash matches. The Lab ID is found at the recorded starting page. Files in Archive that are not in the index are listed. Report shown before anything continues.

**Extract.** The parser reads each case and writes RawData.xlsx with three sheets: Cases (one row per Lab ID; tracker headers first in tracker order, then extra PDF fields), Measurements, Flags.

**Older samples.** Each PDF also prints up to three older samples. All are written to RawData.xlsx with Is history = true. If an older Lab ID is already in the tracker, its RawData record also carries Already in tracker = true; the tracker is not touched. Merge rules:
- Not in tracker: imported as a History case (own row at the end of the table). Never pre-selected in review.
- Already in tracker: skipped silently, no tracker change, no PDF Import Log entry for that Lab ID. The RawData row remains for audit.

**Review window.** Table of cases with status and flags, the source PDF page beside it, editable cells (edits are recorded), filter for flagged cases, select some, all or none.

**Merge.** For each selected Lab ID:

- Not in tracker: new row at the end of the table.
- Already in tracker: fill empty cells in the same row only. If a filled cell differs from the PDF, flag it and leave it unchanged.
- A column is copied only if the tracker has a column with the same header. Columns without a match are ignored and listed in the report.
- Also adds the case to PDF Import Log and all its values to PDF Measurements (skipping Lab ID and measurement pairs already there).

## 7. PDF parsing spec

Source is the embedded text with positions and the drawn shapes. No OCR.

- **Case split:** by the Lab ID in the page header. The Page N From M line counts pages in the whole file, not in the case, and is ignored.
- **Header table:** Lab ID, Bottle ID, Date Sampled, Oil Hours, Unit Hours, Oil Added, Oil Change Date, Received Date, Analyse Date. Four columns: the current sample, then up to three older ones.
- **Columns are read by x-position** under each Lab ID, never by text order. Blank cells (missing Oil Added, a missing older sample, `/ /` dates) stay blank.
- **Measurement sections:** Wear Condition, Oil Parameters, Contaminant parameters, Additive Elements, and Additional Tests when present. Rows are matched by label, never by row number. An unknown label is kept as an extra measurement and flagged. The glued word `Value` is split off. Text results (for example `%0.1<<`) are kept as text.
- **Top block:** Code, Customer Name, Device (Name, Producer, Model, Hours, SamplePort, JobProject), Oil (Name, Producer, Type, Hours, Capacity, Add), Device Status, Advice, Observation.
- **Ratings:** the 12 letters are 4 samples times (Oil, Wear, Cont.), read by position. The footer legend words Normal, Caution and Warning are never used as data.
- **Highlights:** yellow and orange fills are read from the drawings and tied to cells by position. Stored in RawData only. Their meaning is not used in any rule.
- **Chart pages:** classified by page_header.lab_id being valid and fewer than 5 section bands being present. Chart titles (Fe, PQ, Al, Si, VIS100, Na) are confirmation only; if none is found the page is still a chart page and is flagged CHART_TITLES_NOT_FOUND. Nothing else on a chart page is read.
- **Rules location:** char decoding, drop-stream, band detection, sample columns, method/unit split, value parsing, water-limit stream order, highlight cell rule, code parts, site token-set matching and oil-brand fallback live in the manifest and are implemented literally from it. Where this blueprint and the manifest disagree, the manifest wins.

## 8. Field mapping: Oil samples sheet (columns A to AR)

| Col | Tracker column | PDF source and rule |
|---|---|---|
| A | Record ID | New case: `PDF-<Lab ID>`. Case already in tracker keeps its existing Record ID |
| B | Lab status | Current sample: Device Status (Normal, Caution / Borderline, Warning). History samples: worst of that sample's own Oil, Wear, Cont. letters (N < C < W). A disagreement between the current sample's Device Status and its worst letter raises STATUS_LETTER_DISAGREES (information only). Manifest ratings.lab_status_rule |
| C | Site | Job Project, via lookup (section 10) |
| D | Asset code | Code, via lookup and asset memory (section 10) |
| E | Sampling system | SamplePort, via text memory (section 9) |
| F | Sample date | Date Sampled |
| G | SMR at sample | Unit Hours |
| H | Oil hours | Oil Hours |
| I | Service interval | Not on PDF. Left blank and listed in Fields to review |
| J | Lab ID | Lab ID, 8 digits |
| K | Oil grade | Oil Type |
| L | Oil brand | oil_name if not blank, otherwise oil_producer (manifest top_block.oil_brand_rule), then brand_lookup in config. English names copied as printed. Persian names: font-cmap decode, text memory only on UNMAPPED_GLYPH |
| M to S | Fe, Cr, Pb, Cu, Sn, Al, Ni | Iron, Chromium, Lead, Copper, Tin, Aluminum, Nickel |
| T | Na | Sodium |
| U | K | Potassium. Not on the sample PDFs; filled only if the label appears |
| V | Si | Silicon |
| W | PQ | PQ |
| X | Viscosity 40 C | Viscosity @ 40 C, only when the row is present |
| Y | Viscosity 100 C | Viscosity @ 100 C |
| Z, AA | TAN, TBN | Filled only if the labels appear |
| AB | Soot | Soot Determination |
| AC | Water test | Water Crackle Test: `Negative`, or the printed text result |
| AD | Oil top-up | Oil Added as printed. Blank becomes 0 (existing imported rows do this) |
| AE | Oil change date | Oil Change Date. `/ /` is blank |
| AF | Analysis date | Analyse Date |
| AG | Bottle ID | Bottel ID (the lab's spelling) |
| AH | Equipment description | Device Name followed by Model, via text memory |
| AI | Fuel contamination | Filled only if a fuel label appears |
| AJ | Lab recommendation | Advice, via text memory |
| AK | Source actions | No PDF field. Not filled |
| AL | Latest retained per asset/system | Not filled for PDF rows. Only the hand-kept register rows carry it |
| AM | Viscosity (source temperature unspecified) | Same value as Viscosity @ 100 C (existing rows carry both) |
| AN | General Remarks | Hand-written summaries in the tracker. Not filled. Observation stays in RawData |
| AO to AR | PDF serial, starting page, archive path, report date | From Stage 1 |

The raw datasheet keeps every PDF field that has no tracker column (ratings, highlights, Observation, producer, capacity, TDPQ, boron, and so on), so nothing on the PDF is lost.

**PDF Import Log** is written in the existing format: Lab ID, `New` or `Existing`, Record ID, serial, starting page, archive path, report date, updated column numbers, fields to review.

**PDF Measurements** gets one row per Lab ID and printed label, every label on the case: Measurement, Method, Reported unit, Reported value.

## 9. Persian text

The ToUnicode map of these PDFs is lossy. Sample Sechaun pages 6–8 are reported to decode Persian as Hebrew and Latin garbage; this was observed in the text layer and is not yet re-verified per glyph. ToUnicode is never used for any output, fallback or memory key (manifest text_decoding.hard_rule).

**Primary path: font-cmap decode.** For every CID-font char, take its CID (the Identity-H code, equal to the glyph id), open the embedded FontFile2, build a reverse glyph-id to Unicode map from the font's cmap, take the lowest code point on collision, and cache per font object per file. This is manifest text_decoding.steps[1..7].

**Verification status.** The embedded fonts on Sechaun pages 6–8 each carry a cmap with 255 Persian code points. This is a feasibility gate only: it shows Persian entries exist, not that each glyph decodes to the right character. The per-glyph check (CID, font, chosen cmap entry, resulting Unicode for every glyph on those pages) is open work item 1. The 765-cell audit exercised the pdfminer route on these fields; it did not verify each glyph.

**Fallback path: text memory.** When a run decodes to U+FFFD, the run is flagged UNMAPPED_GLYPH, the cell is left blank, and the review window shows the PDF page next to it. The reviewer types the text once; the memory is keyed on the glyph sequence, not on ToUnicode text. Used for site name, sampling system, oil brand, equipment name and advice.

**Standard advice sentences repeat**, so the memory covers most of them. Unique sentences need typing once.

**Reversed symbols** such as `%0.1>>` are normalised to the tracker style (`%0.1<<`) only when the tracker's own distinct Water-test values use `<<` (manifest value_parsing.tracker_conventions). Otherwise the printed form is stored as is.

## 10. Site and asset resolution

**Site:** Job Project text, matched against a lookup of the five sites (D19, Copper Sarcheshme, Anomaly, Choghart, Sechaun). Unknown text leaves Site blank and flags the case.

**Asset code.** Tracker asset codes follow no single pattern: `107`, `19-1250`, `21-WA600`, `249-465`, `1-825`, `01-825`, `1250-5`, `2-850`, `850-2 (شهداب)`. So the app never builds a code. It does this:

1. Take the unit number from the Code (SHAHDAB-249-ENG gives 249, SHAHDAB-19-BIL-ENG gives 19).
2. Look in the tracker for asset codes at the same site, split into tokens at dashes and spaces, where one token equals that number (leading zeros ignored).
3. If the model digits printed on the PDF match exactly one candidate, use it. Else try the model digits in the Code (second numeric token). Else leave blank.
4. Exactly one candidate after the tie-breaks: fill it. More than one: leave blank and flag ASSET_AMBIGUOUS. A model filter that matches no candidate leaves the set unchanged. ASSET_UNMATCHED only when the unit filter itself yields no candidate.
5. Asset memory: when you choose an asset code in review, the pair (site, Code text) is saved in config, and the same Code resolves automatically from then on.

## 11. Writing to the tracker safely

The workbook has 7 tables, 1 chart (Site dashboard), conditional formatting, frozen panes and dynamic-array metadata. Common Excel libraries can drop charts and metadata on save, so the tracker is never round-tripped through one.

- The tracker is edited directly at file-format level: the workbook is a zip, and only the three target sheets (Oil samples, PDF Import Log, PDF Measurements), their table definitions and the shared strings are changed. Every other part is copied byte for byte.
- New rows extend the table range and copy the style of the last row.
- Before every merge: timestamped backup, refuse if Excel has the file open, write to a temp file then replace, reopen with an independent reader and verify row counts, table ranges and that all other parts are unchanged.
- Rollback is restoring the backup.
- Index.xlsx and RawData.xlsx are the app's own files and are written with a standard Excel library.

## 12. Checks and flags

- Lab ID in the page header differs from the Header table.
- Unit Hours decreases or jumps (for example 21128, 1499, 20880 in one sample).
- Dates out of order (received before sampled, oil change after sampling).
- Device Status disagrees with the sample's own rating letters: STATUS_LETTER_DISAGREES (information only).
- Column 1 Unit Hours differs from the top-block Hours: TOP_BLOCK_VS_TABLE_MISMATCH.
- Unknown label, unknown site text, unknown Persian string.
- A value that is not a number where a number is expected.
- Lab ID repeated in the same batch.
- Contradiction with an existing tracker value.
- Asset code unmatched or ambiguous.

## 13. Technology and packaging

- **Python 3.**
- **PyMuPDF**: page rendering (review-window preview), drawing extraction (section bands, highlights, status shapes), positions and high-level text. For CID fonts it is used for positions only. The CID-to-Unicode step goes through the verified route until the PyMuPDF alternative is tested.
- **pdfminer.six + fontTools**: pdfminer + fontTools is the verified route: 765 cells with values on both sides, 756 agree (98.8%), and all 9 disagreements are tracker-side entry errors (see audit log). 93 additional cells are tracker-blank and are filled from the PDF per §3 and §14.
- **PyMuPDF extract_font + get_texttrace**: possible alternative to pdfminer for the CID path. Not adopted until it reproduces the same 765/9 audit result: 756 agreements and the same 9 tracker-side divergences.
- **PySide6 (Qt)**: desktop window. Correct Persian shaping and right-to-left display, a fast table for thousands of rows, PDF page preview from PyMuPDF images. Display shaping is PySide6's job; parsing shaping is the decoder's job; they are never mixed.
- **PyInstaller one-folder build** (not cross-built): Windows build on Windows, Linux build on Linux. No installer. Config folder beside the app. No network use.

## 14. Test plan

The five sample PDFs are the test set. The tracker holds rows for the same Lab IDs and is the answer key, except for Iron, Magnesium, Water and Viscosity, which the earlier import missed (section 3); for those the PDF itself is the answer key.

1. Case count and page split correct for every file.
2. Every extracted value equals the tracker value for the same Lab ID, except the 9 rows listed in reference_test_cases.tracker_answer_key_divergences, where the PDF is the answer key; and every missed value is read correctly from the PDF.
3. Blank-cell cases pass (missing older samples, missing Oil Added, `/ /`, the 3-sample case in the Sechaun file).
4. Persian text memory and the unknown-string flow work.
5. Asset resolution: `SHAHDAB-249-ENG` gives `249-465`; the ambiguous Sechaun unit 2 is flagged.
6. A merge on a copy leaves the workbook identical except for filled cells, and the chart and tables survive.
7. A second run of the same PDFs adds nothing.
8. Sechaun reference file (شهداب سه چاهون6504_261107_202526.pdf):
   - 65040200 raises HOURS_NOT_MONOTONIC on Unit Hours (21350, 21128, 1499, 20880).
   - 65040191 raises HOURS_NOT_MONOTONIC (17704, then 17708): a real anomaly in the PDF, not a parser error.
   - 65040201 raises HOURS_NOT_MONOTONIC (354, 65335, 65089, 63291; current sample is the outlier). No sample case raises DATE_ORDER; it is tested synthetically.
   - 65040201 carries Soot Determination only in the current column; earlier columns stay blank.
   - 65040202 column 3 has yellow/orange highlights on Iron, Chromium, Aluminum, PQ, Silicon with rating letters N N N. No flag; rating stays N.
   - 65040202's Advice is the non-standard sentence (... بلامانع نداشته ولی روغن زودتر از زمان پیش بینی شده تعویض گردد), which must survive decode intact.
   - Chart pages 2, 6, 7, 8 are classified by page_header.lab_id plus absence of bands, not by titles; CHART_TITLES_NOT_FOUND where no title is readable.

## 15. Decisions (all closed)

| # | Decision | Closed as | Basis |
|---|---|---|---|
| 1 | Record ID for new rows | `PDF-<Lab ID>`; existing rows keep theirs | 322 imported rows use this format; matched register rows keep `MR-#####` |
| 2 | Lab status | Current sample: Device Status. History samples: worst of their own letters. STATUS_LETTER_DISAGREES when they differ | Manifest ratings.lab_status_rule. Lab ID 65040193 (letters N C N, Device Status Normal, tracker Normal) is the check case: worst-letter-for-all would give Caution, which is wrong |
| 3 | Latest retained (AL) | Not filled for PDF rows | Only register rows carry it; no PDF rows do |
| 4 | Service interval (I) | Blank, listed in Fields to review | Imported rows are blank and the log reports it missing |
| 5 | AH, AJ, AK, AN | AH from Device Name and Model, AJ from Advice, AK and AN not filled | AH, AJ, AK are empty in every tracker row; AN holds hand-written summaries |
| 6 | Oil top-up | Blank on PDF becomes 0 | Imported rows for 65040189, 65040200, 65040202 hold 0 |
| 7 | Older samples | Imported if missing, marked History, not pre-selected | Several older Lab IDs on the sample PDFs are not in the tracker |
| 8 | Desktop toolkit | PySide6 (Qt) | Persian text shaping and large tables |
| 9 | Index and raw datasheet names | `Index.xlsx` and `RawData.xlsx` | Naming only |
| 10 | Viscosity columns | Y and AM both get the 100 C value | Current-sample rows carry both columns |
| 11 | Tracker writing method | Direct file-format edit of the three sheets | Chart and metadata would not survive a library round trip |
| 12 | Persian text | Text memory is the baseline | Text layer is corrupted; no OCR |
| 13 | Persian decode primary path | Font-cmap via pdfminer + fontTools; text memory is the fallback for U+FFFD only | ToUnicode is lossy per page; sample Sechaun pages 6–8 produce Hebrew and Latin garbage, pages 1/3–5 produce recognisable Persian. Restated golden comparison: 765 cells with values on both sides, 756 agree, 9 tracker-side errors, 93 tracker holes filled from PDF. PyMuPDF extract_font + get_texttrace is a possible alternative, not adopted until it reproduces that result. Font cmaps with Persian entries confirmed on Sechaun pages 6–8. |
| 14 | ToUnicode as memory key | Never used | Would poison text memory with wrong characters |
| 15 | Chart-page classification | page_header.lab_id valid and fewer than 5 bands; titles are confirmation only | Chart pages have weak or missing titles |
| 16 | Folder date for multi-case files | First data page's report date; each case keeps its own; multi-month files flagged MULTI_DATE_FILE | One file can hold several cases over more than one month |
| 17 | Duplicate Lab ID in a multi-case file | File imported; duplicate cases flagged DUPLICATE_LAB_ID_IN_BATCH and skipped; other cases processed | One duplicate should not lose the other cases |
| 18 | Older samples already in tracker | Kept in RawData with Already in tracker = true; skipped silently at merge | Audit trail complete; tracker untouched |
| 19 | Highlights vs rating letters | Highlights are raw-only; a conflicting highlight raises no flag; the letter wins | Sechaun 65040202 column 3 |
| 20 | Water >> to << normalisation | Conditional on the tracker's own Water-test values; otherwise printed form kept | Avoids rewriting tracker spelling |
| 21 | Asset model tie-break | Model digits from the PDF first, then from the Code; else ASSET_AMBIGUOUS | Two sources; precedence must be explicit |
| 22 | PDF Measurements contradiction | Write skipped, flag MEASUREMENT_CONTRADICTION | Never-overwrite principle, with visibility |
| 23 | Document signature failure | Hold at Stage 1 preflight; never serial, never move | Prevents archive pollution |
