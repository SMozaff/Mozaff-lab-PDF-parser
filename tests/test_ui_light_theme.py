"""UI-13: contrast and live Qt presentation, independent of parser fixtures."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton, QStyle, QStyleOptionButton

from oilapp.ui import theme


def contrast(foreground, background):
    def luminance(color):
        channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in channels]
        return sum(a * b for a, b in zip(linear, (.2126, .7152, .0722)))
    lo, hi = sorted((luminance(foreground), luminance(background)))
    return (hi + .05) / (lo + .05)


@pytest.mark.parametrize("fg,bg", [
    (theme.SURFACE, theme.PRIMARY),
    (theme.SURFACE, theme.PRIMARY_HOVER),
    (theme.SURFACE, theme.PRIMARY_PRESSED),
    (theme.PRIMARY, theme.SURFACE),
    (theme.PRIMARY, theme.HOVER),
    (theme.PRIMARY, theme.SELECTED),
    (theme.TEXT_PRIMARY, theme.SELECTED),
    (theme.TEXT_SECONDARY, theme.SURFACE),
    (theme.TEXT_SECONDARY, theme.BACKGROUND),
    (theme.DISABLED_TEXT, theme.DISABLED_BG),
    (theme.SURFACE, theme.TEXT_PRIMARY),
    *theme.STATUS_COLORS.values(),
])
def test_text_contrast(fg, bg):
    assert contrast(fg, bg) >= 4.5


@pytest.fixture
def app():
    app = QApplication.instance() or QApplication([])
    previous = app.styleSheet(), app.palette(), app.font(), app.layoutDirection()
    theme.apply(app)
    try:
        yield app
    finally:
        theme.apply(app, "fa" if previous[3] == Qt.RightToLeft else "en")
        app.setStyleSheet(previous[0])
        app.setPalette(previous[1])
        app.setFont(previous[2])
        app.setLayoutDirection(previous[3])


@pytest.mark.parametrize("secondary", [False, True])
def test_buttons_have_distinct_enabled_and_disabled_palette(app, secondary):
    button = QPushButton("Action")
    button.setProperty("secondary", secondary)
    button.ensurePolished()
    button.show()
    app.processEvents()
    assert button.palette().color(QPalette.ButtonText) == QColor(theme.PRIMARY if secondary else theme.SURFACE)
    button.setEnabled(False)
    app.processEvents()
    assert button.palette().color(QPalette.Disabled, QPalette.ButtonText) == QColor(theme.DISABLED_TEXT)
    assert button.palette().color(QPalette.Disabled, QPalette.Button) == QColor(theme.DISABLED_BG)
    button.close()


def test_checkbox_has_distinct_native_checkmark(app):
    box = QCheckBox("Include sample")
    box.show()
    app.processEvents()
    option = QStyleOptionButton()
    box.initStyleOption(option)
    indicator = box.style().subElementRect(QStyle.SE_CheckBoxIndicator, option, box)
    assert indicator.width() > 0 and indicator.height() > 0
    unchecked = box.grab(indicator).toImage()
    box.setChecked(True)
    app.processEvents()
    checked = box.grab(indicator).toImage()
    assert checked != unchecked
    # The indicator must contain a mark, not a single flat color.
    assert len({checked.pixel(x, y) for x in range(3, checked.width() - 3)
                for y in range(3, checked.height() - 3)}) > 1
    box.close()


@pytest.mark.parametrize("code", ["en", "fa"])
def test_status_roles_repolish_and_preserve_text_and_direction(app, code):
    theme.apply(app, code)
    from oilapp.ui.progress_dialog import ProgressDialog
    dlg = ProgressDialog("Progress")
    dlg.show()
    app.processEvents()
    assert dlg.layoutDirection() == (Qt.RightToLeft if code == "fa" else Qt.LeftToRight)
    label = QLabel("Status / وضعیت", dlg)
    label.ensurePolished()
    for state, (fg, bg) in theme.STATUS_COLORS.items():
        theme.set_status(label, state)
        assert label.property("status") == state
        assert label.palette().color(QPalette.WindowText) == QColor(fg)
        assert label.palette().color(QPalette.Window) == QColor(bg)
        assert label.text() == "Status / وضعیت"
    dlg._finish("Cancelled", status="warning")
    assert dlg.status.property("status") == "warning"
    assert dlg.close_btn.isEnabled() and not dlg.cancel_btn.isEnabled()
    dlg.close()
