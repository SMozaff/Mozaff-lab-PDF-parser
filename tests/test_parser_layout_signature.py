"""A15: unsupported page coordinate systems and signatures must hold a PDF."""
from pathlib import Path

import fitz
import pytest

from oilapp import flag_guide, i18n, layout, parser
from oilapp.organizer import organize

PDF = Path(__file__).resolve().parents[1] / "examples/d19-6504_261107_202710.pdf"


@pytest.mark.parametrize("change,detail", [
    ("wide", "size"),
    ("rotated", "rotation"),
    ("cropped", "crop"),
    ("title", "title"),
    ("band", "band"),
    ("band_color", "band"),
    ("foreign_font", "font"),
    ("user_unit", "UserUnit"),
])
def test_invalid_page_layout_is_held_without_partial_import(tmp_path, change, detail):
    inbox = tmp_path / "Inbox"
    inbox.mkdir()
    path = inbox / "unsupported.pdf"
    with fitz.open(PDF) as doc:
        # Keep an earlier valid data/chart pair, then corrupt a data page.
        p = doc[2]
        if change == "wide":
            p.set_mediabox(fitz.Rect(0, 0, p.rect.width + 80, p.rect.height))
        elif change == "rotated":
            p.set_rotation(180)
        elif change == "cropped":
            p.set_cropbox(fitz.Rect(1, 1, p.rect.width - 1, p.rect.height - 1))
        elif change == "title":
            p.add_redact_annot(fitz.Rect(190, 18, 410, 45), fill=False)
            p.apply_redactions()
        elif change in ("band", "band_color"):
            # Alter the actual first section-band rectangle in the frozen PDF
            # copy, not a synthetic curve that pdfplumber might ignore.
            xref = p.get_contents()[0]
            contents = doc.xref_stream(xref)
            old = b"0.659 0.918 0.992 rg\r\n14.048 537.81 567.68 12.089 re"
            assert contents.count(old) == 1
            new = (old.replace(b"567.68", b"500.00") if change == "band"
                   else old.replace(b"0.659 0.918 0.992", b"0.200 0.200 0.200"))
            doc.update_stream(xref, contents.replace(old, new))
        elif change == "foreign_font":
            p.insert_text((20, 825), "Unrecognised font", fontname="helv", fontsize=6)
        elif change == "user_unit":
            doc.xref_set_key(p.xref, "UserUnit", "2")
        doc.save(path)
    before = path.read_bytes()
    with pytest.raises(layout.SampleAnchorError, match=rf"LAYOUT_NOT_RECOGNISED: page 3.*{detail}"):
        parser.parse_file(path)
    result = organize(tmp_path)
    assert len(result) == 1 and result[0].action == "held", result
    assert "page 3" in result[0].detail and detail in result[0].detail
    assert path.read_bytes() == before
    assert not (tmp_path / "Index.xlsx").exists()
    assert not (tmp_path / "config/serial_counter.json").exists()
    assert not list((tmp_path / "Archive").rglob("*.pdf"))
    assert not list((tmp_path / "config/parse_cache").glob("*.json"))


def test_manifest_dimension_tolerance_allows_small_width_variation(tmp_path):
    path = tmp_path / "within-tolerance.pdf"
    with fitz.open(PDF) as doc:
        p = doc[0]
        p.set_mediabox(fitz.Rect(0, 0, p.rect.width + 1, p.rect.height))
        doc.save(path)
    cases, flags = parser.parse_file(path)
    original, original_flags = parser.parse_file(PDF)
    assert cases == original and flags == original_flags


def test_valid_chart_page_with_unsupported_geometry_is_held(tmp_path):
    path = tmp_path / "chart.pdf"
    with fitz.open(PDF) as doc:
        p = doc[1]
        p.set_rotation(180)
        doc.save(path)
    with pytest.raises(layout.SampleAnchorError, match=r"LAYOUT_NOT_RECOGNISED: page 2.*rotation"):
        parser.parse_file(path)


def test_signature_hold_explanation_does_not_blame_sample_ids():
    detail = "LAYOUT_NOT_RECOGNISED: page 3: unsupported rotation 180"
    original = i18n.language()
    try:
        for language in ("en", "fa"):
            i18n.set_language(language)
            text = flag_guide.explain_file("held", detail)
            assert detail in text
            assert ("Left in Inbox" if language == "en" else "صندوق ورودی") in text
            assert ("Sample Lab IDs" if language == "en" else "تطبیق مطمئن") not in text
    finally:
        i18n.set_language(original)
