"""Plain-language explanation of every flag and skip reason.

One source for the in-app guide, the table tooltips and docs/FLAGS.md
(regenerate with:  python -m oilapp.flag_guide > docs/FLAGS.md).
"""
from .i18n import tr, technical_detail

_SEARCH_CHARS = str.maketrans(
    "يىك۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩_\u200c",
    "ییک01234567890123456789  ",
)

# (flag, meaning, what to do)
GROUPS = [
    ("Duplicates (review screen)", [
        ("DUPLICATE_ID_IN_BATCH",
         "This Lab ID appears more than once in the current review. One copy is treated as the original "
         "(a current sample before an older-sample copy, then the earliest file). This row is a repeat.",
         "Nothing. 'Exclude all duplicates' keeps it out. Untick that box only to choose this copy instead."),
        ("DUPLICATE_FILE_IN_INDEX",
         "Index.xlsx shows an earlier file already holds this file's Lab ID, for example a re-saved or "
         "re-downloaded copy of the same report.",
         "Compare both PDFs. If this one is a corrected re-issue, correct the output file by hand: values "
         "already written are never overwritten."),
        ("DUPLICATE_LAB_ID_IN_BATCH",
         "The same finding as DUPLICATE_FILE_IN_INDEX, as written in the Status column of Index.xlsx.",
         "See DUPLICATE_FILE_IN_INDEX."),
    ]),
    ("Already in the output file", [
        ("ALREADY_IN_TRACKER",
         "The output file already has a row with this Lab ID. Not an error.",
         "Current samples are ticked so blank cells get filled. Filled cells are never changed. Older samples "
         "already in the file are left as they are."),
        ("MEASUREMENT_CONTRADICTION",
         "A cell in the output file already holds a value that differs from the PDF. The file's value is kept. "
         "Listed in the summary after merging.",
         "Open the PDF page and decide which is right. Edit the output file by hand if the PDF is right."),
    ]),
    ("Machine and asset", [
        ("ASSET_AMBIGUOUS",
         "Not raised any more: 'Asset code' is always the PDF's full Code.",
         "Nothing to do."),
        ("ASSET_UNMATCHED",
         "No asset code could be set: the PDF has no usable Code. Listed in the summary after merging.",
         "Type the asset code into the output file."),
        ("SITE_UNKNOWN",
         "The PDF's Job Project text matches none of the five known sites, so 'Site' is blank.",
         "Check the Job Project on the PDF."),
        ("BRAND_NOT_IN_LOOKUP",
         "The printed oil brand is not in the app's brand list. It is written exactly as printed.",
         "Check the spelling in the 'Oil brand' column."),
    ]),
    ("Dates and hours", [
        ("DATE_INVALID", "A date on the report is not a real Jalali date.",
         "Check the dates on the PDF page."),
        ("DATE_ORDER",
         "Dates are in an impossible order: sampled after received, or oil changed after sampling.",
         "Check the dates on the PDF page."),
        ("HOURS_NOT_MONOTONIC",
         "Machine hours should fall from the current sample to older ones, but an older sample shows more.",
         "Check the hours; the meter may have been replaced or mistyped."),
        ("TOP_BLOCK_VS_TABLE_MISMATCH",
         "Device or oil hours at the top of the report differ from the current sample's column in the table.",
         "Check the PDF. The table column is what gets written."),
        ("MULTI_DATE_FILE",
         "One PDF holds reports from different months. It is archived under the first report's month.",
         "Nothing, unless you sort the archive by month."),
    ]),
    ("Reading the report", [
        ("UNMAPPED_GLYPH", "Some Persian or special characters could not be decoded.",
         "Select the row, compare with the PDF page and use 'Resolve text...'."),
        ("UNKNOWN_LABEL", "The report has a measurement name the app does not know. It gets no column.",
         "Look for it in RawData.xlsx (Cases) and tell the developer."),
        ("NON_NUMERIC_VALUE", "A value that should be a number is something else.",
         "Check that value on the PDF page and in the output file."),
        ("TEXT_RESULT", "A text test (such as Water) shows an unusual result, not 'Negative' or a limit.",
         "Read the result on the PDF; it may need attention."),
        ("MISSING_REQUIRED_ROW", "One or more expected sample-table rows or measurement rows were not found on the report.",
         "Compare the report with the extracted values; do not fill unknown values by guessing."),
        ("MISSING_REQUIRED_SECTION", "A whole expected section of measurements was not found.",
         "Check the PDF: a page may be missing."),
        ("STATUS_LETTER_DISAGREES",
         "The overall status printed (Normal, Caution, Warning) differs from the worst rating letter.",
         "For information. 'Lab status' follows the printed overall status."),
        ("DUPLICATE_LAB_ID_IN_FILE",
         "The same Lab ID occurs twice inside one PDF. Organize holds such a file in Inbox.",
         "Check the PDF with the lab."),
    ]),
]

FILE_OUTCOMES = [
    ("moved", "Processed and moved into Archive under a serial number."),
    ("duplicate", "An exact copy of a file processed before. Moved to Inbox/Duplicates."),
    ("held", "Left in Inbox: no report found in it, or one Lab ID occurs twice inside it."),
    ("error", "Processing failed. The log shows the technical reason."),
]

NOT_SHOWN = (
    "UNKNOWN_PAGE (a page of an unrecognised kind) is detected but not yet shown on screen. "
    "CHART_TITLES_NOT_FOUND and RATING_SHAPE_MISMATCH are defined but not checked yet."
)

_BY_NAME = {flag: (meaning, action) for _, rows in GROUPS for flag, meaning, action in rows}


def _flag_title(flag: str) -> str:
    label = tr(flag)
    return flag if label == flag else f"{label} ({flag})"


def describe(flag: str) -> str:
    meaning, action = _BY_NAME.get(flag, ("No explanation available.", ""))
    return f"{_flag_title(flag)}: {tr(meaning)}" + (f"\n{tr('What to do:')} {tr(action)}" if action else "")


def explain_file(action: str, detail: str) -> str:
    """Why a file was not processed, in plain words."""
    if action == "duplicate":
        return tr("Exact copy of a file processed before. Moved to Inbox/Duplicates.")
    if action == "held" and detail.startswith("DUPLICATE_LAB_ID_IN_FILE"):
        ids = detail.partition(":")[2].strip()
        return tr("The same Lab ID occurs twice inside this file ({ids}). Left in Inbox.").format(ids=ids)
    if action == "held" and (detail.startswith("LAB_ID_MISMATCH_PAGE_HEADER_VS_TABLE")
                             or (detail.startswith("LAYOUT_NOT_RECOGNISED") and ", Lab ID " in detail)):
        return tr("Sample Lab IDs could not be matched safely ({detail}). Left in Inbox.").format(detail=technical_detail(detail))
    if action == "held" and detail.startswith("LAYOUT_NOT_RECOGNISED"):
        return tr("No lab report was found in it (is it the supported report layout?). Left in Inbox.") + f" ({technical_detail(detail)})"
    if action == "held":
        return tr("No lab report was found in it (is it the supported report layout?). Left in Inbox.")
    return tr("Processing failed ({detail}). Check whether the file is damaged.").format(detail=technical_detail(detail))


def search_markdown(query: str) -> str:
    """The guide, narrowed to entries containing every word of the query.
    Underscores and spaces are interchangeable, so "date order" finds DATE_ORDER."""
    def plain(text):
        return text.casefold().translate(_SEARCH_CHARS)

    words = plain(query).split()
    if not words:
        return as_markdown()
    lines = []
    for title, rows in GROUPS + [("File results (Organize step)", [(n, t, "") for n, t in FILE_OUTCOMES])]:
        hits = [r for r in rows
                if all(w in plain(" ".join((title, tr(title), tr(r[0])) + r + (tr(r[1]), tr(r[2]) if r[2] else "")))
                       for w in words)]
        if hits:
            lines += [f"## {tr(title)}", ""]
            for name, meaning, action in hits:
                lines += [f"### {_flag_title(name) if action else tr(name)}", "", tr(meaning), ""]
                if action:
                    lines += [f"**{tr('What to do:')}** {tr(action)}", ""]
    return "\n".join(lines) or tr("Nothing matches. Try one word, such as **date** or **duplicate**.")


def as_markdown() -> str:
    lines = [f"# {tr('Flag guide')}", "",
             tr("A flag belongs to the whole report, so the current sample and its older samples show the same "
                "report flags."), ""]
    for title, rows in GROUPS:
        lines += [f"## {tr(title)}", ""]
        for flag, meaning, action in rows:
            lines += [f"### {_flag_title(flag)}", "", tr(meaning), "", f"**{tr('What to do:')}** {tr(action)}", ""]
    lines += [f"## {tr('File results (Organize step)')}", ""]
    lines += [f"- **{tr(name)}**: {tr(text)}" for name, text in FILE_OUTCOMES]
    lines += ["", f"## {tr('Not shown yet')}", "", tr(NOT_SHOWN)]
    return "\n".join(lines)


if __name__ == "__main__":
    print(as_markdown())
