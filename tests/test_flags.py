from oilapp.asset import resolve_asset
from oilapp import flags as F


def test_hours_monotonic_reference_case_flags():
    # 65040200: 21350, 21128, 1499, 20880 -> violation
    assert F.check_hours_monotonic(["21350", "21128", "1499", "20880"]) == ["HOURS_NOT_MONOTONIC"]


def test_hours_monotonic_clean_sequence_passes():
    assert F.check_hours_monotonic(["25455", "24965", "24470", "24030"]) == []


def test_date_order_synthetic():
    # Synthetic: sampled after received raises; sampled before received does not.
    # NOTE: 65040201 column 2 (sampled 1405/06/29, received 1405/06/31) does NOT raise DATE_ORDER.
    assert F.check_date_order("1405/08/29", "1405/06/31", None) == ["DATE_ORDER"]
    assert F.check_date_order("1405/06/29", "1405/06/31", None) == []


def test_date_invalid_month_17():
    # 65040202 tracker value 1405/17/13 must parse as invalid
    assert F.check_date_invalid("1405/17/13") == ["DATE_INVALID"]
    assert F.check_date_invalid("1405/07/13") == []
    assert F.check_date_invalid("/ /") == []


def test_top_block_vs_table():
    assert F.check_top_block_vs_table("25455", "25455", None, None) == []
    assert F.check_top_block_vs_table("25455", "24455", None, None) == ["TOP_BLOCK_VS_TABLE_MISMATCH"]


def test_status_letters_current_sample_65040193():
    # letters N C N, Device Status Normal -> worst letter C disagrees (informational)
    assert F.check_status_letters("Normal", ["N", "C", "N"]) == ["STATUS_LETTER_DISAGREES"]
    assert F.check_status_letters("Normal", ["N", "N", "N"]) == []


def test_required_rows_missing():
    assert F.check_required_rows(["Iron"], ["Iron", "Zinc"]) == ["MISSING_REQUIRED_ROW"]
    assert F.check_required_rows(["Iron", "Zinc"], ["Iron", "Zinc"]) == []


def test_site_unknown_and_value_flags():
    assert F.check_site(None) == ["SITE_UNKNOWN"]
    assert F.check_value("12.5", True) == []
    assert F.check_value("abc", True) == ["NON_NUMERIC_VALUE"]
    assert F.check_value("%0.1<<", False) == []


# Asset unit tests locked by the agreed reading (see manifest derived_fields.asset_resolution)

def test_asset_two_candidates_neither_model_matches_is_ambiguous():
    # Unit 2, site has '850-2' and '2-850'; PDF model 999 and Code model 777 match neither.
    code, flag = resolve_asset("2", ["999", "777"], ["850-2", "2-850"])
    assert code is None and flag == "ASSET_AMBIGUOUS"


def test_asset_unit_filter_empty_is_unmatched():
    code, flag = resolve_asset("3", ["850"], ["850-2", "2-850"])
    assert code is None and flag == "ASSET_UNMATCHED"


def test_asset_model_resolves_unique_candidate():
    code, flag = resolve_asset("2", ["850"], ["850-2", "2-850"])
    # both candidates contain 850 as the non-unit token -> still two; no unique match
    assert flag == "ASSET_AMBIGUOUS"
    code, flag = resolve_asset("2", ["1250"], ["1250-2", "850-2"])
    assert code == "1250-2" and flag is None


def test_blank_placeholder_with_spaces_is_not_invalid():
    assert F.check_date_invalid("    /  /  ") == []


def test_limit_text_and_negative_are_not_text_results():
    assert F.check_value("Negative", numeric=False) == []
    assert F.check_value("%0.1<<", numeric=False) == []
    assert F.check_value("some words", numeric=False) == ["TEXT_RESULT"]


def test_duplicate_lab_id_in_batch_fires_when_already_seen():
    assert F.check_duplicate_lab_id_in_batch("65040189", {"65040189", "65040190"}) == ["DUPLICATE_LAB_ID_IN_BATCH"]


def test_duplicate_lab_id_in_batch_silent_when_new():
    assert F.check_duplicate_lab_id_in_batch("65040189", {"65040190"}) == []


def test_measurement_contradiction_fires_on_differing_nonblank_values():
    assert F.check_measurement_contradiction("250", "300") == ["MEASUREMENT_CONTRADICTION"]


def test_measurement_contradiction_silent_on_matching_values_numeric_tolerant():
    assert F.check_measurement_contradiction(250, "250") == []
    assert F.check_measurement_contradiction("250.0", "250") == []


def test_measurement_contradiction_silent_when_existing_cell_blank():
    # Blank existing cell is a fill, never a contradiction (tracker.py's job).
    assert F.check_measurement_contradiction("", "300") == []
    assert F.check_measurement_contradiction(None, "300") == []


def test_measurement_contradiction_string_fallback():
    assert F.check_measurement_contradiction("Negative", "Negative") == []
    assert F.check_measurement_contradiction("Negative", "Positive") == ["MEASUREMENT_CONTRADICTION"]
