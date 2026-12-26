"""Device information in the output tracker (user decision 2026-12-26)."""
from oilapp.mapping import choose_asset_code, sample_records

CASE = {
    "code": "SHAHDAB-11-1250-ENG", "device_model": "1250", "device_name": "Shovel",
    "device_producer": "Komatsu", "sample_port": "Engine", "job_project": "D19 x",
    "samples": [{"lab_id_hyphenated": "1111-1111", "unit_hours": "200"},
                {"lab_id_hyphenated": "2222-2222", "unit_hours": "100"}],
}


def test_older_samples_get_machine_details_but_keep_their_own_hours():
    current, old = sample_records(CASE, serial="S", archive_path="a")
    for key in ("Producer", "Sampling system", "Equipment description"):
        assert old[key] == current[key] != ""
    assert (current["SMR at sample (h)"], old["SMR at sample (h)"]) == ("200", "100")


def test_new_machine_gets_full_pdf_code():
    assert choose_asset_code(CASE, []) == ("SHAHDAB-11-1250-ENG", None)


def test_other_machines_full_code_is_never_borrowed():
    # Same unit number 11, different model: must not be matched.
    assert choose_asset_code(CASE, ["SHAHDAB-11-465-ENG"])[0] == "SHAHDAB-11-1250-ENG"


def test_existing_short_code_still_wins():
    assert choose_asset_code(CASE, ["11-1250"]) == ("11-1250", None)


def test_ambiguous_stays_blank_and_flagged():
    assert choose_asset_code(CASE, ["11-A", "11-B"]) == ("", "ASSET_AMBIGUOUS")
