# Flag guide

A flag belongs to the whole report, so the current sample and its older samples show the same report flags.

## Duplicates (review screen)

### DUPLICATE_ID_IN_BATCH

This Lab ID appears more than once in the current review. One copy is treated as the original (a current sample before an older-sample copy, then the earliest file). This row is a repeat.

**What to do:** Nothing. 'Exclude all duplicates' keeps it out. Untick that box only to choose this copy instead.

### DUPLICATE_FILE_IN_INDEX

Index.xlsx shows an earlier file already holds this file's Lab ID, for example a re-saved or re-downloaded copy of the same report.

**What to do:** Compare both PDFs. If this one is a corrected re-issue, correct the output file by hand: values already written are never overwritten.

### DUPLICATE_LAB_ID_IN_BATCH

The same finding as DUPLICATE_FILE_IN_INDEX, as written in the Status column of Index.xlsx.

**What to do:** See DUPLICATE_FILE_IN_INDEX.

## Already in the output file

### ALREADY_IN_TRACKER

The output file already has a row with this Lab ID. Not an error.

**What to do:** Current samples are ticked so blank cells get filled. Filled cells are never changed. Older samples already in the file are left as they are.

### MEASUREMENT_CONTRADICTION

A cell in the output file already holds a value that differs from the PDF. The file's value is kept. Listed in the summary after merging.

**What to do:** Open the PDF page and decide which is right. Edit the output file by hand if the PDF is right.

## Machine and asset

### ASSET_AMBIGUOUS

More than one asset code in the output file could be this machine, so 'Asset code' is left blank. Listed in the summary after merging.

**What to do:** Select the row, use 'Save asset choice...', then merge again.

### ASSET_UNMATCHED

No asset code could be set: the PDF has no usable Code. Listed in the summary after merging.

**What to do:** Type the asset code into the output file.

### SITE_UNKNOWN

The PDF's Job Project text matches none of the five known sites, so 'Site' is blank.

**What to do:** Check the Job Project on the PDF.

### BRAND_NOT_IN_LOOKUP

The printed oil brand is not in the app's brand list. It is written exactly as printed.

**What to do:** Check the spelling in the 'Oil brand' column.

## Dates and hours

### DATE_INVALID

A date on the report is not a real Jalali date.

**What to do:** Check the dates on the PDF page.

### DATE_ORDER

Dates are in an impossible order: sampled after received, or oil changed after sampling.

**What to do:** Check the dates on the PDF page.

### HOURS_NOT_MONOTONIC

Machine hours should fall from the current sample to older ones, but an older sample shows more.

**What to do:** Check the hours; the meter may have been replaced or mistyped.

### TOP_BLOCK_VS_TABLE_MISMATCH

Device or oil hours at the top of the report differ from the current sample's column in the table.

**What to do:** Check the PDF. The table column is what gets written.

### MULTI_DATE_FILE

One PDF holds reports from different months. It is archived under the first report's month.

**What to do:** Nothing, unless you sort the archive by month.

## Reading the report

### UNMAPPED_GLYPH

Some Persian or special characters could not be decoded.

**What to do:** Select the row, compare with the PDF page and use 'Resolve text...'.

### UNKNOWN_LABEL

The report has a measurement name the app does not know. It gets no column.

**What to do:** Look for it in the PDF Measurements sheet and tell the developer.

### NON_NUMERIC_VALUE

A value that should be a number is something else.

**What to do:** Check that value on the PDF page and in the output file.

### TEXT_RESULT

A text test (such as Water) shows an unusual result, not 'Negative' or a limit.

**What to do:** Read the result on the PDF; it may need attention.

### MISSING_REQUIRED_ROW

One or more expected measurements were not found on the report.

**What to do:** Check whether the lab printed them.

### MISSING_REQUIRED_SECTION

A whole expected section of measurements was not found.

**What to do:** Check the PDF: a page may be missing.

### STATUS_LETTER_DISAGREES

The overall status printed (Normal, Caution, Warning) differs from the worst rating letter.

**What to do:** For information. 'Lab status' follows the printed overall status.

### DUPLICATE_LAB_ID_IN_FILE

The same Lab ID occurs twice inside one PDF. Organize holds such a file in Inbox.

**What to do:** Check the PDF with the lab.

## File results (Organize step)

- **moved**: Processed and moved into Archive under a serial number.
- **duplicate**: An exact copy of a file processed before. Moved to Inbox/Duplicates.
- **held**: Left in Inbox: no report found in it, or one Lab ID occurs twice inside it.
- **error**: Processing failed. The log shows the technical reason.

## Not shown yet

UNKNOWN_PAGE (a page of an unrecognised kind) is detected but not yet shown on screen. CHART_TITLES_NOT_FOUND and RATING_SHAPE_MISMATCH are defined but not checked yet.
