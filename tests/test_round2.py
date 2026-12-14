"""Tests for the second round: colour popup / hex validation, yank-paste colours,
undefined-variable orange, draggable panel width, start-up mode."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402
from PySide6 import QtCore  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

import ui  # noqa: E402
from test_ui import make, esc, keys, datas, colors, lines, wait, char_colors, _app  # noqa: E402

L = QtCore.Qt.LeftButton
NOMOD = QtCore.Qt.NoModifier


def gutter_point(w, row):
    b = w.editor.document().findBlockByNumber(row)
    geo = w.editor.blockBoundingGeometry(b).translated(w.editor.contentOffset())
    return QtCore.QPoint(13, int(geo.center().y()))


# ---- hex validation -----------------------------------------------------------------

@pytest.mark.parametrize("text,want", [
    ("#FF8800", "#ff8800"), ("ff8800", "#ff8800"), ("  #aBcDeF ", "#abcdef"), ("#000000", "#000000"),
    ("#fff", None), ("fff", None), ("12345g", None), ("#1234567", None), ("", None), ("#", None),
    ("##123456", None), ("12 456", None), ("rgb(1,2,3)", None),
])
def test_parse_hex(text, want):
    assert ui.parse_hex(text) == want


def test_quick_click_toggles_and_hold_opens_colour_popup():
    w = make("y = sin(x)", "y = x")
    g = w.editor.gutter
    pt = gutter_point(w, 0)
    QTest.mouseClick(g, L, NOMOD, pt)
    assert datas(w)[0].visible is False and w.editor.color_popup is None
    QTest.mouseClick(g, L, NOMOD, pt)
    assert datas(w)[0].visible is True
    QTest.mousePress(g, L, NOMOD, pt)
    wait(600)
    QTest.mouseRelease(g, L, NOMOD, pt)
    pop = w.editor.color_popup
    assert pop is not None and pop.isVisible()
    assert datas(w)[0].visible is True                          # the hold did not toggle
    pop.pick("#123456")
    assert datas(w)[0].color == "#123456"
    assert w.items[datas(w)[0].uid].opts["pen"].color().name() == "#123456"
    pop.close()


def test_colour_popup_hex_field():
    w = make("y = sin(x)")
    before = datas(w)[0].color
    pop = w.editor.open_color_popup(0)
    pop.hex.setText("nonsense")
    QTest.keyClick(pop.hex, QtCore.Qt.Key_Return)
    assert datas(w)[0].color == before                          # invalid: ignored
    pop.hex.setText("A1B2C3")
    QTest.keyClick(pop.hex, QtCore.Qt.Key_Return)
    assert datas(w)[0].color == "#a1b2c3"


def test_hold_on_non_plottable_line_does_nothing():
    w = make("a = 2", "y = x")
    g = w.editor.gutter
    QTest.mousePress(g, L, NOMOD, gutter_point(w, 0))
    wait(600)
    QTest.mouseRelease(g, L, NOMOD, gutter_point(w, 0))
    assert w.editor.color_popup is None


# ---- undefined variables: orange -----------------------------------------------------------

def test_undefined_variable_line_is_orange_real_errors_red():
    w = make("y = k*x", "y = sin(", "a = b", "b = a", "y = x")
    ds = datas(w)
    assert ds[0].error and ds[0].missing
    assert ds[1].error and not ds[1].missing
    assert ds[2].error and not ds[2].missing                    # circular definition
    cc = char_colors(w, 0)
    assert cc[4] == ui.MISSING.lower() and set(cc[:4] + cc[5:]) == {ui.MISSING.lower()}
    assert set(char_colors(w, 1)) >= {ui.ERROR}
    assert ui.ERROR in char_colors(w, 1) and ui.MISSING.lower() not in char_colors(w, 1)
    assert ui.MISSING.lower() not in char_colors(w, 2)
    assert set(char_colors(w, 4)) == {ui.TEXT}


def test_undefined_variable_with_syntax_error_stays_red():
    w = make("y = k*(")
    assert datas(w)[0].error and not datas(w)[0].missing


# ---- draggable width -----------------------------------------------------------------------

def move(vp, x, y):
    """Hover move, delivered directly (QTest.mouseMove skips it if the pointer is already there)."""
    from PySide6 import QtGui
    from PySide6.QtWidgets import QApplication
    gp = vp.mapToGlobal(QtCore.QPoint(x, y))
    QApplication.sendEvent(vp, QtGui.QMouseEvent(QtCore.QEvent.MouseMove, QtCore.QPointF(x, y),
                                                 QtCore.QPointF(gp), QtCore.Qt.NoButton,
                                                 QtCore.Qt.NoButton, QtCore.Qt.NoModifier))


def drag(vp, x0, x1, y=300):
    QTest.mousePress(vp, L, NOMOD, QtCore.QPoint(x0, y))
    step = 20 if x1 > x0 else -20
    x = x0
    while (step > 0 and x < x1) or (step < 0 and x > x1):
        x += step
        QTest.mouseMove(vp, QtCore.QPoint(x, y))
    QTest.mouseMove(vp, QtCore.QPoint(x1, y))
    QTest.mouseRelease(vp, L, NOMOD, QtCore.QPoint(x1, y))


def test_drag_y_axis_labels_resizes_panel_without_panning():
    w = make("y = sin(x)")
    vp = w.plot.viewport()
    assert w.left_panel.width() == 380
    move(vp, 15, 300)
    assert vp.cursor().shape() == QtCore.Qt.SizeHorCursor
    move(vp, 300, 300)
    assert vp.cursor().shape() != QtCore.Qt.SizeHorCursor
    view = w.vb.viewRange()
    drag(vp, 15, 115)
    assert w.left_panel.width() == 480
    assert w.vb.viewRange() == view                             # no pan
    drag(vp, 15, -2000)
    assert w.left_panel.width() == 180                          # minimum
    drag(vp, 15, 5000)
    assert w.left_panel.width() == int(w.width() * 0.7)         # maximum
    w.left_panel.setFixedWidth(380)

    w = make("y = sin(x)")                                      # fresh window: plot itself still pans
    vp = w.plot.viewport()
    view = w.vb.viewRange()
    drag(vp, 300, 420)
    assert w.left_panel.width() == 380 and w.vb.viewRange() != view


def test_starts_in_insert_mode():
    w = make()
    assert w.editor.vim.mode == "insert"
