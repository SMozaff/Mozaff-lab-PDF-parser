"""Process matrix for the progress modal.

The matrix has 72 blocks in a 12x6 grid, same as before. Each block holds 10
cubes (5x2), so the total is 720 cubes. Cubes light in order as the real task
advances, so the filled share matches the old block-based progress exactly.
State lives in MatrixState, owned by the main window, so it survives switching
sections. A new run resets it to zero.
"""
import math

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

BIG_COLS, BIG_ROWS = 12, 6        # blocks
TINY_PER_BIG = 10                 # cubes inside each block
TINY_COLS, TINY_ROWS = 5, 2
BIG_TOTAL = BIG_COLS * BIG_ROWS
TINY_TOTAL = BIG_TOTAL * TINY_PER_BIG

BLUE = QColor("#1E88E5")          # electric blue
TEAL = QColor("#00D1B2")          # teal
CYAN = QColor("#00E5FF")          # scanning wave
WHITE = QColor("#FFFFFF")
EMPTY = QColor("#EEF4FF")
EMPTY_BORDER = QColor("#D6E2F5")
CUBE_EMPTY = QColor("#DCE7F7")


class MatrixState:
    def __init__(self):
        self.tiny_lit = 0
        self.completing = False  # set when the run finishes at 100%

    @property
    def lit(self) -> int:
        """Blocks that are fully lit."""
        return self.tiny_lit // TINY_PER_BIG

    def reset(self):
        self.tiny_lit = 0
        self.completing = False

    def advance_to(self, percent: float):
        clamped = max(0.0, min(100.0, percent))
        target = math.floor(clamped / 100.0 * TINY_TOTAL)
        self.tiny_lit = max(self.tiny_lit, target)  # lit cubes stay lit


class MatrixWidget(QWidget):
    HEIGHT = 85  # half of the previous 170 px area

    def __init__(self, state: MatrixState, parent=None):
        super().__init__(parent)
        self.state = state
        self.setFixedHeight(self.HEIGHT)
        self._wave = 0.0
        self._pulse = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(40)

    def _tick(self):
        self._wave = (self._wave + 0.35) % (BIG_COLS + 3)
        self._pulse = (self._pulse + 0.08) % (2 * math.pi)
        self.update()

    @staticmethod
    def _draw_cube(p, rect, color, radius):
        """Square cube with a light top band and a dark bottom band (3D bevel)."""
        p.setPen(Qt.NoPen)
        if color is None:
            p.setBrush(CUBE_EMPTY)
            p.drawRoundedRect(rect, radius, radius)
            return
        glow = QColor(color)
        glow.setAlpha(45)
        p.setBrush(glow)
        p.drawRoundedRect(rect.adjusted(-1.5, -1.5, 1.5, 1.5), radius + 1, radius + 1)
        p.setBrush(color)
        p.drawRoundedRect(rect, radius, radius)
        band = rect.height() * 0.22
        p.setBrush(QColor(255, 255, 255, 110))
        p.drawRoundedRect(QRectF(rect.x(), rect.y(), rect.width(), band), radius, radius)
        p.setBrush(QColor(11, 31, 68, 60))
        p.drawRoundedRect(QRectF(rect.x(), rect.bottom() - band, rect.width(), band), radius, radius)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), WHITE)

        gap = 4
        bw = (self.width() - gap * (BIG_COLS + 1)) / BIG_COLS
        bh = (self.height() - gap * (BIG_ROWS + 1)) / BIG_ROWS
        pad, tgap = 3, 1.5
        ts = min((bw - 2 * pad - tgap * (TINY_COLS - 1)) / TINY_COLS,
                 (bh - 2 * pad - tgap * (TINY_ROWS - 1)) / TINY_ROWS)
        ts = max(ts, 1.0)
        gw = TINY_COLS * ts + tgap * (TINY_COLS - 1)
        gh = TINY_ROWS * ts + tgap * (TINY_ROWS - 1)
        radius = max(0.6, ts * 0.18)

        completing = self.state.completing
        flash = (math.sin(self._pulse) + 1) / 2 if completing else 0.0
        tiny_lit = self.state.tiny_lit

        for b in range(BIG_TOTAL):
            row, col = divmod(b, BIG_COLS)
            bx = gap + col * (bw + gap)
            by = gap + row * (bh + gap)
            p.setPen(QPen(EMPTY_BORDER, 1))
            p.setBrush(EMPTY)
            p.drawRoundedRect(QRectF(bx, by, bw, bh), 3, 3)

            ox = bx + (bw - gw) / 2
            oy = by + (bh - gh) / 2
            color = BLUE if (row + col) % 2 == 0 else TEAL
            dist = abs(col - self._wave)
            for t in range(TINY_PER_BIG):
                idx = b * TINY_PER_BIG + t
                tr, tc = divmod(t, TINY_COLS)
                rect = QRectF(ox + tc * (ts + tgap), oy + tr * (ts + tgap), ts, ts)
                lit = idx < tiny_lit
                self._draw_cube(p, rect, color if lit else None, radius)
                if dist < 1.5:  # scanning wave passes over the whole matrix
                    wave = QColor(CYAN)
                    wave.setAlpha(int(140 * (1 - dist / 1.5)))
                    p.setPen(Qt.NoPen)
                    p.setBrush(wave)
                    p.drawRoundedRect(rect, radius, radius)
                if completing and lit and flash > 0:  # synchronized completion pulse
                    sync = QColor(255, 255, 255)
                    sync.setAlpha(int(120 * flash))
                    p.setPen(Qt.NoPen)
                    p.setBrush(sync)
                    p.drawRoundedRect(rect, radius, radius)
        p.end()
