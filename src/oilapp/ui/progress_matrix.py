"""Process matrix for the progress modal.

State (how many cells are lit) lives in MatrixState, owned by the main window,
so it survives switching sections. It only moves forward within a run; a new
run resets it to zero. Cells light in order as the real task advances.
"""
import math

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

COLS, ROWS = 12, 6
CELLS = COLS * ROWS
BLUE = QColor("#1E88E5")   # electric blue
TEAL = QColor("#00D1B2")   # teal
CYAN = QColor("#00E5FF")   # scanning wave
EMPTY = QColor("#EEF4FF")
EMPTY_BORDER = QColor("#D6E2F5")


class MatrixState:
    def __init__(self):
        self.lit = 0
        self.completing = False  # set when the run finishes at 100%

    def reset(self):
        self.lit = 0
        self.completing = False

    def advance_to(self, percent: float):
        target = math.floor(max(0.0, min(100.0, percent)) / 100.0 * CELLS)
        self.lit = max(self.lit, target)  # completed cells stay lit


class MatrixWidget(QWidget):
    def __init__(self, state: MatrixState, parent=None):
        super().__init__(parent)
        self.state = state
        self.setMinimumHeight(170)
        self._wave = 0.0
        self._pulse = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(40)

    def _tick(self):
        self._wave = (self._wave + 0.35) % (COLS + 3)
        self._pulse = (self._pulse + 0.08) % (2 * math.pi)
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#FFFFFF"))

        w, h = self.width(), self.height()
        gap = 6
        cw = (w - gap * (COLS + 1)) / COLS
        ch = (h - gap * (ROWS + 1)) / ROWS
        completing = self.state.completing
        flash = (math.sin(self._pulse) + 1) / 2 if completing else 0.0

        for i in range(CELLS):
            row, col = divmod(i, COLS)
            x = gap + col * (cw + gap)
            y = gap + row * (ch + gap)
            rect = QRectF(x, y, cw, ch)
            lit = i < self.state.lit

            if lit:
                color = BLUE if (row + col) % 2 == 0 else TEAL
                # subtle glow behind the lit cell
                glow = QColor(color)
                glow.setAlpha(45)
                p.setPen(Qt.NoPen)
                p.setBrush(glow)
                p.drawRoundedRect(rect.adjusted(-3, -3, 3, 3), 7, 7)
                p.setBrush(color)
                p.drawRoundedRect(rect, 5, 5)
            else:
                p.setPen(QPen(EMPTY_BORDER, 1))
                p.setBrush(EMPTY)
                p.drawRoundedRect(rect, 5, 5)

            # scanning wave passes over the whole matrix (not progress)
            dist = abs(col - self._wave)
            if dist < 1.5:
                wave = QColor(CYAN)
                wave.setAlpha(int(140 * (1 - dist / 1.5)))
                p.setPen(Qt.NoPen)
                p.setBrush(wave)
                p.drawRoundedRect(rect, 5, 5)

            if completing and lit and flash > 0:
                sync = QColor("#FFFFFF")
                sync.setAlpha(int(120 * flash))
                p.setPen(Qt.NoPen)
                p.setBrush(sync)
                p.drawRoundedRect(rect, 5, 5)
        p.end()
