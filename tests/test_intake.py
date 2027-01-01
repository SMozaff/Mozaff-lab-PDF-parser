"""Stage 1 source picking: files, a zip of PDFs, or a folder of PDFs, all
landing in root/Inbox so the existing organize() pipeline runs unchanged."""
import zipfile
from pathlib import Path

import pytest

from oilapp.intake import intake_sources


def _make_pdf(path: Path, content: bytes = b"%PDF-1.4 fake"):
    path.write_bytes(content)
    return path


def test_individual_pdf_files_land_in_inbox(tmp_path):
    root = tmp_path / "app"
    src_dir = tmp_path / "picked"
    src_dir.mkdir()
    a = _make_pdf(src_dir / "a.pdf")
    b = _make_pdf(src_dir / "b.pdf", b"%PDF-1.4 other")

    result = intake_sources(root, [a, b])

    assert len(result.placed) == 2
    assert {p.name for p in result.placed} == {"a.pdf", "b.pdf"}
    for p in result.placed:
        assert p.parent == root / "Inbox"
        assert p.exists()
    assert result.skipped == []


def test_non_pdf_file_is_skipped_not_copied(tmp_path):
    root = tmp_path / "app"
    src_dir = tmp_path / "picked"
    src_dir.mkdir()
    txt = src_dir / "notes.txt"
    txt.write_text("hello")

    result = intake_sources(root, [txt])

    assert result.placed == []
    assert result.skipped == [("notes.txt", "not a .pdf or .zip file or a folder")]
    assert not (root / "Inbox" / "notes.txt").exists()


def test_folder_of_pdfs_non_recursive(tmp_path):
    root = tmp_path / "app"
    src_dir = tmp_path / "picked"
    src_dir.mkdir()
    _make_pdf(src_dir / "one.pdf")
    _make_pdf(src_dir / "two.pdf", b"%PDF-1.4 two")
    (src_dir / "readme.txt").write_text("not a pdf")
    nested = src_dir / "nested"
    nested.mkdir()
    _make_pdf(nested / "hidden.pdf")  # should NOT be picked up (non-recursive)

    result = intake_sources(root, [src_dir])

    assert {p.name for p in result.placed} == {"one.pdf", "two.pdf"}
    assert ("readme.txt", "not a .pdf file") in result.skipped
    assert not (root / "Inbox" / "hidden.pdf").exists()


def test_zip_of_pdfs_extracted_flat_into_inbox(tmp_path):
    root = tmp_path / "app"
    zpath = tmp_path / "batch.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("one.pdf", "%PDF-1.4 one")
        zf.writestr("subdir/two.pdf", "%PDF-1.4 two")
        zf.writestr("readme.txt", "not a pdf")

    result = intake_sources(root, [zpath])

    assert {p.name for p in result.placed} == {"one.pdf", "two.pdf"}
    for p in result.placed:
        assert p.parent == root / "Inbox"  # flattened, no subdir/ kept
    assert ("readme.txt", "not a .pdf file") in result.skipped


def test_zip_with_path_traversal_member_is_rejected_not_extracted(tmp_path):
    root = tmp_path / "app"
    zpath = tmp_path / "evil.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("../../etc/evil.pdf", "%PDF-1.4 evil")
        zf.writestr("safe.pdf", "%PDF-1.4 safe")

    result = intake_sources(root, [zpath])

    assert {p.name for p in result.placed} == {"safe.pdf"}
    skipped_names = [name for name, _ in result.skipped]
    assert any("evil.pdf" in n for n in skipped_names)
    # Nothing escaped Inbox.
    assert not (tmp_path / "etc").exists()


def test_bad_zip_file_raises_intake_error(tmp_path):
    root = tmp_path / "app"
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"not actually a zip")

    from oilapp.intake import IntakeError
    with pytest.raises(IntakeError):
        intake_sources(root, [bad])


def test_nonexistent_source_is_skipped_not_raised(tmp_path):
    root = tmp_path / "app"
    missing = tmp_path / "does_not_exist.pdf"

    result = intake_sources(root, [missing])

    assert result.placed == []
    assert result.skipped == [(str(missing), "does not exist")]


def test_mixed_sources_in_one_call(tmp_path):
    root = tmp_path / "app"
    src_dir = tmp_path / "picked"
    src_dir.mkdir()
    direct_pdf = _make_pdf(tmp_path / "direct.pdf")
    _make_pdf(src_dir / "folder_one.pdf")
    zpath = tmp_path / "batch.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("zip_one.pdf", "%PDF-1.4 zip")

    result = intake_sources(root, [direct_pdf, src_dir, zpath])

    assert {p.name for p in result.placed} == {"direct.pdf", "folder_one.pdf", "zip_one.pdf"}


def test_duplicate_filenames_across_sources_get_unique_names(tmp_path):
    root = tmp_path / "app"
    src_dir = tmp_path / "picked"
    src_dir.mkdir()
    _make_pdf(src_dir / "same.pdf", b"%PDF-1.4 A")
    zpath = tmp_path / "batch.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("same.pdf", "%PDF-1.4 B")

    result = intake_sources(root, [src_dir, zpath])

    assert len(result.placed) == 2
    names = sorted(p.name for p in result.placed)
    assert names == ["same (1).pdf", "same.pdf"] or names == ["same.pdf", "same (1).pdf"]


def test_intake_reports_terminal_outcomes(tmp_path):
    from oilapp.intake import intake_sources
    root = tmp_path / "work"
    pdf = tmp_path / "file.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    events = []
    result = intake_sources(root, [pdf, tmp_path / "missing.pdf"], progress=events.append)
    assert len(result.placed) == len(result.skipped) == 1
    assert [ev.outcome for ev in events] == ["added", "skipped"]
