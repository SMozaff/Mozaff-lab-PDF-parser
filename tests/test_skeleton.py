from oilapp.config import load_manifest
from oilapp.flags import FLAGS, check_flag_names_match_manifest


def test_manifest_loads_and_is_v1_2():
    assert load_manifest()["manifest"]["version"] == "1.2"


def test_flag_list_has_22_unique_names():
    assert len(FLAGS) == 22
    assert check_flag_names_match_manifest()


def test_tracker_backup_copies_file(tmp_path):
    from oilapp.tracker import backup
    src = tmp_path / "t.xlsx"
    src.write_bytes(b"x")
    dest = backup(src, tmp_path / "Backups")
    assert dest.read_bytes() == b"x"
