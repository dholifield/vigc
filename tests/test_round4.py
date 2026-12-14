"""Tests for the fourth round: visible block cursor in NORMAL mode, no mode label, result styles."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6 import QtCore, QtGui, QtWidgets as W  # noqa: E402

import ui  # noqa: E402
from test_ui import make, esc, keys, _app, datas  # noqa: E402


def cursor_area_colors(w):
    """Colours of the pixels in the cursor cell."""
    ed = w.editor
    r = ed.cursorRect()
    img = ed.viewport().grab().toImage()
    cw = ed.fontMetrics().horizontalAdvance("y")
    cols = {}
    for x in range(r.left(), r.left() + max(cw, 2)):
        for y in range(r.top() + 2, r.bottom() - 1):
            c = img.pixelColor(x, y).name()
            cols[c] = cols.get(c, 0) + 1
    return cols


def test_block_cursor_is_visible_in_normal_mode_and_thin_in_insert():
    w = make("y = x + 1")
    w.editor.setFocus()
    _app.processEvents()
    assert w.editor.vim.mode == "insert" and w.editor.cursorWidth() == 1
    esc(w)
    _app.processEvents()
    assert w.editor.vim.mode == "normal" and w.editor.cursorWidth() == 0   # native caret hidden
    cols = cursor_area_colors(w)
    assert cols.get(ui.TEXT.lower(), 0) > 20                  # light block painted
    keys(w, "i")
    _app.processEvents()
    assert w.editor.cursorWidth() == 1
    cols = cursor_area_colors(w)
    assert cols.get(ui.TEXT.lower(), 0) < 20                  # no block in insert mode


def test_mode_label_removed():
    w = make()
    assert not hasattr(w, "mode_label")
    labels = [l.text() for l in w.findChildren(W.QLabel)]
    assert not any("NORMAL" in t or "INSERT" in t for t in labels)


def test_result_is_stored_without_equals_sign():
    w = make("2^10/3", "a = 2", "b = a*2")
    ds = datas(w)
    assert ds[0].msg == "341.3333333" and ds[2].msg == "4"
    assert not hasattr(ui, "RESULT_STYLE")
