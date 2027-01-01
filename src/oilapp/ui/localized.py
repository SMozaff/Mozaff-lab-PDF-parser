"""Bind source-language UI text to existing widgets for live language changes."""
from PySide6.QtCore import QObject

from oilapp.i18n import tr


def bind_dynamic(widget, setter, render):
    """Keep the renderer, not a translated string; never rebuild the widget."""
    bindings = getattr(widget, "_localized_text", {})
    bindings[setter] = render
    widget._localized_text = bindings
    getattr(widget, setter)(render())
    return widget


def localized(widget, key, setter="setText", **fields):
    return bind_dynamic(widget, setter, lambda: tr(key).format(**fields) if fields else tr(key))


def retranslate_tree(root):
    for widget in [root, *root.findChildren(QObject)]:
        for setter, render in getattr(widget, "_localized_text", {}).items():
            getattr(widget, setter)(render())
