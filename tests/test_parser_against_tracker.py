"""Regression test: parser output vs the tracker on the sample PDFs.

Skipped when the sample PDFs or the tracker are not present (they are not in the repository).
Expected result (audit_summary.md): 756 agree, 9 known tracker-side divergences.
"""
import csv
import os
import pathlib
import pytest

SAMPLES = pathlib.Path(os.environ.get("OILAPP_SAMPLES", "/mnt/user-data/uploads"))
TRACKER = pathlib.Path(__file__).parent / "fixtures" / "tracker_1405_old_layout.xlsx"


@pytest.mark.skipif(not (TRACKER.exists() and any(SAMPLES.glob("*.pdf"))), reason="sample PDFs / tracker not available")
def test_parser_matches_tracker_except_known_divergences():
    from openpyxl import load_workbook
    from oilapp.parser import parse_file as _pf
    def parse_file(p):
        return _pf(p)[0]
    from oilapp.config import load_manifest

    divergences = {(r["lab_id"], r["field"]) for r in
                   load_manifest()["reference_test_cases"]["tracker_answer_key_divergences"]["rows"]}
    wb = load_workbook(TRACKER, data_only=True)
    ws = wb["Oil samples"]
    h = [c.value for c in ws[3]]
    ix = {n: i for i, n in enumerate(h)}
    rows = {str(r[ix["Lab ID"]]): r for r in ws.iter_rows(min_row=4, values_only=True)}
    cat = {r["label"]: r for r in load_manifest()["measurement_catalog"]["rows"]}

    agree, disagree_known, disagree_new = 0, 0, []
    for pdf in sorted(SAMPLES.glob("*.pdf")):
        for case in parse_file(pdf):
            for i, s in enumerate(case["samples"]):
                lid = s["lab_id_hyphenated"].replace("-", "")
                r = rows.get(lid)
                if r is None:
                    continue
                exp = {"Sample date (Jalali)": s["date_sampled"], "SMR at sample (h)": s["unit_hours"],
                       "Oil hours at sample (h)": s["oil_hours"], "Bottle ID": s["bottle_id"],
                       "Oil change date (Jalali)": s["oil_change_date"], "Analysis date (Jalali)": s["analyse_date"]}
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
    assert not disagree_new, f"new disagreements: {disagree_new}"
    assert disagree_known == 9
    assert agree == 756


def _same(a, b):
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return str(a).strip() == str(b).strip()
