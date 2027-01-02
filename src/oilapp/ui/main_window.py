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
structure.

Workflow decision (2026-12-19, superseding the 2026-12-18 note above):
  1. Pick source: individual PDF files, a zip of PDFs, or a folder of PDFs
     (oilapp.intake). These are copied/extracted into Inbox, then the
     existing organize() (serials, Archive, Index.xlsx, SHA-256 dedupe)
     runs completely unchanged -- intake only changes how files GET INTO
     Inbox, never what happens to them after.
  2-3. Review, same as before: build the row list, check/fix flagged rows.
  4. Pick OUTPUT: "New file" derives a blank copy of the real tracker's
     exact schema (oilapp.tracker.derive_blank_template) at a path the user
     chooses, then merges into it. "Existing file" merges into any already-
     existing output -- a prior run's file, or the real hand-maintained
     tracker -- with the same fill-empty-only/never-overwrite rule either
     way. The output path is REMEMBERED AS A DEFAULT (Memory.last_output_path)
     and offered next time, but never forced -- the user is asked New vs.
     Existing (vs. a different path) on every run, unlike the 2026-12-18
     "one tracker forever" design this replaces.
"""
import os
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, QLocale, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QMenu, QMessageBox, QMainWindow, QPushButton, QScrollArea, QSplitter,
    QTableWidget, QTableWidgetItem, QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from oilapp.flag_guide import describe, explain_file
from oilapp.i18n import LANGUAGES, language, read_settings, save_setting, set_language, display_number, tr, startup_language, explain_error
from oilapp.ui.localized import bind_dynamic, localized, retranslate_tree
from oilapp.ui.widgets import FlagGuideDialog, Foldable, PlainLog, ScaledImage, WrappingLayout
from oilapp.config import APP_NAME, DEFAULT_SCHEMA_SOURCE
from oilapp.intake import intake_sources
from oilapp.ui import icons, theme
from oilapp.ui.review_layout import (
    LayoutValidationError,
    PdfWindow,
    SampleInspection,
    SectionArea,
    decode,
    decode_geometry,
    encode,
    restore_widget_geometry,
)
from oilapp.organizer import organize, start_over
from oilapp.review import Memory, build_items, case_overrides, extract, merge_items, merge_owners, render_page
from oilapp.tracker import derive_blank_template, read_rows, _lab_id_key
from oilapp.mapping import sample_records
from oilapp.review import apply_overrides
from oilapp.fa import FA

COLUMNS = ["Use", "Lab ID", "Type", "In tracker", "Flags", "Overrides", "Site", "Asset code", "Sample date (Jalali)", "Source PDF"]
FILTER_LABELS = ["All flags", "Only flagged", "History only", "Not in tracker"]
TAB_LABELS = ["1. Organize", "2-4. Review && Merge"]
DEFAULT_WINDOW_SIZE = (1200, 750)

# manifest top_block.fields -- the only case keys apply_overrides (and so
# "Edit field...") is allowed to touch; matches resolve_asset_code's own
# reading of these same keys (code, device_model) and blueprint Sec. 8's
# top-block column mapping.
EDITABLE_FIELDS = [
    "code", "customer_name", "device_name", "device_producer", "device_model",
    "device_hours", "sample_port", "job_project", "oil_name", "oil_producer",
    "oil_type", "oil_hours", "oil_capacity", "oil_add",
]


def _choose_editable_field(parent, title, prompt):
    # Display translated labels while keeping the parser keys for corrections.
    fields = {tr(key): key for key in EDITABLE_FIELDS}
    label, accepted = QInputDialog.getItem(parent, title, prompt, list(fields), 0, False)
    return fields[label] if accepted else None


def _app_root() -> Path:
    # Frozen (PyInstaller) builds keep config/Inbox/... beside the executable.
    # AppImage: the binary runs from a read-only mount, so use the folder
    # holding the .AppImage file itself, which the AppImage runtime exposes
    # as $APPIMAGE.
    appimage = os.environ.get("APPIMAGE")
    if appimage:
        return Path(appimage).resolve().parent
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path.cwd()


def _step_label(number: str, title: str, body: str, *, expanded=True) -> Foldable:
    """A foldable step explanation shown at the top of a tab."""
    fold = Foldable("", "", expanded=expanded)
    bind_dynamic(fold.button, "setText", lambda: tr("Step {number}: {title}").format(
        number=display_number(number), title=tr(title)))
    localized(fold.body, body)
    return fold


def merge_summary(reports, items, exclude_duplicates) -> list:
    """Plain-language account of what was not written, and why."""
    lines = []
    for serial, _, rep in reports:
        for lab_id, column, existing, parsed in rep.contradictions:
            lines.append(tr("* {serial} Lab ID {lab_id}, {column}: kept the file's {existing}; PDF says {parsed}.").format(
                serial=serial, lab_id=lab_id, column=column, existing=repr(existing), parsed=repr(parsed)))
        for lab_id, flags in rep.flags.items():
            for flag in sorted(set(flags)):
                if flag.startswith("ASSET_"):
                    lines.append(tr("* {serial} Lab ID {lab_id}: {detail}").format(
                        serial=serial, lab_id=lab_id, detail=describe(flag).splitlines()[0]))
    duplicates = sum(1 for it in items if it.is_duplicate and (exclude_duplicates or not it.selected))
    unticked = sum(1 for it in items if not it.is_duplicate and not it.selected and not it.is_history)
    if duplicates:
        lines.append(tr("* {n} duplicate row(s) not used.").format(n=display_number(duplicates)))
    if unticked:
        lines.append(tr("* {n} current sample(s) not ticked.").format(n=display_number(unticked)))
    return [tr("--- Notes on this merge ---")] + lines if lines else []


class OrganizeTab(QWidget):
    started_over = Signal()
    archive_changing = Signal()

    def __init__(self, root_edit: QLineEdit):
        super().__init__()
        self.root_edit = root_edit
        self.log = PlainLog(readOnly=True)
        self.root_edit.textChanged.connect(self.log.clear)

        pick_files = localized(QPushButton(), "Add PDF files...")
        pick_files.setProperty("secondary", True)
        pick_files.setIcon(icons.import_pdf())
        pick_files.clicked.connect(self.pick_files)
        pick_zip = localized(QPushButton(), "Add a zip of PDFs...")
        pick_zip.setProperty("secondary", True)
        pick_zip.clicked.connect(self.pick_zip)
        pick_folder = localized(QPushButton(), "Add a folder of PDFs...")
        pick_folder.setProperty("secondary", True)
        pick_folder.clicked.connect(self.pick_folder)

        run = localized(QPushButton(), "1. Organize Inbox")
        run.setIcon(icons.extract_data(on_primary=True))
        run.clicked.connect(self.run_organize)

        pick_row = QHBoxLayout()
        for w in (pick_files, pick_zip, pick_folder):
            pick_row.addWidget(w)

        lay = QVBoxLayout(self)
        lay.addWidget(_step_label(
            "1", "Pick your source PDFs, then Organize",
            "Choose the PDF files you want to import: individual files, a "
            "zip containing a batch of them, or a whole folder. They are "
            "copied into this app's <b>Inbox</b> and, once you click "
            "\u201cOrganize Inbox\u201d, each one is checked, given a serial "
            "number, and moved into <b>Archive</b>. A file already seen "
            "before (same content) is skipped as a duplicate. Nothing is "
            "written to any Excel output yet \u2014 this step only sorts "
            "files. When this is done, open the <b>Review</b> tab."))
        lay.addLayout(pick_row)
        lay.addWidget(run)
        again = localized(QPushButton(), "Start over...")
        again.setProperty("secondary", True)
        localized(again, "Move all archived PDFs back to Inbox so they can be organized again.", setter="setToolTip")
        again.clicked.connect(self.start_over)
        lay.addWidget(again)
        lay.addWidget(localized(QLabel(), "What happened:"))
        lay.addWidget(self.log)

    def root(self) -> Path:
        return Path(self.root_edit.text())

    def _intake(self, sources):
        from oilapp.ui.progress_dialog import ProgressDialog

        root = self.root()
        ProgressDialog(tr("Add PDF files"), self, getattr(self.window(), "matrix_state", None)).run(
            lambda emit: intake_sources(root, sources, progress=emit),
            self._report_intake,
            lambda msg: self.log.append(tr("STOPPED: {msg}").format(msg=msg)),
        )

    def _report_intake(self, result):
        for p in result.placed:
            self.log.append(tr("[added] {name}").format(name=p.name))
        for name, reason in result.skipped:
            self.log.append(tr("[skipped] {name}: {reason}").format(name=name, reason=reason))

    def pick_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr("Pick PDF files"), "", tr("PDF files (*.pdf)"))
        if paths:
            self._intake(paths)

    def pick_zip(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Pick a zip of PDFs"), "", tr("Zip files (*.zip)"))
        if path:
            self._intake([path])

    def pick_folder(self):
        path = QFileDialog.getExistingDirectory(self, tr("Pick a folder of PDFs"))
        if path:
            self._intake([path])

    def run_organize(self):
        from oilapp.ui.progress_dialog import ProgressDialog

        root = self.root()
        self.archive_changing.emit()
        ProgressDialog(tr("Organize Inbox"), self, getattr(self.window(), "matrix_state", None)).run(
            lambda emit: organize(root, progress=emit),
            self._organize_done,
            lambda msg: self.log.append(tr("STOPPED: {msg}").format(msg=msg)),
        )

    def start_over(self):
        answer = QMessageBox.question(
            self, tr("Start over"),
            tr("Move every archived PDF back to Inbox and reset the file index?\n\n"
               "The old index is kept under a new name. Excel output files are not changed."),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        self.archive_changing.emit()
        try:
            names = start_over(self.root())
        except Exception as exc:  # noqa: BLE001
            self.log.append(tr("STOPPED: {msg}").format(msg=explain_error(exc)))
            return
        self.log.append(tr("Start over: {n} PDF(s) are back in Inbox. Click Organize Inbox.").format(n=display_number(len(names))))
        self.started_over.emit()

    def _log_problems(self, results):
        problems = [r for r in results if r.action != "moved"]
        if problems:
            self.log.append(tr("\n--- {n} file(s) not processed, and why ---").format(n=display_number(len(problems))))
            for r in problems:
                self.log.append(f"* {r.name} [{tr(r.action)}]: {explain_file(r.action, r.detail)}")

    def _organize_done(self, results):
        if not results:
            self.log.append(tr("Inbox is empty. Add some PDF files above, then click Organize Inbox again."))
        for r in results:
            extra = f" {r.serial} -> {r.archive_path}" if r.serial else ""
            flags = tr(" flags: {flags}").format(flags=", ".join(tr(flag) for flag in r.flags)) if r.flags else ""
            self.log.append(f"[{tr(r.action)}] {r.name}: {r.detail}{extra}{flags}")
        self._log_problems(results)


class ReviewTab(QWidget):
    def __init__(self, root_edit: QLineEdit):
        super().__init__()
        self.root_edit = root_edit
        self.items = []
        self.cases = []
        self.memory = None
        self._row_items = []
        self._generation = 0
        self._review_context = None
        self._busy = False
        self._tracker_rows = None

        # Output file: New (derive_blank_template at a path the user picks)
        # or Existing (any already-existing output, including the real
        # hand-maintained tracker). Last-used path is offered as a DEFAULT,
        # never forced (2026-12-19 decision, replacing the 2026-12-18
        # "one tracker forever" design).
        self.tracker_edit = QLineEdit()
        self.tracker_edit.setReadOnly(True)
        self.tracker_edit.setLayoutDirection(Qt.LeftToRight)
        self.tracker_edit.setAlignment(Qt.AlignLeft)
        localized(self.tracker_edit, "No output file chosen yet \u2014 use the buttons on the right", setter="setPlaceholderText")
        self.new_output_btn = localized(QPushButton(), "New file...")
        self.new_output_btn.setProperty("secondary", True)
        self.new_output_btn.clicked.connect(self.pick_new_output)
        self.existing_output_btn = localized(QPushButton(), "Existing file...")
        self.existing_output_btn.setProperty("secondary", True)
        self.existing_output_btn.clicked.connect(self.pick_existing_output)

        # Settings-level, not part of the per-run flow: which file's
        # structure "New file" copies from. Defaults to the bundled real
        # tracker; override persists via Memory.schema_source until changed
        # again (decision for the user, 2026-12-19).
        self.schema_source_btn = localized(QPushButton(), "Change schema source...")
        self.schema_source_btn.setProperty("secondary", True)
        localized(self.schema_source_btn, "Advanced: which file's sheet/table layout 'New file' copies "
            "when creating a fresh output. Defaults to the built-in tracker "
            "schema; only change this if you have a different, reshaped "
            "template to use instead.", setter="setToolTip")
        self.schema_source_btn.clicked.connect(self.pick_schema_source)

        build = localized(QPushButton(), "2. Build review")
        build.setIcon(icons.validate(on_primary=True))
        build.clicked.connect(self.build)

        self.filter = QComboBox()
        self.filter.addItems([tr(key) for key in FILTER_LABELS])
        self.filter.currentIndexChanged.connect(self.refresh_table)
        self.search = QLineEdit()
        localized(self.search, "Search samples", setter="setPlaceholderText")
        localized(self.search, "Search samples", setter="setAccessibleName")
        self.search.textChanged.connect(self.refresh_table)
        self.selection_summary = QLabel()
        self.selection_summary.setWordWrap(True)
        self.selection_summary.setObjectName("caption")
        select_all = localized(QPushButton(), "Select all shown")
        select_all.setProperty("secondary", True)
        select_all.clicked.connect(lambda: self.set_all_shown(True))
        select_none = localized(QPushButton(), "Deselect shown")
        select_none.setProperty("secondary", True)
        select_none.clicked.connect(lambda: self.set_all_shown(False))
        self.exclude_dups = localized(QCheckBox(), "Exclude all duplicates")
        self.exclude_dups.setChecked(True)
        self.exclude_dups.toggled.connect(self.toggle_duplicates)
        edit_btn = localized(QPushButton(), "Edit field...")
        edit_btn.setProperty("secondary", True)
        edit_btn.clicked.connect(self.edit_field)
        text_btn = localized(QPushButton(), "Resolve text...")
        text_btn.setProperty("secondary", True)
        text_btn.clicked.connect(self.resolve_text)
        merge_btn = localized(QPushButton(), "4. Merge selected into output")
        merge_btn.setIcon(icons.export_excel())
        merge_btn.clicked.connect(self.merge)

        tracker_row = QHBoxLayout()
        tracker_row.setContentsMargins(4, 4, 4, 4)
        tracker_row.setSpacing(6)
        tracker_row.addWidget(localized(QLabel(), "Output file:"))
        tracker_row.addWidget(self.tracker_edit)
        tracker_row.addWidget(self.new_output_btn)
        tracker_row.addWidget(self.existing_output_btn)
        tracker_row.addWidget(self.schema_source_btn)

        top = QHBoxLayout()
        for w in (self.search, self.filter, self.exclude_dups):
            top.addWidget(w)
        top.addStretch(1)
        tools = QHBoxLayout()
        for w in (select_all, select_none, edit_btn, text_btn):
            tools.addWidget(w)
        tools.addStretch(1)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setMinimumHeight(48)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setHorizontalHeaderLabels([tr(c) for c in COLUMNS])
        self._sort_column = 1
        self._sort_order = Qt.AscendingOrder
        header = self.table.horizontalHeader()
        header.setSortIndicator(self._sort_column, self._sort_order)
        header.sectionClicked.connect(self._sort_table)
        self.table.itemChanged.connect(self._on_selection_item_changed)
        self.table.cellDoubleClicked.connect(lambda _r, _c: self._inspect_pdf())

        self.result = PlainLog(readOnly=True)
        self.workflow_status = QLabel()
        self.workflow_status.setTextFormat(Qt.PlainText)
        self.workflow_status.setWordWrap(True)
        self._status_heading = ""
        self._status_detail = ""
        bind_dynamic(self.workflow_status, "setText", lambda: "\n".join(
            part for part in (tr(self._status_heading) if self._status_heading else "", self._status_detail) if part))
        self.workflow_status.hide()

        guide = _step_label(
            "2-4", "Choose output, review, and merge",
            "First choose where the results go: <b>New file</b> creates a "
            "fresh Excel file with the exact same layout as the real "
            "tracker, at a location you pick. <b>Existing file</b> lets you "
            "point at any file already in that format \u2014 a file from an "
            "earlier run, or the real hand-maintained tracker \u2014 and adds "
            "to it instead. Your last choice is shown as a starting point, "
            "but you choose again every time.<br>"
            "<b>Step 2 \u2014 Build review:</b> once an output file is chosen, "
            "click \u201cBuild review\u201d to load one row per sample.<br>"
            "<b>Step 3 \u2014 Check the rows:</b> use the filter and checkboxes "
            "to pick which rows to keep. A row with a flag (e.g. an asset "
            "that couldn't be matched, or text the parser couldn't read) "
            "needs a look \u2014 double-click it (or click \u201cReview PDF\u201d) "
            "to see its PDF page, and use \u201cEdit field...\u201d / "
            "\u201cResolve text...\u201d to fix it.<br>"
            "<b>Step 4 \u2014 Merge:</b> once the checked rows look right, click "
            "\u201cMerge selected into output\u201d. This only fills blank cells "
            "or adds new rows \u2014 it never overwrites a cell that already "
            "has a different value; those are reported instead, never "
            "silently changed.", expanded=False)

        pdf_btn = localized(QPushButton(), "Review PDF")
        pdf_btn.setProperty("secondary", True)
        pdf_btn.clicked.connect(self._inspect_pdf)
        tools.insertWidget(0, pdf_btn)
        self.pdf_window = None
        self.pdf_geometry = None
        self.inspection = SampleInspection()
        self.inspection.detached.clicked.connect(self.open_pdf)
        self.inspection.undo.clicked.connect(self._undo_case_corrections)
        self.inspection.hide()
        samples = self.samples_splitter = QSplitter()
        samples.addWidget(self.table)
        samples.addWidget(self.inspection)
        samples.setChildrenCollapsible(False)
        samples.setStretchFactor(0, 3)
        samples.setStretchFactor(1, 2)

        output = QWidget()
        output.setLayout(tracker_row)
        actions = QWidget()
        actions.setObjectName("reviewTools")
        actions_lay = QVBoxLayout(actions)
        actions_lay.setContentsMargins(4, 4, 4, 4)
        actions_lay.setSpacing(4)
        actions_lay.addLayout(top)
        actions_lay.addLayout(tools)
        actions_lay.addWidget(self.selection_summary)
        lower = QWidget()
        lower_lay = QVBoxLayout(lower)
        lower_lay.addWidget(self.result)

        self.sections = SectionArea()
        guide_dock = localized(self.sections.add_section("guide", "", guide), "Instructions", setter="setWindowTitle")
        localized(self.sections.add_section("output", "", output), "Output file", setter="setWindowTitle")
        localized(self.sections.add_section("actions", "", actions), "Tools", setter="setWindowTitle")
        samples_dock = localized(self.sections.add_section("table", "", samples, scroll=False), "Samples", setter="setWindowTitle")
        log_dock = localized(self.sections.add_section("log", "", lower), "Merge and log", setter="setWindowTitle")
        self.sections.tabifyDockWidget(samples_dock, guide_dock)
        self.sections.tabifyDockWidget(samples_dock, log_dock)
        samples_dock.raise_()
        self.sections.set_default([500, 120, 200, 500, 500])

        # hidden sections are brought back from this menu
        menu = QMenu(self)
        for dock in self.sections.docks:
            menu.addAction(dock.toggleViewAction())
        sections_btn = localized(QPushButton(), "Sections")
        sections_btn.setProperty("secondary", True)
        sections_btn.setMenu(menu)
        reset_btn = localized(QPushButton(), "Reset layout")
        reset_btn.setProperty("secondary", True)
        reset_btn.clicked.connect(self.reset_layout)
        self.reset_btn = reset_btn
        bar = WrappingLayout()
        bar.addWidget(build)
        bar.addWidget(merge_btn)
        bar.addWidget(sections_btn)
        bar.addWidget(reset_btn)

        lay = QVBoxLayout(self)
        # Use explicit compact chrome instead of stacking native platform
        # margins inside the main window and the docked review surface.
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)
        lay.addLayout(bar)
        lay.addWidget(self.workflow_status)
        lay.addWidget(self.sections, 1)

        self.build_btn, self.merge_btn = build, merge_btn
        self._row_controls = (self.search, self.filter, self.exclude_dups, select_all, select_none,
                              edit_btn, text_btn, pdf_btn, self.table)
        self._row_action_buttons = (edit_btn, pdf_btn)
        self.resolve_btn = text_btn
        self._output_controls = (self.new_output_btn, self.existing_output_btn,
                                 self.schema_source_btn)
        self.table.itemSelectionChanged.connect(self._update_actions)
        self.table.itemSelectionChanged.connect(self._refresh_inspection)
        self.root_edit.textChanged.connect(self._workspace_changed)
        self.tracker_edit.textChanged.connect(self.reset_review)
        self._load_remembered_tracker()
        self._update_actions()

    def root(self) -> Path:
        return Path(self.root_edit.text())

    def _context(self):
        return (self.root().resolve(),
                Path(self.tracker_edit.text()).resolve() if self.tracker_edit.text() else None)

    def _load_remembered_tracker(self):
        """Offer only the current workspace's remembered output."""
        try:
            path = Memory(self.root()).tracker_path()
            if path:
                self.tracker_edit.setText(str(path))
        except Exception as exc:  # a damaged memory file must not revive old state
            self.result.append(tr("STOPPED: {msg}").format(msg=explain_error(exc)))

    def _workspace_changed(self):
        self.reset_review()
        self.search.clear()
        self.tracker_edit.clear()
        self.result.clear()
        self.workflow_status.hide()
        matrix = getattr(self.window(), "matrix_state", None)
        if matrix is not None:
            matrix.reset()
        self._load_remembered_tracker()
        self._update_actions()

    def _clear_preview(self):
        self.inspection.clear()
        self.inspection.hide()
        if self.pdf_window is not None:
            self.pdf_geometry = encode(self.pdf_window.saveGeometry())
            self.pdf_window.close()
            self.pdf_window.image._source = None
            self.pdf_window.image.clear()
            self.pdf_window.deleteLater()
            self.pdf_window = None
        self._preview_lab_id = None

    def reset_review(self):
        """Invalidate the entire review, including in-flight build results."""
        self._generation += 1
        self._review_context = None
        self.items, self.cases, self.memory = [], [], None
        self._tracker_rows = None
        self._clear_preview()
        self.refresh_table()
        self._update_actions()

    def _eligible(self):
        return any(it.selected and not (self.exclude_dups.isChecked() and it.is_duplicate)
                   for it in self.items)

    def _can_merge(self):
        return (not self._busy and self._review_context is not None
                and self._review_context == self._context()
                and self._review_context[1] is not None
                and self._review_context[1].is_file()
                and self.memory is not None and self._eligible())

    def _update_actions(self):
        if not hasattr(self, "build_btn"):
            return
        output = self._context()[1]
        self.build_btn.setEnabled(not self._busy and output is not None and output.is_file())
        self.merge_btn.setEnabled(self._can_merge())
        for control in self._output_controls:
            control.setEnabled(not self._busy)
        for control in self._row_controls:
            control.setEnabled(not self._busy and bool(self.items))
        selected = self._selected_item()
        for button in self._row_action_buttons:
            button.setEnabled(not self._busy and selected is not None)
        self.resolve_btn.setEnabled(not self._busy and selected is not None and selected.needs_text)
        self.inspection.detached.setEnabled(not self._busy and selected is not None)
        self.inspection.undo.setEnabled(not self._busy and selected is not None and any(
            it.overrides for it in self.items if it.case_index == selected.case_index))
        total_selected = sum(it.selected for it in self.items)
        shown_selected = sum(it.selected for it in self._row_items)
        self.selection_summary.setText(tr(
            "Total {total} · Shown {shown} · Selected {selected} · Selected but hidden {hidden}"
        ).format(total=display_number(len(self.items)), shown=display_number(len(self._row_items)),
                 selected=display_number(total_selected), hidden=display_number(total_selected - shown_selected)))

    def _selected_item(self):
        rows = self.table.selectionModel().selectedRows() or self.table.selectionModel().selectedIndexes()
        if rows and 0 <= rows[0].row() < len(self._row_items):
            return self._row_items[rows[0].row()]
        return None

    def _set_busy(self, busy):
        self._busy = busy
        self._update_actions()

    def pick_new_output(self):
        """Create a brand-new output file with the real schema (derived from
        the bundled tracker, or the user's own schema-source override) at a
        path the user picks, then use it as the output for this session."""
        if self._busy:
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("Create new output file"), "", tr("Excel (*.xlsx)"))
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        mem = Memory(self.root())
        source = mem.schema_source() or DEFAULT_SCHEMA_SOURCE
        try:
            derive_blank_template(source, Path(path))
        except Exception as exc:  # noqa: BLE001
            # Never leave the previous file selected: a merge would go into it.
            self.tracker_edit.clear()
            self.reset_review()
            self.result.append(tr("STOPPED (new file): {msg}\nNo output file is selected now. "
                                  "Choose a different name.").format(msg=explain_error(exc)))
            return
        self.reset_review()
        self.tracker_edit.setText(path)
        mem.set_tracker_path(path)
        self.result.append(tr("New output file created: {path}").format(path=path))

    def pick_existing_output(self):
        """Point at any already-existing output file -- a prior run's file,
        or the real hand-maintained tracker -- to merge into."""
        if self._busy:
            return
        path, _ = QFileDialog.getOpenFileName(self, tr("Existing output file (.xlsx)"), "", tr("Excel (*.xlsx)"))
        if path:
            self.tracker_edit.setText(path)
            Memory(self.root()).set_tracker_path(path)
            self.reset_review()
            self.result.append(tr("Output file set: {path}").format(path=path))

    def pick_schema_source(self):
        """Settings-level: change which file's structure 'New file' copies
        from, persisted until changed again. Does not affect any output
        file already created or chosen."""
        if self._busy:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Schema source for new output files (.xlsx)"), "", tr("Excel (*.xlsx)"))
        if path:
            Memory(self.root()).set_schema_source(path)
            self.result.append(tr("Schema source for new files set to: {path}").format(path=path))

    def build(self):
        if self._busy:
            return
        # The previous result is unusable as soon as a rebuild is attempted.
        self.reset_review()
        self.workflow_status.hide()
        root, tracker = self._context()
        if tracker is None or not tracker.is_file():
            self.result.append(tr("Choose an output file first (“New file...” or “Existing file...” above)."))
            return
        from oilapp.ui.progress_dialog import ProgressDialog

        generation = self._generation
        self._set_busy(True)
        try:
            ProgressDialog(tr("Build review"), self, getattr(self.window(), "matrix_state", None)).run(
                lambda emit: extract(root, tracker_path=tracker, progress=emit),
                lambda cases: self._complete_build(cases, root, tracker, generation),
                lambda msg: self._build_failed(msg, generation),
                discard_cancelled_result=True,
            )
        finally:
            self._set_busy(False)

    def _build_failed(self, msg, generation):
        if generation == self._generation:
            self.reset_review()
            self._report_status("Review stopped. Build the review again to continue.",
                                tr("STOPPED: {msg}").format(msg=msg), status="error")

    def _report_status(self, heading, detail="", *, status="info"):
        self._status_heading, self._status_detail = heading, detail.split("\n", 1)[0]
        self.workflow_status.setText("\n".join(part for part in (tr(heading), self._status_detail) if part))
        theme.set_status(self.workflow_status, status)
        self.workflow_status.show()
        if detail:
            self.result.append(detail)

    def _complete_build(self, cases, root, tracker, generation):
        self._build_done(cases, root, tracker, generation)
        return self._review_context is not None

    def _build_done(self, cases, root, tracker, generation=None):
        context = (Path(root).resolve(), Path(tracker).resolve())
        if (generation is not None and generation != self._generation) or context != self._context():
            return
        try:
            memory = Memory(root)
            items = build_items(cases, tracker_path=tracker, memory=memory)
        except Exception as exc:  # noqa: BLE001
            self.reset_review()
            self._report_status("Review stopped. Build the review again to continue.",
                                tr("STOPPED: {msg}").format(msg=explain_error(exc)) + "\n" + traceback.format_exc(limit=2),
                                status="error")
            return
        self.cases, self.memory, self.items = cases, memory, items
        try:
            _, tracker_rows = read_rows(tracker, "Oil samples", 3)
            self._tracker_rows = {_lab_id_key(row.get("Lab ID")): row for row in tracker_rows}
        except Exception as exc:
            self._tracker_rows = None
            self.result.append(tr("Tracker comparison unavailable: {msg}").format(msg=explain_error(exc)))
        self._review_context = context
        duplicates = sum(it.is_duplicate for it in self.items)
        self._report_status("Review ready. Check the samples and confirm the output before merging." if items
                            else "No samples. Organize the Inbox and build the review again.",
                            status="success" if items else "warning")
        self.result.append(tr("Built review: {rows} sample rows from {cases} cases, {duplicates} duplicate(s) flagged.").format(
            rows=display_number(len(self.items)), cases=display_number(len(self.cases)),
            duplicates=display_number(duplicates)))
        self.refresh_table()

    def _shown(self):
        mode = self.filter.currentIndex()
        terms = self.search.text().casefold().split()
        for it in self.items:
            if mode == 1 and not it.flags:
                continue
            if mode == 2 and not it.is_history:
                continue
            if mode == 3 and it.already_in_tracker:
                continue
            if terms:
                fields = [it.lab_id, it.site, it.code, it.archive_path,
                          *it.flags, *(tr(flag) for flag in it.flags), *map(str, it.overrides.values())]
                searchable = " ".join(fields).casefold()
                if not all(term in searchable for term in terms):
                    continue
            yield it

    def _sort_table(self, column):
        if column == 0:
            return
        self._sort_order = (Qt.DescendingOrder if column == self._sort_column
                            and self._sort_order == Qt.AscendingOrder else Qt.AscendingOrder)
        self._sort_column = column
        header = self.table.horizontalHeader()
        header.setSortIndicatorShown(True)
        header.setSortIndicator(column, self._sort_order)
        self.refresh_table()

    def _display_cells(self, it):
        case = self.cases[it.case_index] if 0 <= it.case_index < len(self.cases) else {}
        samples = case.get("samples") or []
        sample = samples[it.sample_index] if 0 <= it.sample_index < len(samples) else {}
        return (it.lab_id, tr("history" if it.is_history else "current"),
                tr("yes" if it.already_in_tracker else "no"), ", ".join(tr(flag) for flag in it.flags),
                ", ".join(f"{tr(key)}={value}" for key, value in it.overrides.items()),
                str(it.site or ""), str(it.code or ""), str(sample.get("date_sampled") or ""), str(it.archive_path or ""))

    def refresh_table(self):
        """Rebuild visible rows from ReviewItem.selected (model -> view)."""
        focused = self._selected_item()
        scroll = (self.table.horizontalScrollBar().value(), self.table.verticalScrollBar().value())
        shown = [(it, self._display_cells(it)) for it in self._shown()]
        if self.table.horizontalHeader().isSortIndicatorShown():
            shown.sort(key=lambda entry: entry[1][self._sort_column - 1].casefold(),
                       reverse=self._sort_order == Qt.DescendingOrder)
        blocker = QSignalBlocker(self.table)
        try:
            self._row_items = []
            self.table.setRowCount(len(shown))
            self.table.clearSelection()
            for r, (it, cells) in enumerate(shown):
                use = QTableWidgetItem()
                use.setFlags(use.flags() | Qt.ItemIsUserCheckable)
                use.setCheckState(Qt.Checked if it.selected else Qt.Unchecked)
                if it.is_duplicate and self.exclude_dups.isChecked():
                    use.setFlags(use.flags() & ~(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled))
                use.setFlags(use.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, 0, use)
                for c, text in enumerate(cells, start=1):
                    cell = QTableWidgetItem(str(text))
                    cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                    if c == 4 and it.flags:
                        cell.setToolTip("\n\n".join(describe(f) for f in it.flags))
                    self.table.setItem(r, c, cell)
            self._row_items = [it for it, _ in shown]
            for row, it in enumerate(self._row_items):
                if it is focused:
                    self.table.setCurrentCell(row, 1, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
                    break
            self.table.resizeColumnsToContents()
            for col in range(1, len(COLUMNS)):
                self.table.setColumnWidth(col, min(260, self.table.columnWidth(col)))
            self.table.horizontalScrollBar().setValue(scroll[0])
            self.table.verticalScrollBar().setValue(scroll[1])
        except Exception:
            self._row_items = []
            self.table.setRowCount(0)
            raise
        finally:
            blocker.unblock()
        self._update_actions()
        self._refresh_inspection()

    def retranslate(self):
        # Preserve model identity, selected rows and filter index while showing
        # translated values. No review rebuild or disk read occurs.
        with QSignalBlocker(self.filter):
            for i, key in enumerate(FILTER_LABELS):
                self.filter.setItemText(i, tr(key))
        self.table.setHorizontalHeaderLabels([tr(c) for c in COLUMNS])
        self.refresh_table()
        if self.pdf_window is not None and hasattr(self, "_preview_lab_id"):
            self.pdf_window.setWindowTitle(f"{tr('Review PDF')} - {self._preview_lab_id}")

    def _on_selection_item_changed(self, item):
        """Keep ReviewItem.selected authoritative for checkbox changes only."""
        if self._busy or item is None or item.column() != 0:
            return
        row = item.row()
        if row < 0 or row >= len(self._row_items) or row >= self.table.rowCount():
            return
        if self.table.item(row, 0) is not item:
            return
        it = self._row_items[row]
        checked = item.checkState() == Qt.Checked
        if checked and it.is_duplicate and self.exclude_dups.isChecked():
            checked = False
            blocker = QSignalBlocker(self.table)
            try:
                item.setCheckState(Qt.Unchecked)
            finally:
                blocker.unblock()
        it.selected = checked
        self._update_actions()

    def toggle_duplicates(self, exclude: bool):
        if self._busy:
            return
        if exclude:
            for it in self.items:
                if it.is_duplicate:
                    it.selected = False
        self.refresh_table()

    def set_all_shown(self, value: bool):
        if self._busy:
            return
        exclude = self.exclude_dups.isChecked()
        for it in self._row_items:
            it.selected = value and not (it.is_duplicate and exclude)
        self.refresh_table()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.samples_splitter.setOrientation(Qt.Vertical if event.size().width() < 760 else Qt.Horizontal)

    def _inspect_pdf(self):
        if not self._busy and self._selected_item() is not None:
            self.inspection.show()
            self._refresh_inspection()

    def _refresh_inspection(self):
        if self.inspection.isHidden():
            return
        item = self._selected_item()
        if item is None:
            self.inspection.clear()
        else:
            self.inspection.inspect(self.root(), item)
            self._refresh_comparison(item)

    def _refresh_comparison(self, item):
        if not 0 <= item.case_index < len(self.cases):
            self.inspection.set_comparison([])
            return
        case = self.cases[item.case_index]
        try:
            kwargs = {"serial": case.get("_serial"), "archive_path": case.get("_archive_path")}
            original = sample_records(case, **kwargs)[item.sample_index]
            effective, _ = apply_overrides(case, case_overrides(self.items, item.case_index))
            corrected = sample_records(effective, **kwargs)[item.sample_index]
        except (ValueError, IndexError, KeyError):
            self.inspection.set_comparison([])
            return
        existing = (self._tracker_rows or {}).get(item.lab_id, {})
        rows = [(tr(key) if key in FA else key, original[key],
                 existing.get(key, "") if self._tracker_rows is not None else tr("Unavailable"),
                 corrected.get(key, "") if corrected.get(key) != original[key] else "")
                for key in original if not key.startswith("_")]
        self.inspection.set_comparison(rows)

    def _undo_case_corrections(self):
        item = self._selected_item()
        if self._busy or item is None:
            return
        generation = self._generation
        if QMessageBox.question(self, tr("Undo case corrections"), tr("Remove all manual corrections for this case?"),
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        if generation != self._generation:
            return
        for row in self.items:
            if row.case_index == item.case_index:
                row.overrides.clear()
        self.refresh_table()

    def open_pdf(self):
        if self._busy:
            return
        it = self._selected_item()
        if it is None:
            self.result.append(tr("Select a row first."))
            return
        try:
            png = render_page(self.root(), it.archive_path, it.page)
        except Exception as exc:  # noqa: BLE001
            self._clear_preview()
            self.result.append(tr("Preview failed: {msg}").format(msg=explain_error(exc)))
            return
        if self.pdf_window is None:
            self.pdf_window = PdfWindow(self)
            self._restore_pdf_geometry()
        pix = QPixmap()
        pix.loadFromData(png, "PNG")
        self._preview_lab_id = it.lab_id
        self.pdf_window.setWindowTitle(f"{tr('Review PDF')} - {self._preview_lab_id}")
        self.pdf_window.image.set_image(pix)
        self.pdf_window.show()
        self.pdf_window.raise_()
        self.pdf_window.activateWindow()

    def _restore_pdf_geometry(self) -> None:
        if self.pdf_window is None or self.pdf_geometry is None:
            return
        try:
            geometry = decode(self.pdf_geometry)
        except LayoutValidationError:
            geometry = None
        if geometry is None or not restore_widget_geometry(self.pdf_window, geometry):
            self.pdf_window.resize(*PdfWindow.DEFAULT_SIZE)
            self.pdf_geometry = None

    def save_layout(self) -> dict:
        if self.pdf_window is not None:
            self.pdf_geometry = encode(self.pdf_window.saveGeometry())
        return {"sections": self.sections.save(), "pdf": self.pdf_geometry}

    def restore_layout(self, data: dict):
        if not isinstance(data, dict):
            data = {}
        self.sections.restore(data.get("sections"))
        self.pdf_geometry = None
        pdf = data.get("pdf")
        if pdf is None:
            return
        try:
            geometry = decode_geometry(pdf)
        except LayoutValidationError:
            return
        if geometry is not None:
            self.pdf_geometry = pdf

    def reset_layout(self):
        self.sections.reset()
        self.pdf_geometry = None
        if self.pdf_window is not None:
            self.pdf_window.resize(*PdfWindow.DEFAULT_SIZE)

    def _set_case_correction(self, it, field, value, generation):
        if self._busy or generation != self._generation or not any(row is it for row in self.items):
            return False
        siblings = [row for row in self.items if row.case_index == it.case_index]
        existing = {row.overrides[field] for row in siblings if field in row.overrides}
        if len(existing) > 1:
            answer = QMessageBox.question(
                self, tr("Conflicting corrections"),
                tr("Replace all conflicting corrections for {field} in this case with {value}?").format(
                    field=tr(field), value=repr(value)),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes or generation != self._generation:
                return False
        for row in siblings:
            row.overrides[field] = value
        return True

    def edit_field(self):
        """Reviewer correction to one top-block field of the selected row's
        case (blueprint Sec. 6/11: a reviewer edit, applied only to this case
        via apply_overrides -- never written anywhere until Merge runs)."""
        if self._busy:
            return
        generation = self._generation
        it = self._selected_item()
        if it is None:
            self.result.append(tr("Select a row first."))
            return
        case = self.cases[it.case_index]
        field = _choose_editable_field(self, tr("Edit field"), tr("Field to correct:"))
        if field is None or generation != self._generation:
            return
        if field not in case:
            self.result.append(tr("Correction fields not present in case {case}: {fields}").format(
                case=display_number(it.case_index + 1), fields=tr(field)))
            return
        current = str(it.overrides.get(field, case.get(field) or ""))
        value, ok = QInputDialog.getText(self, tr("Edit field"), tr("{field}:").format(field=tr(field)), text=current)
        if ok and self._set_case_correction(it, field, value, generation):
            self.result.append(tr("{lab_id}: override {field} = {value} (applies on Merge)").format(lab_id=it.lab_id, field=tr(field), value=repr(value)))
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
        if self._busy:
            return
        generation = self._generation
        it = self._selected_item()
        if it is None:
            self.result.append(tr("Select a row first."))
            return
        if not it.needs_text:
            self.result.append(tr("{lab_id} has no UNMAPPED_GLYPH flag.").format(lab_id=it.lab_id))
            return
        case = self.cases[it.case_index]
        field = _choose_editable_field(self, tr("Resolve text"), tr("Field the unmapped text is in:"))
        if field is None or generation != self._generation:
            return
        if field not in case:
            self.result.append(tr("Correction fields not present in case {case}: {fields}").format(
                case=display_number(it.case_index + 1), fields=tr(field)))
            return
        current = str(it.overrides.get(field, case.get(field) or ""))
        value, ok = QInputDialog.getText(self, tr("Resolve text"), tr("Correct text for {field}:").format(field=tr(field)), text=current)
        if ok and self._set_case_correction(it, field, value, generation):
            self.result.append(
                tr("{lab_id}: typed correction for {field} (this case only, not saved to memory)").format(
                    lab_id=it.lab_id, field=tr(field)))
            self.refresh_table()

    def merge(self):
        if not self._can_merge():
            if not self._busy:
                self.result.append(tr("Build a current review and select eligible samples before merging."))
            return
        root, tracker = self._review_context
        items, cases, memory = self.items, self.cases, self.memory
        exclude = self.exclude_dups.isChecked()
        owners = merge_owners(items, exclude)
        # Refuse conflicts before starting a write; keep the review editable.
        try:
            for index in {index for index, _ in owners.values()}:
                case_overrides(items, index)
        except ValueError as exc:
            self._report_status("Resolve the conflicting corrections before merging.",
                                tr("MERGE STOPPED: {msg}").format(msg=str(exc)), status="warning")
            return
        generation = self._generation
        snapshot = [(id(it), it.selected, dict(it.overrides)) for it in items]
        if not self._confirm_merge(tracker, owners):
            return
        if (generation != self._generation or not self._can_merge()
                or exclude != self.exclude_dups.isChecked()
                or snapshot != [(id(it), it.selected, dict(it.overrides)) for it in self.items]):
            return
        from oilapp.ui.progress_dialog import ProgressDialog

        self._set_busy(True)
        try:
            ProgressDialog(tr("Parse and merge"), self, getattr(self.window(), "matrix_state", None)).run(
                lambda emit: merge_items(items, cases, tracker, root / "Backups", memory=memory, progress=emit,
                                         exclude_duplicates=exclude),
                lambda reports: self._merge_done(reports, items, exclude) if generation == self._generation else None,
                lambda msg: self._report_status(
                    "Merge stopped. Check the tracker and build a fresh review before retrying.",
                    tr("MERGE STOPPED: {msg}").format(msg=msg), status="error") if generation == self._generation else None,
            )
        finally:
            # Even a stopped write may have changed the tracker. Rebuild
            # before using its membership/duplicate information again.
            self.reset_review()
            self._set_busy(False)

    def _confirm_merge(self, tracker, owners):
        visible = {id(it) for it in self._row_items}
        selected = [it for it in self.items if it.selected]
        included = [it for it in selected if owners.get(it.lab_id) == (it.case_index, it.sample_index)]
        hidden = sum(id(it) not in visible for it in included)
        summary = tr("{total} samples will be submitted ({hidden} hidden by the current filter). "
                     "{skipped} checked samples are excluded by the duplicate rules.").format(
                         total=display_number(len(included)), hidden=display_number(hidden),
                         skipped=display_number(len(selected) - len(included)))
        dialog = QMessageBox(QMessageBox.Question, tr("Confirm tracker merge"), summary,
                             QMessageBox.Yes | QMessageBox.Cancel, self)
        dialog.setTextFormat(Qt.PlainText)
        dialog.setInformativeText(tr("Output file:") + "\n" + str(tracker))
        dialog.button(QMessageBox.Yes).setText(tr("Merge"))
        dialog.button(QMessageBox.Cancel).setText(tr("Cancel"))
        dialog.setDefaultButton(QMessageBox.Cancel)
        return dialog.exec() == QMessageBox.Yes

    def _merge_done(self, reports, items=(), exclude=True):
        for serial, archive_path, rep in reports:
            self.result.append(
                tr("{serial} ({path}): new rows {new}, filled cells {filled}, contradictions {contra}, "
                   "history skipped {skipped}, history new {history}").format(
                    serial=serial, path=archive_path, new=display_number(rep.new_rows),
                    filled=display_number(rep.filled_cells), contra=display_number(len(rep.contradictions)),
                    skipped=display_number(len(rep.history_skipped)), history=display_number(len(rep.history_new))))
        if not reports:
            self.result.append(tr("Nothing selected to merge."))
        summary = merge_summary(reports, items, exclude)
        self._report_status("Merge finished. Build a fresh review before making another merge.")
        for line in summary:
            self.result.append(line)
        return summary  # also shown at the end of the progress window


def _scrollable(page: QWidget) -> QScrollArea:
    """Lets a tab scroll instead of squashing its contents on a small window."""
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(page)
    return area


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        from oilapp.ui.progress_matrix import MatrixState

        # Shared across sections: the matrix shows the whole process.
        self.matrix_state = MatrixState()
        self.setWindowTitle(APP_NAME)
        help_menu = localized(self.menuBar().addMenu(""), "Help", setter="setTitle")
        about_action = localized(QAction(self), "About {app}", app=APP_NAME)
        about_action.triggered.connect(self.show_about)
        guide_action = localized(QAction(self), "Flag guide")
        guide_action.setShortcut("F1")
        guide_action.triggered.connect(lambda: FlagGuideDialog(self).exec())
        help_menu.addAction(guide_action)
        intro_action = localized(QAction(self), "How this app works")
        intro_action.triggered.connect(self.show_workflow_help)
        help_menu.addAction(intro_action)
        help_menu.addAction(about_action)
        lang_menu = self.menuBar().addMenu("Language / \u0632\u0628\u0627\u0646")
        group = QActionGroup(self)
        self.language_actions = {}
        for code, name in LANGUAGES.items():
            action = QAction(name, self, checkable=True)
            action.setChecked(code == language())
            action.triggered.connect(lambda _checked, c=code: self.choose_language(c))
            self.language_actions[code] = action
            group.addAction(action)
            lang_menu.addAction(action)
        self.root_edit = QLineEdit(str(_app_root()))
        self.root_edit.setReadOnly(True)
        self.root_edit.setLayoutDirection(Qt.LeftToRight)
        self.root_edit.setAlignment(Qt.AlignLeft)
        pick = localized(QPushButton(), "Change folder...")
        pick.setProperty("secondary", True)
        pick.clicked.connect(self.pick_root)
        head = QHBoxLayout()
        head.addWidget(localized(QLabel(), "Working folder:"))
        head.addWidget(self.root_edit)
        head.addWidget(pick)
        tabs = self.tabs = QTabWidget()
        tabs.setObjectName("sections")
        tabs.tabBar().setExpanding(False)
        tabs.tabBar().setCursor(Qt.PointingHandCursor)
        self.review = ReviewTab(self.root_edit)
        organize_tab = OrganizeTab(self.root_edit)
        organize_tab.archive_changing.connect(self.review.reset_review)
        tabs.addTab(_scrollable(organize_tab), tr(TAB_LABELS[0]))
        tabs.addTab(self.review, tr(TAB_LABELS[1]))
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)
        lay.addLayout(head)
        lay.addWidget(tabs, 1)
        self.setCentralWidget(central)
        self.resize(*DEFAULT_WINDOW_SIZE)
        self.review.reset_btn.clicked.connect(self._reset_window)
        layout = read_settings(_first_run_marker()).get("layout")
        if not isinstance(layout, dict):
            layout = {}
        self._restore_window_geometry(layout.get("window"))
        self.review.restore_layout(layout)

    def show_workflow_help(self):
        QMessageBox.information(self, tr("How this app works"), tr(
            "Two steps, in order: <b>1. Organize</b> sorts PDFs into the "
            "Archive, then <b>2-4. Review</b> checks and merges them into "
            "the tracker. The working folder is where Inbox/Archive/config "
            "live \u2014 it defaults to the folder this app is in."))

    def _restore_window_geometry(self, value) -> None:
        if value is None:
            return
        try:
            geometry = decode_geometry(value)
        except LayoutValidationError:
            geometry = None
        if geometry is None or not restore_widget_geometry(self, geometry):
            if self.isVisible():
                self._reset_window()
            else:
                # Keep startup hidden for the splash flow; reset only the
                # normal-window state/size for this hidden window.
                self.setWindowState(Qt.WindowNoState)
                self.resize(*DEFAULT_WINDOW_SIZE)

    def _reset_window(self):
        self.showNormal()
        self.resize(*DEFAULT_WINDOW_SIZE)

    def closeEvent(self, ev):
        if self.isVisible():
            data = {"window": encode(self.saveGeometry()), **self.review.save_layout()}
            try:
                save_setting(_first_run_marker(), "layout", data)
            except OSError:
                pass  # not fatal: the layout is just not remembered
        super().closeEvent(ev)

    def show_about(self):
        from oilapp.ui.about import AboutDialog
        AboutDialog(self).exec()

    def choose_language(self, code: str):
        if not isinstance(code, str) or code not in LANGUAGES:
            return
        try:
            save_setting(_first_run_marker(), "language", code)
        except OSError as exc:
            self.language_actions[language()].setChecked(True)
            QMessageBox.warning(self, "Language / زبان",
                                tr("Could not save the language preference.") + "\n" + explain_error(exc))
            return
        if code == language():
            return
        from oilapp.ui import theme
        set_language(code)
        self.language_actions[code].setChecked(True)
        theme.apply(QApplication.instance(), code)
        retranslate_tree(self)
        for i, key in enumerate(TAB_LABELS):
            self.tabs.setTabText(i, tr(key))
        self.review.retranslate()

    def pick_root(self):
        if self.review._busy:
            return
        path = QFileDialog.getExistingDirectory(self, tr("OilApp folder"), self.root_edit.text())
        if path:
            self.root_edit.setText(path)


SPLASH_MIN_MS = 3000  # the splash cannot be closed before this, even if startup is faster
SPLASH_TARGET_WIDTH = 960  # logical pixels (twice the previous startup width)


def _splash_display_size(image_size: QSize, available_size: QSize, footer_height: int) -> QSize:
    """Keep the artwork proportional and the complete splash inside the work area."""
    bounds = QSize(
        max(1, min(SPLASH_TARGET_WIDTH, int(available_size.width() * 0.85))),
        max(1, int(available_size.height() * 0.85) - footer_height),
    )
    if image_size.width() <= bounds.width() and image_size.height() <= bounds.height():
        return image_size
    return image_size.scaled(bounds, Qt.KeepAspectRatio)


class SplashWindow(QWidget):
    """Startup splash: an always-on-top window with a Start button.

    The main window is shown only after this window is closed, and closing is
    allowed only once the app is ready and the minimum time has passed.
    """

    startup_closed = Signal()

    def __init__(self, pixmap, min_ms: int):
        super().__init__(None, Qt.Window | Qt.WindowStaysOnTopHint)
        self.setWindowTitle(APP_NAME)
        self._ready = False
        self._min_done = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        # Brand the splash locally; do not change the main application's theme.
        self.setStyleSheet("QWidget { background-color: #052d29; }")
        img = ScaledImage()
        img.set_image(pixmap)
        lay.addWidget(img, 1)
        self.status = QLabel(tr("Loading..."))
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#d8fba3; padding:8px;")
        lay.addWidget(self.status)
        self.start_btn = QPushButton(tr("Start"))
        self.start_btn.setEnabled(False)  # until loading and the minimum time are done
        self.start_btn.setDefault(True)
        self.start_btn.setAutoDefault(True)  # Enter works too
        self.start_btn.setMinimumWidth(180)
        self.start_btn.setStyleSheet(
            "QPushButton { background:#d8fba3; color:#052d29; border-radius:8px;"
            " padding:8px 24px; font-weight:600; }"
            "QPushButton:disabled { background:#31524d; color:#8aa39f; }")
        self.start_btn.clicked.connect(self.close)
        lay.addWidget(self.start_btn, 0, Qt.AlignHCenter)
        lay.addSpacing(10)
        footer_height = max(40, self.status.sizeHint().height()) + self.start_btn.sizeHint().height() + 10
        screen = QApplication.primaryScreen()
        available = screen.availableGeometry().size() if screen else QSize(1280, 800)
        size = _splash_display_size(pixmap.size(), available, footer_height)
        self.resize(size.width(), size.height() + footer_height)
        QTimer.singleShot(min_ms, self._mark_min_done)

    def mark_ready(self):
        self._ready = True
        self._refresh()

    def _mark_min_done(self):
        self._min_done = True
        self._refresh()

    def can_close(self) -> bool:
        return self._ready and self._min_done

    def _refresh(self):
        if self.can_close():
            self.status.setText(tr("Ready. Click Start to open {app}.").format(app=APP_NAME))
            self.start_btn.setEnabled(True)
            self.start_btn.setFocus()

    def closeEvent(self, ev):
        if not self.can_close():
            ev.ignore()
            return
        ev.accept()
        self.startup_closed.emit()


def _first_run_marker() -> Path:
    return _app_root() / "config" / "ui.json"


def _is_first_run() -> bool:
    return not read_settings(_first_run_marker()).get("first_run_done")


def _mark_first_run_done():
    save_setting(_first_run_marker(), "first_run_done", True)


def _show_main_window(win):
    """The first launch opens maximized; later launches open normally."""
    if _is_first_run():
        win.showMaximized()
        try:
            _mark_first_run_done()
        except OSError:
            pass  # not fatal: worst case the next launch is also maximized
    else:
        win.show()


def main():
    from oilapp.config import ROOT
    from oilapp.ui import theme

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    set_language(startup_language(read_settings(_first_run_marker()), QLocale.system().name()))
    theme.apply(app, language())
    icon_path = ROOT / "assets" / "icon.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    splash_path = ROOT / "assets" / "splash.png"
    pix = QPixmap(str(splash_path))
    if pix.isNull():
        win = MainWindow()
        _show_main_window(win)
        return app.exec()

    # The main window is built in the background while the splash waits. It is
    # shown only after the user closes the splash window.
    splash = SplashWindow(pix, SPLASH_MIN_MS)
    state = {"win": None}

    def _load():
        state["win"] = MainWindow()
        splash.mark_ready()

    def _on_splash_closed():
        _show_main_window(state["win"])

    splash.startup_closed.connect(_on_splash_closed)
    splash.show()
    splash.raise_()
    splash.activateWindow()
    QTimer.singleShot(0, _load)
    return app.exec()


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()  # required for worker processes in the frozen exe
    raise SystemExit(main())
