"""Regression test: parser output vs the tracker on the committed reference PDFs.

C04: reference PDFs and the historical tracker fixture are committed. Missing
or invalid fixtures fail the test rather than skipping.
Expected result (audit_summary.md): 756 agree, 9 known tracker-side divergences.
"""
from reference_fixtures import (
    ReferenceFixtureError,
    reference_pdfs,
    require_tracker_fixture,
)


def test_parser_matches_tracker_except_known_divergences():
    from openpyxl import load_workbook
    from oilapp.config import load_manifest
    from oilapp.parser import parse_file

    pdfs = reference_pdfs()
    tracker = require_tracker_fixture()
    divergences = {
        (r["lab_id"], r["field"]) for r in
        load_manifest()["reference_test_cases"]["tracker_answer_key_divergences"]["rows"]
    }
    cat = {r["label"]: r for r in load_manifest()["measurement_catalog"]["rows"]}

    try:
        wb = load_workbook(tracker, data_only=True)
    except Exception as exc:  # noqa: BLE001 - report the exact fixture problem
        raise ReferenceFixtureError(
            f"Could not read reference tracker workbook {tracker}: {exc}"
        ) from exc
    try:
        if "Oil samples" not in wb.sheetnames:
            raise ReferenceFixtureError(
                f"Reference tracker fixture {tracker} has no 'Oil samples' sheet; "
                f"found sheets {wb.sheetnames}."
            )
        ws = wb["Oil samples"]
        headers = [c.value for c in ws[3]]
        if not headers or "Lab ID" not in headers:
            raise ReferenceFixtureError(
                f"Reference tracker fixture {tracker} has no 'Lab ID' header in row 3."
            )
        ix = {name: i for i, name in enumerate(headers) if name is not None}
        rows = {}
        for row in ws.iter_rows(min_row=4, values_only=True):
            raw_lid = row[ix["Lab ID"]]
            if raw_lid in (None, ""):
                continue
            lid = str(raw_lid)
            if lid in rows:
                raise ReferenceFixtureError(
                    f"Duplicate Lab ID {lid!r} in reference tracker fixture {tracker}; "
                    f"refusing to overwrite tracker rows silently."
                )
            rows[lid] = row
    finally:
        wb.close()
    if not rows:
        raise ReferenceFixtureError(
            f"Reference tracker fixture {tracker} has no sample rows in 'Oil samples'."
        )

    agree, disagree_known, disagree_new = 0, 0, []
    matched_lab_ids = set()
    for pdf in pdfs:
        cases, _flags = parse_file(pdf)
        if not cases:
            raise ReferenceFixtureError(f"Parser produced no cases for reference PDF: {pdf}")
        for case in cases:
            for i, s in enumerate(case["samples"]):
                lid = s["lab_id_hyphenated"].replace("-", "")
                r = rows.get(lid)
                if r is None:
                    continue
                matched_lab_ids.add(lid)
                exp = {
                    "Sample date (Jalali)": s["date_sampled"],
                    "SMR at sample (h)": s["unit_hours"],
                    "Oil hours at sample (h)": s["oil_hours"],
                    "Bottle ID": s["bottle_id"],
                    "Oil change date (Jalali)": s["oil_change_date"],
                    "Analysis date (Jalali)": s["analyse_date"],
                }
                for m in case["meas"]:
                    spec = cat.get(m["label"])
                    if spec:
                        for col in spec["tracker_columns"]:
                            exp[col] = m["vals"][i].replace(" ", "")
                for field, v in exp.items():
                    if field not in ix:  # column added after that file was made
                        continue
                    tv = r[ix[field]]
                    if tv in (None, "") or v in (None, ""):
                        continue
                    if _same(v, tv):
                        agree += 1
                    elif (lid, field) in divergences:
                        disagree_known += 1
                    else:
                        disagree_new.append((lid, field, v, tv))
    assert matched_lab_ids, (
        f"No parsed reference sample Lab IDs matched rows in reference tracker {tracker}"
    )
    assert not disagree_new, f"new disagreements: {disagree_new}"
    assert disagree_known == 9
    assert agree == 756


def _same(a, b):
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return str(a).strip() == str(b).strip()
