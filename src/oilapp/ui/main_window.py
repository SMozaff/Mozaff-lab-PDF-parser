"""PySide6 window: Organize tab (Stage 1) and Review tab (Stage 2).

All logic is in oilapp.organizer and oilapp.review; this file only wires widgets
to them. Root folder = the OilApp folder (Inbox/, Archive/, Index.xlsx, config/,
Backups/, Logs/ beside the executable, blueprint Sec. 4).

UX decision (2026-12-18, user-requested): the tabs are a guided, numbered
pipeline -- each step says in plain words what it does and what to do next,
so a first-time user does not need the blueprint doc open beside the app.
This is UI-only. It does not change what gets produced: the tracker's sheet
names, table names, and the 44-column "Oil samples" layout stay exactly as
hardcoded in mapping.py/tracker.py; nothing here lets the user adjust that
structure. The tracker FILE PATH is the one thing users complained about
re-picking every run -- it is now remembered via Memory.tracker_path after
the first "Change tracker..." pick (one tracker per installation), not
re-asked on every Build.
"""
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QMainWindow, QPushButton, QScrollArea, QSplitter,
    QTableWidget, QTableWidgetItem, QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from oilapp.organizer import organize
from oilapp.review import Memory, build_items, extract, merge_items, render_page

COLUMNS = ["Use", "Lab ID", "Type", "In tracker", "Flags", "Asset suggestion", "Overrides"]

# manifest top_block.fields -- the only case keys apply_overrides (and so
# "Edit field...") is allowed to touch; matches resolve_asset_code's own
# reading of these same keys (code, device_model) and blueprint Sec. 8's
# top-block column mapping.
EDITABLE_FIELDS = [
    "code", "customer_name", "device_name", "device_producer", "device_model",
    "device_hours", "sample_port", "job_project", "oil_name", "oil_producer",
    "oil_type", "oil_hours", "oil_capacity", "oil_add",
]


def _app_root() -> Path:
    # Frozen (PyInstaller) builds keep config/Inbox/... beside the executable.
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path.cwd()


def _step_label(number: str, title: str, body: str) -> QLabel:
    """A numbered step header + one-paragraph explanation, used at the top of
    every tab so the pipeline reads as a guided walkthrough rather than a
    bare row of buttons."""
    lbl = QLabel(f"<b>Step {number}: {title}</b><br>{body}")
    lbl.setWordWrap(True)
    lbl.setTextFormat(Qt.RichText)
    return lbl


class OrganizeTab(QWidget):
    def __init__(self, root_edit: QLineEdit):
        super().__init__()
        self.root_edit = root_edit
        self.log = QTextEdit(readOnly=True)
        run = QPushButton("1. Organize Inbox")
        run.clicked.connect(self.run_organize)
        lay = QVBoxLayout(self)
        lay.addWidget(_step_label(
            "1", "Organize",
            "Put the PDF files (single files or a whole batch) into the "
            "<b>Inbox</b> folder beside this app, then click the button "
            "below. Each file is checked, given a serial number, and moved "
            "into <b>Archive</b>. A file already seen before (same content) "
            "is skipped as a duplicate. Nothing in the tracker is touched "
            "yet \u2014 this step only sorts files. When this is done, open "
            "the <b>Review</b> tab."))
        lay.addWidget(run)
        lay.addWidget(QLabel("What happened:"))
        lay.addWidget(self.log)

    def run_organize(self):
        root = Path(self.root_edit.text())
        try:
            results = organize(root)
        except Exception as exc:  # noqa: BLE001 - shown to user, never swallowed
            self.log.append(f"STOPPED: {exc}")
            return
        if not results:
            self.log.append("Inbox is empty. Put PDF files in the Inbox folder, then click Organize Inbox again.")
        for r in results:
            extra = f" {r.serial} -> {r.archive_path}" if r.serial else ""
            flags = f" flags: {', '.join(r.flags)}" if r.flags else ""
            self.log.append(f"[{r.action}] {r.name}: {r.detail}{extra}{flags}")


class ReviewTab(QWidget):
    def __init__(self, root_edit: QLineEdit):
        super().__init__()
        self.root_edit = root_edit
        self.items = []
        self.cases = []
        self.memory = None

        # Tracker path: one per installation (user decision, 2026-12-18).
        # Remembered in Memory after the first pick; never re-asked on a
        # normal Build. "Change tracker..." exists only to fix a wrong path.
        self.tracker_edit = QLineEdit()
        self.tracker_edit.setReadOnly(True)
        self.tracker_edit.setPlaceholderText("No tracker file set yet \u2014 click \u201cSet tracker file...\u201d")
        self.tracker_btn = QPushButton("Set tracker file...")
        self.tracker_btn.clicked.connect(self.pick_tracker)

        build = QPushButton("2. Build review")
        build.clicked.connect(self.build)

        self.filter = QComboBox()
        self.filter.addItems(["All flags", "Only flagged", "History only", "Not in tracker"])
        self.filter.currentIndexChanged.connect(self.refresh_table)
        select_all = QPushButton("Select all shown")
        select_all.clicked.connect(lambda: self.set_all_shown(True))
        select_none = QPushButton("Select none")
        select_none.clicked.connect(lambda: self.set_all_shown(False))
        asset_btn = QPushButton("Save asset choice...")
        asset_btn.clicked.connect(self.save_asset_choice)
        edit_btn = QPushButton("Edit field...")
        edit_btn.clicked.connect(self.edit_field)
        text_btn = QPushButton("Resolve text...")
        text_btn.clicked.connect(self.resolve_text)
        merge_btn = QPushButton("4. Merge selected into tracker")
        merge_btn.clicked.connect(self.merge)

        tracker_row = QHBoxLayout()
        tracker_row.addWidget(QLabel("Tracker file:"))
        tracker_row.addWidget(self.tracker_edit)
        tracker_row.addWidget(self.tracker_btn)

        top = QHBoxLayout()
        for w in (build, self.filter, select_all, select_none, asset_btn, edit_btn, text_btn):
            top.addWidget(w)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.itemSelectionChanged.connect(self.show_preview)

        self.preview = QLabel("Select a row to preview its PDF page.")
        self.preview.setAlignment(Qt.AlignCenter)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.preview)

        split = QSplitter()
        split.addWidget(self.table)
        split.addWidget(scroll)
        split.setSizes([600, 400])

        self.result = QTextEdit(readOnly=True)
        self.result.setMaximumHeight(140)

        lay = QVBoxLayout(self)
        lay.addWidget(_step_label(
            "2-4", "Review and merge",
            "This reads every organized PDF, compares it against the "
            "tracker, and lists one row per sample. Nothing is written to "
            "the tracker until you click Merge in step 4.<br>"
            "<b>Step 2 \u2014 Build review:</b> make sure a tracker file is "
            "set (see below), then click \u201cBuild review\u201d to load the rows.<br>"
            "<b>Step 3 \u2014 Check the rows:</b> use the filter and checkboxes "
            "to pick which rows to keep. A row with a flag (e.g. an asset "
            "that couldn't be matched, or text the parser couldn't read) "
            "needs a look \u2014 select it, check its PDF preview on the "
            "right, and use \u201cSave asset choice...\u201d / \u201cEdit field...\u201d / "
            "\u201cResolve text...\u201d to fix it.<br>"
            "<b>Step 4 \u2014 Merge:</b> once the checked rows look right, click "
            "\u201cMerge selected into tracker\u201d. This only fills blank cells "
            "or adds new rows \u2014 it never overwrites a cell that already "
            "has a different value; those are reported instead, never "
            "silently changed."))
        lay.addLayout(tracker_row)
        lay.addLayout(top)
        lay.addWidget(split)
        lay.addWidget(merge_btn)
        lay.addWidget(self.result)

        self._load_remembered_tracker()

    def root(self) -> Path:
        return Path(self.root_edit.text())

    def _load_remembered_tracker(self):
        """Fills the tracker path from Memory on startup, if one was set
        before, so the user is not asked to browse for it every session."""
        mem = Memory(self.root())
        path = mem.tracker_path()
        if path:
            self.tracker_edit.setText(str(path))

    def pick_tracker(self):
        path, _ = QFileDialog.getOpenFileName(self, "Tracker file (.xlsx)", "", "Excel (*.xlsx)")
        if path:
            self.tracker_edit.setText(path)
            Memory(self.root()).set_tracker_path(path)
            self.result.append(f"Tracker file set and remembered: {path}")

    def build(self):
        root = self.root()
        if not self.tracker_edit.text():
            self.result.append("Set the tracker file first (\u201cSet tracker file...\u201d above).")
            return
        tracker = Path(self.tracker_edit.text())
        try:
            self.cases = extract(root, tracker_path=tracker)
            self.memory = Memory(root)
            self.items = build_items(self.cases, tracker_path=tracker, memory=self.memory)
        except Exception as exc:  # noqa: BLE001
            self.result.append(f"STOPPED: {exc}\n{traceback.format_exc(limit=2)}")
            return
        self.result.append(f"Built review: {len(self.items)} sample rows from {len(self.cases)} cases.")
        self.refresh_table()

    def _shown(self):
        mode = self.filter.currentText()
        for it in self.items:
            if mode == "Only flagged" and not it.flags:
                continue
            if mode == "History only" and not it.is_history:
                continue
            if mode == "Not in tracker" and it.already_in_tracker:
                continue
            yield it

    def refresh_table(self):
        shown = list(self._shown())
        self._row_items = shown  # set before rows change: selection signals read it
        self.table.setRowCount(len(shown))
        for r, it in enumerate(shown):
            use = QTableWidgetItem()
            use.setFlags(use.flags() | Qt.ItemIsUserCheckable)
            use.setCheckState(Qt.Checked if it.selected else Qt.Unchecked)
            self.table.setItem(r, 0, use)
            kind = "history" if it.is_history else "current"
            overrides_text = ", ".join(f"{k}={v}" for k, v in it.overrides.items())
            cells = [it.lab_id, kind, "yes" if it.already_in_tracker else "no",
                     ", ".join(it.flags), it.asset_suggestion, overrides_text]
            for c, text in enumerate(cells, start=1):
                self.table.setItem(r, c, QTableWidgetItem(str(text)))
        self.table.resizeColumnsToContents()

    def set_all_shown(self, value: bool):
        for it in getattr(self, "_row_items", []):
            it.selected = value
        self.refresh_table()

    def _sync_checks(self):
        for r, it in enumerate(getattr(self, "_row_items", [])):
            it.selected = self.table.item(r, 0).checkState() == Qt.Checked

    def show_preview(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        it = self._row_items[rows[0].row()]
        try:
            png = render_page(self.root(), it.archive_path, it.page)
        except Exception as exc:  # noqa: BLE001
            self.preview.setText(f"Preview failed: {exc}")
            return
        pix = QPixmap()
        pix.loadFromData(png, "PNG")
        self.preview.setPixmap(pix)

    def save_asset_choice(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows or self.memory is None:
            self.result.append("Build the review and select a row first.")
            return
        it = self._row_items[rows[0].row()]
        if not it.site or not it.code:
            self.result.append("Selected row has no site or Code text; asset memory not saved.")
            return
        asset, ok = QInputDialog.getText(self, "Asset code", f"Asset code for {it.code}:")
        if ok and asset.strip():
            self.memory.set_asset(it.site, it.code, asset.strip())
            self.result.append(f"Saved asset memory: {it.site} / {it.code} -> {asset.strip()}")
            self.refresh_table()

    def edit_field(self):
        """Reviewer correction to one top-block field of the selected row's
        case (blueprint Sec. 6/11: a reviewer edit, applied only to this case
        via apply_overrides -- never written anywhere until Merge runs)."""
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            self.result.append("Select a row first.")
            return
        it = self._row_items[rows[0].row()]
        case = self.cases[it.case_index]
        field, ok = QInputDialog.getItem(
            self, "Edit field", "Field to correct:", EDITABLE_FIELDS, 0, False)
        if not ok:
            return
        current = str(it.overrides.get(field, case.get(field) or ""))
        value, ok = QInputDialog.getText(self, "Edit field", f"{field}:", text=current)
        if ok:
            it.overrides[field] = value
            self.result.append(f"{it.lab_id}: override {field} = {value!r} (applies on Merge)")
            self.refresh_table()

    def resolve_text(self):
        """A reviewer correction for a row flagged UNMAPPED_GLYPH (Sec. 9).

        This types the corrected value into this case's override for a
        chosen field (same mechanism as Edit field), so it IS applied to
        this merge. It deliberately does NOT write to text memory: the raw
        glyph-sequence key Sec. 9 asks memory to be keyed on is not
        available from the parsed case (see review.Memory's module
        docstring) -- saving under any other key could wrongly merge
        distinct unknown glyphs, so future occurrences are not auto-
        resolved by this action."""
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            self.result.append("Select a row first.")
            return
        it = self._row_items[rows[0].row()]
        if not it.needs_text:
            self.result.append(f"{it.lab_id} has no UNMAPPED_GLYPH flag.")
            return
        case = self.cases[it.case_index]
        field, ok = QInputDialog.getItem(
            self, "Resolve text", "Field the unmapped text is in:", EDITABLE_FIELDS, 0, False)
        if not ok:
            return
        current = str(it.overrides.get(field, case.get(field) or ""))
        value, ok = QInputDialog.getText(self, "Resolve text", f"Correct text for {field}:", text=current)
        if ok:
            it.overrides[field] = value
            self.result.append(
                f"{it.lab_id}: typed correction for {field} (this case only -- "
                "not saved to memory; see Resolve text's tooltip)")
            self.refresh_table()

    def merge(self):
        self._sync_checks()
        tracker = Path(self.tracker_edit.text()) if self.tracker_edit.text() else None
        if tracker is None or not tracker.exists():
            self.result.append("Choose a tracker copy first.")
            return
        try:
            reports = merge_items(self.items, self.cases, tracker, self.root() / "Backups", memory=self.memory)
        except Exception as exc:  # noqa: BLE001
            self.result.append(f"MERGE STOPPED: {exc}")
            return
        for serial, archive_path, rep in reports:
            self.result.append(
                f"{serial} ({archive_path}): new rows {rep.new_rows}, filled cells {rep.filled_cells}, "
                f"contradictions {len(rep.contradictions)}, history skipped {len(rep.history_skipped)}, "
                f"history new {len(rep.history_new)}")
        if not reports:
            self.result.append("Nothing selected to merge.")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Oil Analysis Importer")
        self.root_edit = QLineEdit(str(_app_root()))
        self.root_edit.setReadOnly(True)
        pick = QPushButton("Change folder...")
        pick.clicked.connect(self.pick_root)
        head = QHBoxLayout()
        head.addWidget(QLabel("Working folder:"))
        head.addWidget(self.root_edit)
        head.addWidget(pick)
        intro = QLabel(
            "Two steps, in order: <b>1. Organize</b> sorts PDFs into the "
            "Archive, then <b>2-4. Review</b> checks and merges them into "
            "the tracker. The working folder is where Inbox/Archive/config "
            "live \u2014 it defaults to the folder this app is in."
        )
        intro.setWordWrap(True)
        tabs = QTabWidget()
        self.review = ReviewTab(self.root_edit)
        tabs.addTab(OrganizeTab(self.root_edit), "1. Organize")
        tabs.addTab(self.review, "2-4. Review && Merge")
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.addWidget(intro)
        lay.addLayout(head)
        lay.addWidget(tabs)
        self.setCentralWidget(central)
        self.resize(1200, 750)

    def pick_root(self):
        path = QFileDialog.getExistingDirectory(self, "OilApp folder", self.root_edit.text())
        if path:
            self.root_edit.setText(path)


def main():
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
