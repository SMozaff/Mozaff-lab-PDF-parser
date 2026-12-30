"""C04: committed reference-fixture discovery, validation, and false-pass guards."""
import shutil

import pytest

from reference_fixtures import (
    DEFAULT_SAMPLES,
    GOLDEN_DIR,
    ROOT,
    TRACKER_FIXTURE,
    ReferenceFixtureError,
    check_case_sets,
    collect_case_results,
    load_goldens,
    load_reference_fixtures,
    reference_pdfs,
    require_tracker_fixture,
    resolve_samples_dir,
)

EXPECTED_SOURCE_HASHES = {
    "655f5bb26850203ee1168dc79813f5566191ff3e569311716577fa1ab95ae291",
    "1e4d315cd98b061b4d5105ce4361e29a6c2a27533d764cb7e5703ab1b7f09a2c",
    "0cc2e1518a41b78748480e19d2eccf3474fa6eb846765912e39de444d020fada",
    "96368d6ecba9b9021a62c825543cbdfa2f176bb283438045bffd4d12fe77393e",
    "d0bdbfac39f5cba8de1ca26a44eac091bf0233a7e4a0e93b1b7ede116c9a1a35",
}


# A. Default discovery from a clean checkout
def test_default_discovery_from_clean_checkout(monkeypatch):
    monkeypatch.delenv("OILAPP_SAMPLES", raising=False)
    fixtures = load_reference_fixtures()
    assert fixtures.samples_dir == DEFAULT_SAMPLES.resolve()
    assert len(fixtures.pdfs) == 5
    assert len(fixtures.goldens) == 18
    assert len(fixtures.pdf_hashes) == 5
    assert set(fixtures.pdf_hashes) == EXPECTED_SOURCE_HASHES
    assert all(pdf.parent == DEFAULT_SAMPLES.resolve() for pdf in fixtures.pdfs)
    assert require_tracker_fixture() == TRACKER_FIXTURE.resolve()
    assert len(list(GOLDEN_DIR.glob("*.json"))) == 18


# B. Discovery from a different working directory
def test_discovery_is_independent_of_working_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("OILAPP_SAMPLES", raising=False)
    monkeypatch.chdir(tmp_path)
    assert resolve_samples_dir() == DEFAULT_SAMPLES.resolve()
    fixtures = load_reference_fixtures()
    assert fixtures.samples_dir == DEFAULT_SAMPLES.resolve()
    assert len(fixtures.pdfs) == 5
    assert len(fixtures.goldens) == 18
    assert require_tracker_fixture() == TRACKER_FIXTURE.resolve()


# C. Valid OILAPP_SAMPLES override
def test_valid_samples_override_is_used(tmp_path, monkeypatch):
    override = tmp_path / "override-samples"
    override.mkdir()
    for pdf in sorted(DEFAULT_SAMPLES.glob("*.pdf")):
        shutil.copy2(pdf, override / pdf.name)

    monkeypatch.setenv("OILAPP_SAMPLES", str(override))
    assert resolve_samples_dir() == override.resolve()
    assert reference_pdfs() == sorted(p.resolve() for p in override.glob("*.pdf"))
    fixtures = load_reference_fixtures()
    assert fixtures.samples_dir == override.resolve()
    assert {pdf.parent for pdf in fixtures.pdfs} == {override.resolve()}
    assert len(fixtures.pdfs) == 5

    # A relative override continues to resolve against the current directory.
    monkeypatch.chdir(ROOT)
    monkeypatch.setenv("OILAPP_SAMPLES", "examples")
    assert resolve_samples_dir() == DEFAULT_SAMPLES.resolve()


# D. Invalid override produces a clear failure (never falls back)
def test_invalid_samples_override_fails_without_fallback(tmp_path, monkeypatch):
    missing = tmp_path / "missing-samples"
    monkeypatch.setenv("OILAPP_SAMPLES", str(missing))
    with pytest.raises(ReferenceFixtureError) as exc:
        load_reference_fixtures()
    message = str(exc.value)
    assert str(missing.resolve()) in message
    assert "OILAPP_SAMPLES override" in message
    assert "does not exist" in message

    not_dir = tmp_path / "not-a-directory.pdf"
    not_dir.write_bytes(b"%PDF-1.4\n%%EOF\n")
    monkeypatch.setenv("OILAPP_SAMPLES", str(not_dir))
    with pytest.raises(ReferenceFixtureError) as exc:
        resolve_samples_dir()
    message = str(exc.value)
    assert str(not_dir.resolve()) in message
    assert "not a directory" in message

    monkeypatch.setenv("OILAPP_SAMPLES", "")
    with pytest.raises(ReferenceFixtureError) as exc:
        resolve_samples_dir()
    assert "OILAPP_SAMPLES override is empty" in str(exc.value)


# E. Missing/invalid PDF fixtures produce clear failures
def test_missing_or_invalid_pdf_fixtures_fail_clearly(tmp_path):
    empty = tmp_path / "empty-samples"
    empty.mkdir()
    with pytest.raises(ReferenceFixtureError) as exc:
        load_reference_fixtures(samples_dir=empty)
    message = str(exc.value)
    assert str(empty.resolve()) in message
    assert "No reference PDF files found" in message
    assert str(GOLDEN_DIR) in message

    malformed = tmp_path / "malformed-samples"
    malformed.mkdir()
    bad_pdf = malformed / "bad.pdf"
    bad_pdf.write_bytes(b"not a PDF")
    with pytest.raises(ReferenceFixtureError) as exc:
        load_reference_fixtures(samples_dir=malformed)
    message = str(exc.value)
    assert str(bad_pdf.resolve()) in message
    assert "not a PDF" in message

    wrong = tmp_path / "wrong-samples"
    wrong.mkdir()
    wrong_pdf = wrong / "fake.pdf"
    wrong_pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")
    with pytest.raises(ReferenceFixtureError) as exc:
        load_reference_fixtures(samples_dir=wrong)
    message = str(exc.value)
    assert "does not match golden source_sha256" in message
    assert str(wrong_pdf.resolve()) in message

    empty_pdf_dir = tmp_path / "empty-pdf-samples"
    empty_pdf_dir.mkdir()
    empty_pdf = empty_pdf_dir / "empty.pdf"
    empty_pdf.write_bytes(b"")
    with pytest.raises(ReferenceFixtureError) as exc:
        load_reference_fixtures(samples_dir=empty_pdf_dir)
    assert "Reference PDF is empty" in str(exc.value)
    assert str(empty_pdf.resolve()) in str(exc.value)


# F. Missing/malformed golden results produce clear failures
def test_missing_or_malformed_golden_results_fail_clearly(tmp_path):
    missing = tmp_path / "missing-goldens"
    with pytest.raises(ReferenceFixtureError) as exc:
        load_goldens(missing)
    message = str(exc.value)
    assert str(missing.resolve()) in message
    assert "Golden results directory does not exist" in message

    empty = tmp_path / "empty-goldens"
    empty.mkdir()
    with pytest.raises(ReferenceFixtureError) as exc:
        load_goldens(empty)
    message = str(exc.value)
    assert str(empty.resolve()) in message
    assert "No golden JSON files found" in message

    malformed = tmp_path / "malformed-goldens"
    malformed.mkdir()
    bad_json = malformed / "65040189.json"
    bad_json.write_text("{broken json", encoding="utf-8")
    with pytest.raises(ReferenceFixtureError) as exc:
        load_goldens(malformed)
    message = str(exc.value)
    assert str(bad_json.resolve()) in message
    assert "Invalid golden JSON" in message


# G. Missing/invalid tracker fixture produces clear failures
def test_missing_or_invalid_tracker_fixture_fails_clearly(tmp_path):
    missing = tmp_path / "missing-tracker.xlsx"
    with pytest.raises(ReferenceFixtureError) as exc:
        require_tracker_fixture(missing)
    message = str(exc.value)
    assert str(missing.resolve()) in message
    assert "Reference tracker fixture does not exist" in message
    assert str(TRACKER_FIXTURE) in message

    empty = tmp_path / "empty-tracker.xlsx"
    empty.write_bytes(b"")
    with pytest.raises(ReferenceFixtureError) as exc:
        require_tracker_fixture(empty)
    assert "Reference tracker fixture is empty" in str(exc.value)

    invalid = tmp_path / "invalid-tracker.xlsx"
    invalid.write_bytes(b"not an xlsx file")
    with pytest.raises(ReferenceFixtureError) as exc:
        require_tracker_fixture(invalid)
    message = str(exc.value)
    assert str(invalid.resolve()) in message
    assert "not a valid .xlsx workbook" in message


# H. Unexpected or duplicate case IDs cannot silently bypass verification
def test_duplicate_golden_ids_are_rejected(tmp_path):
    goldens = tmp_path / "duplicate-goldens"
    goldens.mkdir()
    source = sorted(GOLDEN_DIR.glob("*.json"))[0]
    (goldens / source.name).write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    (goldens / "duplicate.json").write_text(source.read_text(encoding="utf-8"), encoding="utf-8")

    with pytest.raises(ReferenceFixtureError) as exc:
        load_goldens(goldens)
    message = str(exc.value)
    assert "Duplicate golden lab_id" in message
    assert "duplicate.json" in message


def test_duplicate_parsed_case_ids_are_rejected(tmp_path):
    first = tmp_path / "first.pdf"
    second = tmp_path / "second.pdf"
    for pdf in (first, second):
        pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")

    def fake_parse(_pdf):
        return ([{"lab_id": "65040189"}], {"65040189": []})

    with pytest.raises(ReferenceFixtureError) as exc:
        collect_case_results([first, second], parse_fn=fake_parse)
    message = str(exc.value)
    assert "Duplicate case ID '65040189'" in message
    assert str(first.resolve()) in message
    assert str(second.resolve()) in message


def test_unexpected_or_missing_case_ids_are_rejected():
    with pytest.raises(ReferenceFixtureError) as exc:
        check_case_sets(
            ["65040189", "99999999"],
            ["65040189", "65040190"],
        )
    message = str(exc.value)
    assert "Missing parsed cases" in message
    assert "65040190" in message
    assert "Unexpected parsed cases" in message
    assert "99999999" in message


def test_no_parsed_cases_is_rejected(tmp_path):
    pdf = tmp_path / "empty-output.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")
    with pytest.raises(ReferenceFixtureError) as exc:
        collect_case_results([pdf], parse_fn=lambda _pdf: ([], {}))
    message = str(exc.value)
    assert "Parser produced no cases" in message
    assert str(pdf.resolve()) in message


# I. Both original reference regressions run without external configuration
def test_both_reference_regression_tests_execute_without_override(monkeypatch):
    monkeypatch.delenv("OILAPP_SAMPLES", raising=False)
    from test_goldens import test_parser_output_matches_goldens
    from test_parser_against_tracker import (
        test_parser_matches_tracker_except_known_divergences,
    )

    test_parser_output_matches_goldens()
    test_parser_matches_tracker_except_known_divergences()
