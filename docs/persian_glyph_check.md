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

## Limits

- Checked on three pages (6, 7, 8 as one file). Other pages and the other four sample files are not covered by this check.
- The page images were read by eye, not compared by computer. The decoded strings were checked against the images for the fields listed above only.
- No sample case covers every Persian word in the tracker. Words not checked here may still decode wrongly; the golden comparison is the test for those.
