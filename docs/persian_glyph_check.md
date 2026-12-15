# Persian per-glyph check: Sechaun pages 6-8 (work item 1)

Source: `شهداب سه چاهون6504_261107_202526.pdf`, pages 6, 7, 8 (6250 glyphs).
Method: pdfminer + fontTools. For each char, CID is the glyph id (Identity-H). The cmap entry is taken from the embedded FontFile2 of that font. Unicode is the lowest code point mapping to the glyph.
Full table: `glyph_map_sechaun_p6_8.csv` (page, font, cid, cmap_glyph, unicode, char, position).

## Results

| Measure | Value |
|---|---|
| Glyphs decoded | 6250 |
| U+FFFD (no cmap entry) | 0 |
| Latin, digit, punctuation | 5641 |
| Arabic-script letters, base block (U+0600-06FF) | 236 (16 distinct) |
| Arabic presentation forms (U+FB50-FDFF, U+FE70-FEFF) | 373 |
| Hebrew | 0 |

The presentation forms are the contextual shapes of Persian letters (initial, final, medial). NFKC maps them to base letters.

## Decoded text checked against the page images

| Field | Decoded | Image |
|---|---|---|
| Device name | بیل مکانیکی | بیل مکانیکی |
| Producer | کوماتسو | کوماتسو |
| Sample port | موتور | موتور |
| Job project | معدن سه چاهون | معدن سه چاهون |
| Advice | با توجه به نتایج آزمایش ادامه کار روغن و دستگاه بلامانع است. | same |
| Oil name | (blank) | blank |

Water cell: منفی, which maps to `Negative` per the manifest.

## Conclusion

On these pages the font-cmap route produces Persian for every Persian glyph, with no unmapped glyphs and no Hebrew. The ToUnicode text previously reported as Hebrew is not used. Text memory is not needed for these pages.

## Limits (Sechaun pages 6-8 only)

- Checked on three pages (6, 7, 8 as one file). Page 1 of this file was not re-checked here (see below for the other four files' page 1).
- The page images were read by eye, not compared by computer. The decoded strings were checked against the images for the fields listed above only.
- No sample case covers every Persian word in the tracker. Words not checked here may still decode wrongly; the golden comparison is the test for those.

# Persian per-glyph check: D19, Copper Sarcheshme, Anomaly, Choghart (work item 1, continued)

Source files (`examples/` in this repo), all page 1 rasterized and compared by eye against the decoded text:
- `examples/d19-6504_261107_202710.pdf` (6 pages)
- `examples/شهداب مس سرچشمه6521-226.pdf` (Copper Sarcheshme, 2 pages)
- `examples/کانساران آنومالی 6504_261107_202813.pdf` (Anomaly, 2 pages)
- `examples/شهداب چغارت 6504_261107_202933.pdf` (Choghart, 14 pages)

Method: same as the Sechaun check above (pdfminer + fontTools, font-cmap route, ToUnicode never used), run over every page of each file. Full per-character tables: `glyph_map_d19.csv`, `glyph_map_copper_sarcheshme.csv`, `glyph_map_anomaly.csv`, `glyph_map_choghart.csv`.

## Results (all pages, all four files)

| Site | Pages | Glyphs decoded | U+FFFD | Arabic base (distinct) | Arabic presentation forms | Hebrew |
|---|---|---|---|---|---|---|
| D19 | 6 | 12,240 | 0 | 415 (22) | 579 | 0 |
| Copper Sarcheshme | 2 | 3,952 | 0 | 124 (17) | 195 | 0 |
| Anomaly | 2 | 3,570 | 0 | 168 (19) | 277 | 0 |
| Choghart | 14 | 30,876 | 0 | 1,022 (23) | 1,434 | 0 |

Zero unmapped glyphs (U+FFFD) and zero Hebrew on all four files, across every page.

## Decoded text checked against the page images (page 1 of each)

| Site | Field | Decoded | Image |
|---|---|---|---|
| D19 | Device name | دامپتراک | دامپتراک |
| D19 | Device producer | کوماتسو | کوماتسو |
| D19 | Oil producer | نفت پارس | نفت پارس |
| D19 | Sample port | موتور | موتور |
| D19 | Job project | D19 معدن | D19 معدن |
| D19 | Water | منفی (x4) | منفی (x4) |
| Copper Sarcheshme | Device name | گریدر | گریدر |
| Copper Sarcheshme | Device producer | کوماتسو | کوماتسو |
| Copper Sarcheshme | Job project | مس سرچشمه | مس سرچشمه |
| Copper Sarcheshme | Water | منفی (x4) | منفی (x4) |
| Anomaly | Device name | بیل مکانیکی | بیل مکانیکی |
| Anomaly | Oil name | DAYAN DIESEL KMT | DAYAN DIESEL KMT |
| Anomaly | Oil producer | DAYAN | DAYAN |
| Anomaly | Job project | آنومالی شمالی | آنومالی شمالی |
| Anomaly | Advice | ادامه کار روغن و دستگاه فعلا مانعی نداشته ولی دستگاه تحت مراقبت باشد. دلیل غیرعادی بودن حجم سرریز بررسی شود. | same |
| Choghart | Device name | لودر | لودر |
| Choghart | Device producer | کوماتسو | کوماتسو |
| Choghart | Job project | چغارت | چغارت |
| Choghart | Water | منفی (x4) | منفی (x4) |

All advice/observation boilerplate text (the long shared paragraph starting "با توجه به نتایج آزمایشهای انجام شده...") also matches on D19, Copper Sarcheshme and Choghart.

## Conclusion

On page 1 of all four remaining sample files, and across every page for the glyph-level count, the font-cmap route produces correct Persian with zero unmapped glyphs and zero Hebrew. Combined with the Sechaun result, all five sites now have a glyph-level pass with zero U+FFFD.

## Limits (D19, Copper Sarcheshme, Anomaly, Choghart)

- Visual spot-check (decoded text vs. page image) was done on page 1 only of each file; later pages (2-14, depending on file) were included in the glyph-count statistics above but not individually read against images.
- As with Sechaun, this does not cover every Persian word in the tracker — the golden comparison remains the test for words not explicitly checked here.
