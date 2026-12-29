"""Device information in the output tracker (user decision 2026-12-26)."""
from oilapp.mapping import sample_records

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


def test_every_sample_is_filed_under_the_full_pdf_code():
    assert [r["Asset code"] for r in sample_records(CASE, serial="S", archive_path="a")] == [
        "SHAHDAB-11-1250-ENG"] * 2
