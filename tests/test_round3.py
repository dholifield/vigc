"""Tests for the third round: Dracula palette, result rows under calculator lines."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6 import QtCore, QtGui  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

import ui  # noqa: E402
from test_ui import make, esc, keys, datas, lines, wait, _app  # noqa: E402


def margins(w):
    return [b.blockFormat().bottomMargin() for b in w.editor._blocks()]


def line_h(w):
    return float(w.editor.fontMetrics().lineSpacing())


def undo_steps(w):
    return w.editor.document().availableUndoSteps()


# ---- palette ---------------------------------------------------------------------------

def test_dracula_palette_and_paren_colours():
    assert ui.PALETTE_NAME == "dracula"
    assert ui.PALETTE == ["#FF5555", "#FFB86C", "#F1FA8C", "#50FA7B", "#8BE9FD", "#BD93F9"]
    assert ui.RAINBOW == ui.PALETTE[::-1]                     # parentheses use the curve colours, reversed
    assert "#FF79C6" not in ui.RAINBOW
    assert len(set(ui.RAINBOW)) == len(ui.RAINBOW)


# ---- result rows ------------------------------------------------------------------------

def test_result_row_appears_and_disappears():
    w = make("2^10/3", "y = x")
    h = line_h(w)
    assert margins(w) == [h, 0.0]
    keys(w, "gg")                                            # ensure cursor somewhere harmless
    w.editor.set_line_text(0, "y = 2")                        # no longer a calculator line
    w.refresh()
    assert margins(w) == [0.0, 0.0]
    w.editor.set_line_text(0, "1+1")
    w.refresh()
    assert margins(w) == [h, 0.0] and datas(w)[0].msg == "2"


def test_derived_variable_gets_result_row_but_slider_variable_does_not():
    w = make("a = 2", "b = a*2")
    h = line_h(w)
    assert margins(w) == [0.0, h]


def test_result_rows_do_not_pollute_undo_and_u_after_typing_works():
    w = make()
    keys(w, "2+2")
    wait(300)                                                # debounce -> refresh -> result row
    assert margins(w)[0] == line_h(w)
    esc(w)
    keys(w, "u")
    assert lines(w) == [""]                                  # one undo removes the typing
    wait(300)
    assert margins(w)[0] == 0.0                              # result row gone with it
    n = undo_steps(w)
    keys(w, "u")                                             # the empty document's own initial step
    assert lines(w) == [""] and undo_steps(w) <= n           # no stuck margin undo
    from test_ui import ctrl_r
    ctrl_r(w)
    ctrl_r(w)
    wait(300)
    assert lines(w) == ["2+2"] and margins(w)[0] == line_h(w)


def test_undo_history_has_no_margin_steps_after_result_appears_and_disappears():
    w = make()
    keys(w, "1+1")
    wait(300)
    assert margins(w)[0] == line_h(w)
    keys(w, "x")                                             # '1+1x' is a curve: result row disappears
    wait(300)
    assert margins(w)[0] == 0.0
    esc(w)
    keys(w, "u")                                             # typing is one undo group
    assert lines(w) == [""]
    from test_ui import ctrl_r
    ctrl_r(w)
    wait(300)
    assert lines(w) == ["1+1x"] and margins(w)[0] == 0.0


def test_jk_move_between_lines_regardless_of_result_rows():
    w = make("2+2", "y = x", "3*3", "y = 2x")
    esc(w)
    keys(w, "gg")
    rows = []
    for _ in range(3):
        keys(w, "j")
        rows.append(w.editor.qdoc.cursor()[0])
    assert rows == [1, 2, 3]
    for _ in range(3):
        keys(w, "k")
        rows.append(w.editor.qdoc.cursor()[0])
    assert rows[3:] == [2, 1, 0]
    assert lines(w) == ["2+2", "y = x", "3*3", "y = 2x"]


def test_gutter_circles_stay_aligned_with_lines_when_result_rows_exist():
    w = make("2+2", "y = x", "3*3", "y = 2x")
    ed = w.editor
    ys = []
    for i in range(4):
        b = ed.document().findBlockByNumber(i)
        ys.append(ed.blockBoundingGeometry(b).translated(ed.contentOffset()).top())
    h = line_h(w)
    assert ys[1] - ys[0] == 2 * h                             # calc line + its result row
    assert ys[2] - ys[1] == h
    assert ys[3] - ys[2] == 2 * h
    # clicking the gutter beside the second curve toggles that line, not a neighbour
    y = ys[3] + h / 2
    ed.gutter_click(y)
    assert datas(w)[3].visible is False and datas(w)[1].visible is True


def test_long_result_is_elided_and_tooltip_has_full_value():
    w = make("1/3+10^12*1.0000000001")
    w.resize(700, 500)
    w.left_panel.setFixedWidth(70)
    _app.processEvents()
    w.editor.viewport().repaint()
    assert 0 in w.editor._elided
    d = datas(w)[0]
    assert d.msg and not d.msg.startswith("=")
    # a short result is not elided
    w2 = make("1+1")
    w2.editor.viewport().repaint()
    assert 0 not in w2.editor._elided


def test_plain_text_paste_only():
    w = make()
    assert w.editor.acceptRichText() is False


def test_tooltip_on_elided_result_row_shows_full_value(monkeypatch):
    w = make("1/3+10^12*1.0000000001")
    w.left_panel.setFixedWidth(70)
    _app.processEvents()
    ed = w.editor
    ed.viewport().repaint()
    assert 0 in ed._elided
    shown = []
    monkeypatch.setattr(ui.W.QToolTip, "showText", lambda pos, text, *a: shown.append(text))
    b = ed.document().firstBlock()
    geo = ed.blockBoundingGeometry(b).translated(ed.contentOffset())
    y = geo.bottom() + b.blockFormat().bottomMargin() / 2
    ev = QtGui.QHelpEvent(QtCore.QEvent.ToolTip, QtCore.QPoint(40, int(y)), QtCore.QPoint(40, int(y)))
    _app.sendEvent(ed.viewport(), ev)
    assert shown == [datas(w)[0].msg]
