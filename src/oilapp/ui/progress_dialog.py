"""Modal progress monitor: bar, summary counters and a terminal-style log.

The work runs in a worker thread and reports through Event objects; the
dialog only touches widgets from the GUI thread.
"""
from threading import Event as ThreadEvent

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar, QPushButton, QVBoxLayout,
)

from oilapp.progress import Cancelled, CancellableProgress
from oilapp.i18n import display_number, explain_error, language, tr
from oilapp.ui import theme
from oilapp.ui.progress_matrix import MatrixState, MatrixWidget

SUCCESS = {"moved", "extracted", "merged", "added"}
SKIPPED = {"duplicate", "held", "skipped"}
FAILED = {"error"}
COUNTER_LABELS = (("total", "Total"), ("completed", "Completed"), ("successful", "Successful"),
                  ("skipped", "Held / skipped"), ("failed", "Processing errors"))


class _Worker(QThread):
    event = Signal(object)
    succeeded = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, fn):
        super().__init__()
        self._fn = fn
        self._cancel = ThreadEvent()

    def request_cancel(self):
        self._cancel.set()

    @property
    def cancel_requested(self):
        return self._cancel.is_set()

    def run(self):
        try:
            result = self._fn(CancellableProgress(self.event.emit, self._cancel.is_set))
        except Cancelled:
            self.cancelled.emit()
            return
        except Exception as exc:  # noqa: BLE001 - shown in the monitor
            self.failed.emit(explain_error(exc, include_type=True))
            return
        self.succeeded.emit(result)


class ProgressDialog(QDialog):
    def __init__(self, title: str, parent=None, matrix_state: MatrixState = None):
        super().__init__(parent)
        self.matrix_state = matrix_state or MatrixState()
        self.setWindowTitle(title)
        self.setModal(True)
        self.resize(640, 520)
        self._running = False
        self._problems = []
        self.setSizeGripEnabled(True)
        self._counts = {"total": 0, "completed": 0, "successful": 0, "skipped": 0, "failed": 0}

        lay = QVBoxLayout(self)
        self.status = QLabel(tr("Starting..."))
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        theme.set_status(self.status, "info")
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName(tr("Completed"))
        self.matrix = MatrixWidget(self.matrix_state)

        grid = QGridLayout()
        self._labels = {}
        for col, (key, caption) in enumerate(COUNTER_LABELS):
            grid.addWidget(QLabel(tr(caption)), 0, col)
            value = QLabel(display_number(0))
            value.setProperty("counter", True)
            self._labels[key] = value
            grid.addWidget(value, 1, col)

        self.log = QPlainTextEdit(readOnly=True)
        mono = QFont("Monospace")
        mono.setStyleHint(QFont.Monospace)
        self.log.setFont(mono)

        self.close_btn = QPushButton(tr("Close"))
        self.close_btn.setEnabled(False)
        self.close_btn.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_btn = QPushButton(tr("Cancel"))
        self.cancel_btn.setProperty("secondary", True)
        self.cancel_btn.setToolTip(tr("Stop at a safe point. Finished work is kept."))
        self.cancel_btn.clicked.connect(self.cancel)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.close_btn)

        lay.addWidget(self.status)
        lay.addWidget(self.progress)
        lay.addWidget(self.matrix)
        lay.addLayout(grid)
        lay.addWidget(self.log, 1)
        lay.addLayout(buttons)

    # --- running a job -------------------------------------------------
    def run(self, fn, on_done, on_fail, *, discard_cancelled_result=False):
        """fn(emit) runs in a worker thread. Blocks (modal) until it finishes."""
        self._on_done, self._on_fail = on_done, on_fail
        self._discard_cancelled_result = discard_cancelled_result
        self._running = True
        self.matrix_state.reset()
        self._worker = _Worker(fn)
        self._worker.event.connect(self.handle)
        self._worker.succeeded.connect(self._ok)
        self._worker.failed.connect(self._bad)
        self._worker.cancelled.connect(self._stopped)
        self._worker.start()
        result = self.exec()
        self._worker.wait()
        return result

    def _ok(self, result):
        if self._discard_cancelled_result and self._worker.cancel_requested:
            self._stopped()
            return
        self.status.setText(tr("Validating results..."))
        try:
            extra = self._on_done(result)
        except Exception as exc:
            self._bad(explain_error(exc, include_type=True))
            return
        if extra is False:
            self._bad(tr("Review validation failed. Check the review log and rebuild."))
            return
        if not self._counts["total"]:
            self._counts["total"] = self._counts["completed"]
            self._labels["total"].setText(display_number(self._counts["total"]))
        if self._counts["failed"]:
            heading = tr("Finished with errors. Review the log before continuing.")
        elif self._counts["skipped"]:
            heading = tr("Finished with held or skipped files. Review the log for details.")
        elif not self._counts["total"]:
            heading = tr("Finished. No files needed processing.")
        else:
            heading = tr("Finished.")
        self._finish(heading, done=True, status="error" if self._counts["failed"] else
                     "warning" if self._counts["skipped"] else "success")
        if isinstance(extra, list):
            for line in extra:
                self.log.appendPlainText(line)

    def _bad(self, message: str):
        # Keep the short actionable Persian message in the status label and
        # the full diagnostic, including the original exception, in the log.
        heading = message.split("\n", 1)[0] if language() == "fa" else message
        self.log.appendPlainText(message)
        self._finish(tr("Stopped: {msg}").format(msg=heading))
        self._on_fail(message)

    def cancel(self):
        if not self._running:
            return
        self._worker.request_cancel()
        self.cancel_btn.setEnabled(False)
        self.status.setText(tr("Cancelling safely..."))
        theme.set_status(self.status, "warning")

    def _stopped(self):
        message = tr("cancelled. Run the step again to continue where it stopped.")
        self._finish(tr("Cancelled."), status="warning")
        self._on_fail(message)

    def _finish(self, text: str, done: bool = False, *, status: str = "error"):
        self._running = False
        self.cancel_btn.setEnabled(False)
        self.status.setText(text)
        theme.set_status(self.status, status)
        self.progress.setRange(0, max(1, self._counts["total"]))
        self.progress.setValue(self._counts["completed"])
        if done:
            self.matrix_state.advance_to(100)
            self.matrix_state.completing = True
        self.close_btn.setEnabled(True)
        if self._problems:
            self.log.appendPlainText(tr("\n--- {n} file(s) not processed, and why ---").format(n=display_number(len(self._problems))))
            for event in self._problems:
                self.log.appendPlainText(f"* {event.item or event.message} [{tr(event.outcome)}]: "
                                         f"{event.reason or event.message}")

    # --- events from the worker -----------------------------------------
    def handle(self, event):
        if not (self._running and self._worker.cancel_requested):
            self.status.setText(event.message.split("\n", 1)[0] if language() == "fa" else event.message)
        if event.total:
            self._counts["total"] = event.total

        if event.outcome in SKIPPED | FAILED:
            self._problems.append(event)
        if event.outcome:
            if event.outcome in SUCCESS | SKIPPED | FAILED:
                self._counts["completed"] += 1
            if event.outcome in SUCCESS:
                self._counts["successful"] += 1
            elif event.outcome in SKIPPED:
                self._counts["skipped"] += 1
            elif event.outcome in FAILED:
                self._counts["failed"] += 1
        for key, label in self._labels.items():
            label.setText(display_number(self._counts[key]))
        if self._counts["total"]:
            self.progress.setRange(0, 100)
            self.progress.setValue(min(99, int(100 * self._counts["completed"] / self._counts["total"])))
            self.matrix_state.advance_to(min(99, 100 * self._counts["completed"] / self._counts["total"]))
            self.matrix.update()
        self.log.appendPlainText(f"[{tr(event.level.upper()):5}] {event.message}")

    def closeEvent(self, ev):
        if self._running:
            ev.ignore()  # cannot close while work is still running
        else:
            super().closeEvent(ev)

    def accept(self):
        if self._running:
            return
        super().accept()

    def reject(self):
        if self._running:
            return
        super().reject()
