"""In-app icons for the four pipeline actions shown in the reference sheet:
Import PDF, Extract Data, Validate, Export to Excel. Drawn with QPainter in
the reference colours (theme.py), so they need no image files and scale
cleanly. Each function returns a QIcon.
"""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from oilapp.ui import theme

SIZE = 28


def _canvas():
    pix = QPixmap(SIZE, SIZE)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    return pix, p


def _done(pix, p):
    p.end()
    return QIcon(pix)


def import_pdf() -> QIcon:
    """Blue PDF page with a folded corner and the 'PDF' label."""
    pix, p = _canvas()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(theme.PRIMARY))
    path = QPainterPath()
    path.moveTo(4, 2); path.lineTo(18, 2); path.lineTo(24, 8)
    path.lineTo(24, 26); path.lineTo(4, 26); path.closeSubpath()
    p.drawPath(path)
    p.setBrush(QColor(theme.SURFACE))
    fold = QPainterPath()
    fold.moveTo(18, 2); fold.lineTo(18, 8); fold.lineTo(24, 8); fold.closeSubpath()
    p.drawPath(fold)
    p.setPen(QColor(theme.SURFACE))
    f = p.font(); f.setPixelSize(7); f.setBold(True); p.setFont(f)
    p.drawText(QRectF(4, 13, 20, 10), Qt.AlignCenter, "PDF")
    return _done(pix, p)


def extract_data(*, on_primary=False) -> QIcon:
    """Four corner brackets around three text lines (a scan/extract frame)."""
    pix, p = _canvas()
    pen = QPen(QColor(theme.SURFACE if on_primary else theme.PRIMARY), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    for (x, y, dx, dy) in ((3, 3, 1, 1), (25, 3, -1, 1), (3, 25, 1, -1), (25, 25, -1, -1)):
        p.drawLine(QPointF(x, y + 6 * dy), QPointF(x, y))
        p.drawLine(QPointF(x, y), QPointF(x + 6 * dx, y))
    p.setPen(QPen(QColor(theme.SURFACE if on_primary else theme.PRIMARY), 2.4, Qt.SolidLine, Qt.RoundCap))
    for y in (10, 14, 18):
        p.drawLine(QPointF(9, y), QPointF(19, y))
    return _done(pix, p)


def validate(*, on_primary=False) -> QIcon:
    """Shield and check with a light variant for the primary button."""
    pix, p = _canvas()
    p.setPen(QPen(QColor(theme.SURFACE), 1.8) if on_primary else Qt.NoPen)
    p.setBrush(Qt.NoBrush if on_primary else QColor(theme.PRIMARY))
    shield = QPainterPath()
    shield.moveTo(14, 2); shield.lineTo(25, 6); shield.lineTo(25, 14)
    shield.quadTo(25, 22, 14, 27); shield.quadTo(3, 22, 3, 14)
    shield.lineTo(3, 6); shield.closeSubpath()
    p.drawPath(shield)
    p.setPen(QPen(QColor(theme.SURFACE), 2.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawLine(QPointF(9, 14), QPointF(13, 18))
    p.drawLine(QPointF(13, 18), QPointF(19, 10))
    return _done(pix, p)


def export_excel() -> QIcon:
    """Green Excel tile with a white X."""
    pix, p = _canvas()
    p.setPen(QPen(QColor(theme.SURFACE), 1.0))
    p.setBrush(QColor("#1D7A46"))
    p.drawRoundedRect(QRectF(3, 4, 16, 20), 2, 2)
    p.setBrush(QColor("#21A366"))
    p.drawRoundedRect(QRectF(12, 4, 13, 20), 2, 2)
    p.setPen(QColor(theme.SURFACE))
    f = p.font(); f.setPixelSize(15); f.setBold(True); p.setFont(f)
    p.drawText(QRectF(3, 4, 16, 20), Qt.AlignCenter, "X")
    return _done(pix, p)
