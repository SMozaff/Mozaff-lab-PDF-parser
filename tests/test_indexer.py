from oilapp.indexer import append_index_rows, HEADERS


def test_creates_file_with_headers(tmp_path):
    path = tmp_path / "Index.xlsx"
    append_index_rows(path, [{"Lab ID": "123", "Status": "Pending"}])
    from openpyxl import load_workbook
    ws = load_workbook(path).active
    assert [c.value for c in ws[1]] == HEADERS
    assert ws.cell(2, HEADERS.index("Lab ID") + 1).value == "123"


def test_append_never_disturbs_existing_rows(tmp_path):
    path = tmp_path / "Index.xlsx"
    append_index_rows(path, [{"Lab ID": "111"}])
    append_index_rows(path, [{"Lab ID": "222"}])
    from openpyxl import load_workbook
    ws = load_workbook(path).active
    col = HEADERS.index("Lab ID") + 1
    assert ws.max_row == 3  # header + 2 data rows
    assert ws.cell(2, col).value == "111"
    assert ws.cell(3, col).value == "222"


def test_missing_key_written_blank_not_guessed(tmp_path):
    path = tmp_path / "Index.xlsx"
    append_index_rows(path, [{"Lab ID": "123"}])  # no Status given
    from openpyxl import load_workbook
    ws = load_workbook(path).active
    col = HEADERS.index("Status") + 1
    assert ws.cell(2, col).value in (None, "")
