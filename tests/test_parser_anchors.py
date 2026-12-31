"""A08: missing or ambiguous sample identities must hold the entire PDF."""
from pathlib import Path
from types import SimpleNamespace

import fitz
import pytest

from oilapp import flag_guide, i18n, layout, parser
from oilapp.organizer import organize

PDF = Path(__file__).resolve().parents[1] / "examples/d19-6504_261107_202710.pdf"
IDS = ["6504-0189", "6457-0080", "6429-0103", "6402-0083"]
XS = [238.66, 312.53, 390.82, 470.61]


def word(text, x, y, *, font="Arial", center=4):
    return [{"text": c, "x0": x + i * 3.5, "x1": x + i * 3.5 + 3,
             "top": y + center - 3, "bottom": y + center + 3,
             "fontname": font, "size": 6} for i, c in enumerate(text)]


def data(ids=IDS, *, header="65040189", label="Lab ID", shift=0, center=4,
         extra=(), bands=()):
    chars = word(label, 19, 306 + shift, center=center)
    for i, lab in enumerate(ids):
        if lab:
            chars += word(lab, XS[i], 306 + shift, center=center)
    chars += list(extra)
    return {"type": "data", "p": SimpleNamespace(page_number=7), "chars": chars,
            "bands": list(bands), "lab": header, "date": "1405/08/16"}


@pytest.mark.parametrize("ids,header,label", [
    ([], "65040189", "Lab ID"),
    (["", *IDS[1:]], "65040189", "Lab ID"),
    ([IDS[0], "", *IDS[2:]], "65040189", "Lab ID"),
    ([IDS[0], "invalid", *IDS[2:]], "65040189", "Lab ID"),
    (IDS, "65049999", "Lab ID"),
    (IDS, "", "Lab ID"),
    (IDS, "65040189", "Other row"),
])
def test_missing_or_ambiguous_anchor_refused(ids, header, label):
    with pytest.raises(ValueError, match=r"page 7.*Lab ID"):
        layout.parse_case(data(ids, header=header, label=label))


def test_extra_anchor_outside_supported_columns_refused():
    # An extra complete ID outside the supported rating groups is not a sample.
    with pytest.raises(ValueError, match=r"page 7.*Lab ID"):
        layout.parse_case(data(extra=word("6504-9999", 550, 306)))


def test_two_anchors_in_one_slot_refused():
    with pytest.raises(ValueError, match=r"page 7.*Lab ID"):
        layout.parse_case(data(IDS[:1], extra=word("6504-9999", 278, 306)))


def test_header_mismatch_uses_manifest_hold_code():
    with pytest.raises(ValueError, match="LAB_ID_MISMATCH_PAGE_HEADER_VS_TABLE"):
        layout.parse_case(data(header="65049999"))


def test_hold_explanation_identifies_anchor_problem_in_both_languages():
    detail = "LAYOUT_NOT_RECOGNISED: page 7, Lab ID '65040189': no sample Lab ID anchors"
    previous = i18n.language()
    try:
        for language in ("en", "fa"):
            i18n.set_language(language)
            reason = flag_guide.explain_file("held", detail)
            assert detail in reason
            assert ("Left in Inbox" if language == "en" else "صندوق ورودی") in reason
    finally:
        i18n.set_language(previous)


def test_trailing_anchor_missing_but_rating_present_refused():
    with pytest.raises(ValueError, match=r"page 7.*Lab ID"):
        layout.parse_case(data(IDS[:3], extra=word("NNN", 470, 276, font="Arial,Bold")))


def test_trailing_anchor_missing_but_sample_metadata_present_refused():
    extra = word("Unit Hours", 19, 340) + word("100", 470, 340)
    with pytest.raises(ValueError, match=r"page 7.*Lab ID"):
        layout.parse_case(data(IDS[:3], extra=extra))


def test_trailing_anchor_missing_but_measurement_present_refused():
    bands = [{"top": 300, "bottom": 304}, {"top": 400, "bottom": 410}]
    extra = word("Iron", 19, 420) + word("42", 470, 420)
    with pytest.raises(ValueError, match=r"page 7.*Lab ID"):
        layout.parse_case(data(IDS[:3], extra=extra, bands=bands))


@pytest.mark.parametrize("count", [1, 2, 3, 4])
def test_valid_contiguous_columns_keep_exact_id_and_order(count):
    case = layout.parse_case(data(IDS[:count]))
    assert case["anchors"] == XS[:count]
    assert [s["lab_id_hyphenated"] for s in case["samples"]] == IDS[:count]


def test_lab_id_row_located_using_manifest_tolerance():
    case = layout.parse_case(data(IDS[:2], shift=3, center=6))
    assert [s["lab_id_hyphenated"] for s in case["samples"]] == IDS[:2]


def test_empty_sample_case_has_controlled_diagnostic():
    with pytest.raises(ValueError, match="Lab ID"):
        parser._case_flags({"lab_id": "65040189", "start": 7, "samples": []})


@pytest.mark.parametrize("page_index", [0, 2])
def test_real_pdf_missing_anchor_is_held_without_any_partial_import(tmp_path, page_index):
    inbox = tmp_path / "Inbox"
    inbox.mkdir()
    bad = inbox / "bad.pdf"
    # The six-page source has data pages 1, 3 and 5. Erase IDs on either
    # the first or second data page of a copy, testing all-or-nothing even
    # after a valid earlier case has already been parsed.
    with fitz.open(PDF) as doc:
        page = doc[page_index]
        page.add_redact_annot(fitz.Rect(230, 305, 550, 314), fill=False)
        page.apply_redactions()
        doc.save(bad)
    before = bad.read_bytes()
    result = organize(tmp_path)
    assert len(result) == 1
    assert result[0].action == "held", result[0]
    assert f"page {page_index + 1}" in result[0].detail and "Lab ID" in result[0].detail
    assert bad.read_bytes() == before
    assert not (tmp_path / "Index.xlsx").exists()
    assert not (tmp_path / "config/serial_counter.json").exists()
    assert not list((tmp_path / "Archive").rglob("*.pdf"))
    assert not list((tmp_path / "config/parse_cache").glob("*.json"))
