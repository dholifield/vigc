"""Tests for the fifth round: parenthesis colours follow the curve palette; unmatched parens underlined."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6 import QtGui  # noqa: E402

import ui  # noqa: E402
from test_ui import make, char_colors  # noqa: E402


def formats(w, row):
    b = w.editor.document().findBlockByNumber(row)
    return b.layout().formats()


def underlined(w, row):
    out = set()
    for r in formats(w, row):
        if r.format.underlineStyle() != QtGui.QTextCharFormat.NoUnderline:
            out.update(range(r.start, r.start + r.length))
    return out


def test_paren_colours_are_the_curve_palette_in_order():
    assert ui.RAINBOW == ui.PALETTE[::-1]
    w = make("((((((x))))))")
    cc = char_colors(w, 0)
    assert cc[:6] == [c.lower() for c in ui.PALETTE[::-1]]
    assert cc[0] == "#bd93f9"


def test_unmatched_parens_are_error_red_and_underlined_matched_are_not():
    w = make("y = (x+1")
    assert char_colors(w, 0)[4] == ui.ERROR
    assert underlined(w, 0) == {4}
    w = make("y = x) + (1")
    assert underlined(w, 0) == {5, 9}
    w = make("y = sin(cos(x))")
    assert underlined(w, 0) == set()
    w = make("y = (x)")                                          # matched outermost paren is palette red, not underlined
    assert char_colors(w, 0)[4] == "#bd93f9" and underlined(w, 0) == set()
