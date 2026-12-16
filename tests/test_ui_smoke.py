"""Smoke tests: page preview renders, and the Review tab fills from real archived PDFs.

The Qt test runs offscreen and is skipped when PySide6 is not installed.
"""
import os
import shutil
from pathlib import Path

import pytest

from oilapp.organizer import organize
from oilapp.review import render_page

PDF_A = Path(__file__).resolve().parent.parent / "examples" / "d19-6504_261107_202710.pdf"


def _organized_root(tmp_path):
    root = tmp_path / "OilApp"
    (root / "Inbox").mkdir(parents=True)
    shutil.copy(PDF_A, root / "Inbox" / "a.pdf")
    organize(root)
    return root


def test_render_page_returns_png(tmp_path):
    root = _organized_root(tmp_path)
    png = render_page(root, "Archive/1405-08/OA-000001.pdf", 1)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


def test_review_tab_fills_from_archived_pdfs(tmp_path):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QLineEdit

    from oilapp.ui.main_window import ReviewTab

    app = QApplication.instance() or QApplication([])
    root = _organized_root(tmp_path)
    root_edit = QLineEdit(str(root))
    tab = ReviewTab(root_edit)
    tab.build()
    assert tab.table.rowCount() == len(tab.items) > 0
    assert tab.table.rowCount() == len(tab._row_items)
    assert app is not None
