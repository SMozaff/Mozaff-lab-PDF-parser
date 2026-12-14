# Flag status (manifest v1.2, validation.flag_case)

| Flag | Status | Where |
|---|---|---|
| HOURS_NOT_MONOTONIC | implemented, tested | flags.py, parser.py |
| DATE_INVALID | implemented, tested | flags.py |
| DATE_ORDER | implemented, tested (synthetic only; no sample triggers it) | flags.py |
| TOP_BLOCK_VS_TABLE_MISMATCH | implemented, tested | flags.py |
| STATUS_LETTER_DISAGREES | implemented, fires on 65040193, 65040196 | flags.py |
| NON_NUMERIC_VALUE, TEXT_RESULT | implemented, tested | flags.py |
| UNKNOWN_LABEL | implemented | flags.py |
| MISSING_REQUIRED_ROW | implemented | flags.py |
| SITE_UNKNOWN | implemented | flags.py |
| ASSET_AMBIGUOUS, ASSET_UNMATCHED | implemented, tested | asset.py |
| UNMAPPED_GLYPH | implemented (any U+FFFD in a case field) | parser.py |
| DUPLICATE_LAB_ID_IN_FILE | implemented | parser.py |
| MULTI_DATE_FILE | implemented | parser.py |
| UNKNOWN_PAGE | implemented (file-level) | parser.py |
| BRAND_NOT_IN_LOOKUP | implemented against config_seeds.brand_lookup | parser.py |
| MISSING_REQUIRED_SECTION | implemented | parser.py |
| CHART_TITLES_NOT_FOUND | deferred: chart-page titles are not read yet | needs chart title reader |
| RATING_SHAPE_MISMATCH | deferred: needs the shape colour of each rating mark | needs shape reader |
| DUPLICATE_LAB_ID_IN_BATCH | deferred to merge: needs the tracker and other files | merge stage |
| MEASUREMENT_CONTRADICTION | deferred to merge: needs the PDF Measurements sheet | merge stage |
