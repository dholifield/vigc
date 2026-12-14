"""Tests for the polish round: reversed paren colours, empty-line block width, gutter updates."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6 import QtCore, QtGui  # noqa: E402

import ui  # noqa: E402
from test_ui import make, esc, keys, _app  # noqa: E402


def test_paren_colours_are_reversed_palette():
    assert ui.RAINBOW == ["#BD93F9", "#8BE9FD", "#50FA7B", "#F1FA8C", "#FFB86C", "#FF5555"]


def block_columns(w):
    """Columns of the cursor cell that differ from the panel background (the painted block)."""
    ed = w.editor
    img = ed.viewport().grab().toImage()
    r = ed.cursorRect()
    cols = set()
    for x in range(r.left(), r.left() + 30):
        for y in range(r.top() + 1, r.bottom()):
            if img.pixelColor(x, y).name() != ui.PANEL_BG.lower():
                cols.add(x - r.left())
                break
    return cols


def test_normal_block_on_blank_line_is_as_wide_as_on_a_character():
    w = make("0", "")
    w.editor.setFocus()
    esc(w)
    _app.processEvents()
    keys(w, "gg")
    _app.processEvents()
    on_char = block_columns(w)
    keys(w, "j")
    _app.processEvents()
    on_blank = block_columns(w)
    assert on_char and on_blank
    assert max(on_blank) == max(on_char) >= 4               # same right edge: same block width
    assert len(on_blank) == max(on_blank) + 1               # solid block, no gaps


def test_gutter_repaints_immediately_when_block_count_changes():
    w = make("y = x", "y = 2x", "y = 3x")
    esc(w)
    calls = []
    w.editor.gutter.update = lambda *a: calls.append(1)
    keys(w, "dd")
    assert calls, "gutter was not asked to repaint right after a line was deleted"


def test_slider_panel_spacing_is_symmetric():
    for rows in (["a = 1", "y = a x"], ["a = 1", "b = 2", "c = 3", "y = (a+b+c) x"]):
        w = make(*rows)
        w.resize(900, 500)
        _app.processEvents()
        area = w.slider_area
        srs = sorted(w.slider_rows.values(), key=lambda s: s.geometry().top())
        top = srs[0].geometry().top()
        bottom = area.widget().height() - srs[-1].geometry().bottom() - 1
        assert abs(top - bottom) <= 1, (top, bottom)
        w.close()
