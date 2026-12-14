"""Headless tests of the Qt window (no display needed). Keys are sent through QTest so the
real keyPressEvent / vim / undo paths run."""
import os
import random
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pytest

pytest.importorskip("PySide6")
from PySide6 import QtCore, QtWidgets  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

import ui  # noqa: E402
from ui import GraphCalc  # noqa: E402

Qt = QtCore.Qt
_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
_app.setStyle("Fusion")


def make(*texts):
    w = GraphCalc(list(texts))
    w.show()
    _app.processEvents()
    w.redraw()
    return w


def esc(w):
    QTest.keyClick(w.editor, Qt.Key_Escape)


def keys(w, text):
    """Type characters (insert mode: text, normal mode: vim commands)."""
    QTest.keyClicks(w.editor, text)


def enter(w):
    QTest.keyClick(w.editor, Qt.Key_Return)


def ctrl_r(w):
    QTest.keyClick(w.editor, Qt.Key_R, Qt.ControlModifier)


def goto(w, row, col=0):
    w.editor.qdoc.set_cursor(row, col)


def lines(w):
    return w.editor.lines()


def datas(w):
    return w.editor.datas()


def colors(w):
    return [d.color for d in datas(w)]


def wait(ms):
    t = time.monotonic() + ms / 1000
    while time.monotonic() < t:
        _app.processEvents()
        time.sleep(0.005)


def line_colors(w, row):
    """Foreground colours (name list) applied by the highlighter to a line."""
    b = w.editor.document().findBlockByNumber(row)
    return [r.format.foreground().color().name() for r in b.layout().formats()]


def curve_at(w, row, x):
    d = datas(w)[row]
    xs, ys = w.drawn[d.uid]
    return float(np.interp(x, xs, ys))


# ---- modes and basic typing ----------------------------------------------------------------

def test_starts_in_insert_mode_and_typing_plots_after_debounce():
    w = make()
    assert w.editor.vim.mode == "insert"
    assert not w.editor.overwriteMode()
    keys(w, "y = x^2")
    assert lines(w) == ["y = x^2"]
    assert w.parsed == [] or w.parsed[0].kind == "empty"      # not parsed yet (debounced)
    wait(300)
    assert w.parsed[0].kind == "curve" and datas(w)[0].uid in w.drawn
    assert curve_at(w, 0, 3.0) == pytest.approx(9.0, abs=0.05)


def test_esc_goes_to_normal_block_cursor_and_indicator():
    w = make("y = x")
    esc(w)
    assert w.editor.vim.mode == "normal"
    assert w.editor.overwriteMode()                            # block cursor
    keys(w, "i")
    assert w.editor.vim.mode == "insert"


def test_normal_mode_never_inserts_text():
    w = make("y = x")
    esc(w)
    keys(w, "qzQ;'[]{}~!@#%^&*-_=+/?|,.12345")
    QTest.keyClick(w.editor, Qt.Key_Backspace)
    QTest.keyClick(w.editor, Qt.Key_Delete)
    QTest.keyClick(w.editor, Qt.Key_Tab)
    QTest.keyClick(w.editor, Qt.Key_Return)
    assert lines(w) == ["y = x"]


def test_cursor_clamped_on_a_character_in_normal_mode():
    w = make("y = x")
    esc(w)
    keys(w, "$")
    assert w.editor.qdoc.cursor() == (0, 4)
    c = w.editor.textCursor()                                  # e.g. a mouse click past the end
    c.movePosition(c.MoveOperation.EndOfBlock)
    w.editor.setTextCursor(c)
    assert w.editor.qdoc.cursor() == (0, 4)
    keys(w, "A")                                               # insert mode may sit after the last char
    assert w.editor.qdoc.cursor() == (0, 5)


def test_vim_motions_and_edits_in_the_real_editor():
    # comment lines are used as plain text so leaving insert mode does not create sliders
    w = make("# foo bar baz", "# second")
    esc(w)
    keys(w, "wD")
    assert lines(w) == ["# ", "# second"]
    keys(w, "jx")
    assert lines(w) == ["# ", "#second"]
    keys(w, "kcwxx")                                           # cw (on a blank) then typed text
    assert lines(w)[0] == "#xx"
    esc(w)
    keys(w, "yyp")
    assert lines(w) == ["#xx", "#xx", "#second"]
    keys(w, "ddu")
    assert lines(w) == ["#xx", "#xx", "#second"]


def test_ci_paren_in_the_real_editor():
    w = make("# f(a, g(b))")
    esc(w)
    goto(w, 0, 4)
    keys(w, "ci(")
    keys(w, "z")
    assert lines(w) == ["# f(z)"]


# ---- delete / undo / open ---------------------------------------------------------------------------

def test_dd_removes_line_and_curve_u_restores():
    w = make("y = x", "y = 2x", "y = 3x")
    assert len(w.drawn) == 3
    esc(w)
    goto(w, 1)
    keys(w, "dd")
    assert lines(w) == ["y = x", "y = 3x"]
    w.refresh()
    assert len(w.drawn) == 2 and len(w.items) == 2           # the deleted line's plot item is gone
    keys(w, "u")
    assert lines(w) == ["y = x", "y = 2x", "y = 3x"]
    w.refresh()
    assert len(w.drawn) == 3
    ctrl_r(w)
    assert lines(w) == ["y = x", "y = 3x"]


def test_dd_on_first_last_and_only_line():
    w = make("a = 1", "y = a x", "y = 2x")
    c1, c2 = colors(w)[1], colors(w)[2]
    esc(w)
    keys(w, "dd")
    assert lines(w) == ["y = a x", "y = 2x"] and colors(w) == [c1, c2]
    goto(w, 1)
    keys(w, "dd")
    assert lines(w) == ["y = a x"] and colors(w) == [c1]
    keys(w, "dd")
    assert lines(w) == [""]
    keys(w, "dd")
    assert lines(w) == [""]
    keys(w, "u")
    assert lines(w) == ["y = a x"] or lines(w) == [""]       # no crash, state stays consistent
    w.refresh()


def test_o_creates_line_and_enters_insert_mode():
    w = make("y = x")
    esc(w)
    keys(w, "o")
    assert lines(w) == ["y = x", ""] and w.editor.vim.mode == "insert"
    keys(w, "y = 2x")
    w.refresh()
    assert lines(w) == ["y = x", "y = 2x"] and len(w.drawn) == 2
    esc(w)
    keys(w, "O")
    assert lines(w) == ["y = x", "", "y = 2x"] and w.editor.qdoc.cursor() == (1, 0)


# ---- colours / visibility follow lines ----------------------------------------------------------------

def test_color_stays_with_line_when_line_inserted_above():
    w = make("y = x", "y = 2x", "y = 3x")
    before = colors(w)
    uids = [d.uid for d in datas(w)]
    assert len(set(before)) == 3
    esc(w)
    goto(w, 1)
    keys(w, "O")                                              # new line above "y = 2x"
    esc(w)
    after = datas(w)
    assert [d.color for d in after][0] == before[0]
    assert [d.color for d in after][2:] == before[1:]
    assert [d.uid for d in after][2:] == uids[1:]
    assert after[1].color not in before[:1]                    # the new line has its own colour
    keys(w, "ggkk") if False else None
    goto(w, 0)
    keys(w, "O")                                               # above the very first line
    esc(w)
    after2 = datas(w)
    assert [d.color for d in after2][1] == before[0]
    assert [d.uid for d in after2][1] == uids[0]
    assert [d.color for d in after2][3:] == before[1:]


def test_visibility_stays_with_line():
    w = make("y = x", "y = 2x", "y = 3x")
    assert w.editor.toggle_line(1)                            # hide the middle curve
    esc(w)
    goto(w, 0)
    keys(w, "O")
    assert [d.visible for d in datas(w)] == [True, True, False, True]
    keys(w, "u")                                              # undo may drop data; must not crash
    esc(w)
    w.refresh()


def test_enter_at_line_start_pushes_line_down_with_its_colour():
    w = make("y = x", "y = 2x")
    before = colors(w)
    goto(w, 1, 0)
    enter(w)
    assert lines(w) == ["y = x", "", "y = 2x"]
    assert colors(w)[2] == before[1] and colors(w)[0] == before[0]
    assert w.editor.qdoc.cursor() == (2, 0)


def test_enter_mid_line_and_at_end():
    w = make("y = x")
    goto(w, 0, 5)
    enter(w)
    assert lines(w) == ["y = x", ""] and colors(w)[0] != ""
    c0 = colors(w)[0]
    keys(w, "y = 2x")
    w.refresh()
    assert colors(w)[0] == c0 and colors(w)[1] != c0


def test_yank_paste_keeps_the_line_colour():
    w = make("y = x", "y = 2x")
    before = colors(w)
    esc(w)
    keys(w, "yyp")
    assert lines(w) == ["y = x", "y = x", "y = 2x"]
    assert colors(w) == [before[0], before[0], before[1]]
    assert len({d.uid for d in datas(w)}) == 3


def test_dd_then_p_moves_a_line_with_its_colour_and_visibility():
    w = make("y = x", "y = 2x", "y = 3x")
    before = colors(w)
    datas(w)[0].visible = False
    esc(w)
    keys(w, "dd")                                              # cut the first line
    assert lines(w) == ["y = 2x", "y = 3x"]
    keys(w, "jp")                                              # paste it below the last line
    assert lines(w) == ["y = 2x", "y = 3x", "y = x"]
    assert colors(w) == [before[1], before[2], before[0]]
    assert datas(w)[2].visible is False                        # hidden state travels too
    keys(w, "kkP")                                             # paste above the first line
    assert lines(w) == ["y = x", "y = 2x", "y = 3x", "y = x"]
    assert colors(w)[0] == before[0] and datas(w)[0].visible is False


def test_charwise_yank_does_not_carry_a_colour():
    w = make("y = x + 1", "y = 2x")
    before = colors(w)
    esc(w)
    keys(w, "yy")                                              # linewise: stores colour
    keys(w, "jdw")                                             # charwise delete replaces the register
    assert w.editor.vim.register_meta is None
    keys(w, "p")
    assert colors(w)[1] == before[1]


def test_gutter_toggle_hides_and_shows_curve():
    w = make("y = x", "y = 2x")
    uid = datas(w)[0].uid
    assert uid in w.drawn
    assert w.editor.toggle_line(0)
    assert uid not in w.drawn and not w.items[uid].isVisible()
    assert w.hover_at(2.0, 2.0) is None or w.hover_at(2.0, 2.0)[0] == 1
    assert w.editor.toggle_line(0)
    assert uid in w.drawn


def test_gutter_click_toggles_and_non_plotting_lines_do_nothing():
    w = make("y = x", "a = 2", "2+2", "", "# note", "y = sin(")
    ed = w.editor
    for row in range(6):
        b = ed.document().findBlockByNumber(row)
        y = ed.blockBoundingGeometry(b).translated(ed.contentOffset()).center().y()
        ed.gutter_click(y)
    ds = datas(w)
    assert ds[0].visible is False                              # clicked: toggled
    assert all(d.visible for d in ds[1:])                      # others untouched
    assert [d.plottable for d in ds] == [True, False, False, False, False, False]


# ---- errors, comments, results ----------------------------------------------------------------------------

def test_error_line_is_red_valid_lines_are_light():
    w = make("y = x", "y = sin(", "# note", "y = x # trailing")
    assert datas(w)[1].error and not datas(w)[0].error
    assert set(line_colors(w, 1)) == {ui.ERROR}                 # text and the underlined unmatched paren
    assert line_colors(w, 0) == [ui.TEXT]
    assert line_colors(w, 2) == [ui.COMMENT.lower()]
    assert line_colors(w, 3) == [ui.TEXT, ui.COMMENT.lower()]          # expression light, comment green
    assert not datas(w)[2].error and not datas(w)[2].plottable
    assert len(w.drawn) == 2                                   # only the two valid curves
    # error text is a tooltip, not part of the document
    assert lines(w) == ["y = x", "y = sin(", "# note", "y = x # trailing"]


def char_colors(w, row):
    b = w.editor.document().findBlockByNumber(row)
    out = [None] * len(b.text())
    for r in b.layout().formats():
        for k in range(r.start, r.start + r.length):
            out[k] = r.format.foreground().color().name()
    return out


def test_rainbow_parentheses_by_depth():
    R = [c.lower() for c in ui.RAINBOW]
    assert R == [c.lower() for c in ui.PALETTE[::-1]]
    assert R[:3] == ["#bd93f9", "#8be9fd", "#50fa7b"]
    w = make("sin(cos(x)+(1))")
    assert not datas(w)[0].error
    cc = char_colors(w, 0)
    T = ui.TEXT
    #        s  i  n  (  c  o  s  (  x  )  +  (  1  )  )
    assert cc == [T, T, T, R[0], T, T, T, R[1], T, R[1], T, R[1], T, R[1], R[0]]
    w = make("((((((((x))))))))")                              # depth 8: the colours cycle
    cc = char_colors(w, 0)
    assert cc[:8] == [R[0], R[1], R[2], R[3], R[4], R[5], R[0], R[1]]
    assert cc[8] == ui.TEXT
    assert cc[9:] == [R[1], R[0], R[5], R[4], R[3], R[2], R[1], R[0]]


def test_rainbow_ignores_comment_parens_and_marks_unmatched_red():
    w = make("y = (x) # (note)")
    cc = char_colors(w, 0)
    R0 = ui.RAINBOW[0].lower()
    assert cc[4] == R0 and cc[6] == R0
    assert set(cc[8:]) == {ui.COMMENT.lower()}                         # comment parens stay comment-coloured
    w = make("y = (x + 1")
    cc = char_colors(w, 0)
    assert cc[4] == ui.ERROR and datas(w)[0].error
    w = make("y = x)")
    assert char_colors(w, 0)[5] == ui.ERROR
    assert ui.paren_colors("(a))") == {0: ui.RAINBOW[0], 2: ui.RAINBOW[0], 3: ui.ERROR}
    assert ui.paren_colors("a # (") == {"a # (".index("("): ui.ERROR}   # the helper itself sees the raw text


def test_error_line_keeps_rainbow_parens_and_red_rest():
    w = make("y = (x + )")
    assert datas(w)[0].error
    cc = char_colors(w, 0)
    R0 = ui.RAINBOW[0].lower()
    assert cc[4] == R0 and cc[9] == R0
    assert all(c == ui.ERROR for k, c in enumerate(cc) if k not in (4, 9))


def test_comment_with_error_part_is_red_then_grey():
    w = make("y = sin( # oops")
    assert line_colors(w, 0)[0] == ui.ERROR and set(line_colors(w, 0)) == {ui.ERROR, ui.COMMENT.lower()}


def test_line_turns_red_and_back_when_edited():
    w = make("y = x")
    goto(w, 0, 5)
    keys(w, "+")
    w.refresh()
    assert line_colors(w, 0) == [ui.ERROR]
    QTest.keyClick(w.editor, Qt.Key_Backspace)
    w.refresh()
    assert line_colors(w, 0) == [ui.TEXT]


def test_calculator_result_is_shown_not_in_text():
    w = make("2^10/3", "a = 2", "b = a*2")
    ds = datas(w)
    assert ds[0].msg == "341.3333333" and ds[1].msg == "" and ds[2].msg == "4"
    assert lines(w)[0] == "2^10/3"                             # not editable text


def test_point_vline_and_curve_hover():
    w = make("y = x^2", "(1, 2)", "x = 3")
    hit = w.hover_at(2.0, 4.1)
    assert hit is not None and hit[0] == 0
    assert w.label.isVisible() and w.label.toPlainText().startswith("(")
    hit = w.hover_at(1.0, 2.05)
    assert hit[0] == 1 and w.label.toPlainText() == "(1, 2)"
    hit = w.hover_at(3.04, -2.0)
    assert hit[0] == 2 and hit[2] == pytest.approx(-2.0)
    assert w.hover_at(-8.0, 6.0) is None and not w.dot.isVisible()


def test_vertical_line_follows_slider_and_no_auto_slider_for_x():
    w = make("x = a", "a = 2")
    d0 = datas(w)[0]
    assert list(w.drawn[d0.uid][0]) == [2.0, 2.0]
    w.slider_rows["a"].slider.setValue(750)                    # a = 5
    assert lines(w) == ["x = a", "a = 5"]
    assert list(w.drawn[d0.uid][0]) == [5.0, 5.0]


# ---- sliders ------------------------------------------------------------------------------------------------------

def test_no_slider_created_while_typing_but_created_on_enter():
    w = make()
    keys(w, "y = a*x")
    wait(250)
    assert lines(w) == ["y = a*x"] and not w.slider_rows       # still typing: no slider line
    assert datas(w)[0].error and "undefined" in datas(w)[0].error
    enter(w)
    assert lines(w) == ["a = 1", "y = a*x", ""] and list(w.slider_rows) == ["a"]
    assert w.slider_area.isVisibleTo(w)
    assert w.parsed[1].kind == "curve" and not datas(w)[1].error


def test_slider_created_when_leaving_insert_mode():
    w = make()
    keys(w, "y = a*x")
    esc(w)
    assert lines(w) == ["a = 1", "y = a*x"] and list(w.slider_rows) == ["a"]
    assert w.editor.qdoc.cursor()[0] == 1                      # cursor stays on the line being edited


def test_slider_drag_updates_text_and_curve_and_is_one_undo_step():
    w = make()
    keys(w, "y = a*x")
    enter(w)
    esc(w)
    d = datas(w)[1]
    sr = w.slider_rows["a"]
    for v in (550, 600, 650, 700, 750):                        # one drag: five moves
        sr.slider.setValue(v)
    assert lines(w)[0] == "a = 5"
    assert curve_at(w, 1, 2.0) == pytest.approx(10.0, abs=0.1)
    assert datas(w)[1].uid == d.uid and datas(w)[1].color == d.color    # drag does not touch other lines
    keys(w, "u")                                               # a single undo restores the pre-drag text
    assert lines(w)[0] == "a = 1"
    w.refresh()
    assert curve_at(w, 1, 2.0) == pytest.approx(2.0, abs=0.1)
    assert w.slider_rows["a"].value() == pytest.approx(1.0, abs=0.05)


def test_slider_keeps_trailing_comment():
    w = make("a = 2 # speed", "y = a x")
    w.slider_rows["a"].slider.setValue(750)
    assert lines(w)[0] == "a = 5 # speed"


def test_slider_row_removed_when_variable_line_deleted_and_range_remembered():
    w = make("a = 2", "y = a x")
    sr = w.slider_rows["a"]
    sr.lo.setText("0")
    sr.hi.setText("100")
    w._on_range(sr)
    esc(w)
    goto(w, 0)
    keys(w, "dd")
    w.refresh()
    assert not w.slider_rows
    keys(w, "u")
    w.refresh()
    assert "a" in w.slider_rows and w.slider_rows["a"].slider_range() == (0.0, 100.0)


def test_editing_text_moves_slider():
    w = make("a = 2")
    goto(w, 0, 5)
    keys(w, "5")                                               # "a = 25"
    w.refresh()
    sr = w.slider_rows["a"]
    assert sr.value() == pytest.approx(25, abs=0.1) and sr.slider_range()[1] >= 25


def test_slider_panel_scrolls_for_many_variables():
    w = make(*[f"{c} = {i}" for i, c in enumerate("abcdfghijk")])
    assert len(w.slider_rows) == 10 and w.slider_area.height() <= 170


# ---- view / sampling (unchanged behaviour) -------------------------------------------------------------------------------------

def _pan(w, dx=0.0, dy=0.0):
    (x0, x1), (y0, y1) = w.vb.viewRange()
    w.vb.setRange(xRange=(x0 + dx, x1 + dx), yRange=(y0 + dy, y1 + dy), padding=0)
    wait(100)                                                  # let the throttle timer fire


def test_small_pan_inside_padding_does_not_resample():
    w = make("y = sin(x)", "x = -3")
    before = w.drawn[datas(w)[0].uid][0].copy()
    _pan(w, dx=5.0)
    assert np.array_equal(w.drawn[datas(w)[0].uid][0], before)
    _pan(w, dy=3.0)
    assert np.array_equal(w.drawn[datas(w)[0].uid][0], before)


def test_pan_leaving_padding_resamples_and_zoom_covers_padded_range():
    w = make("y = sin(x)")
    uid = datas(w)[0].uid
    xs = w.drawn[uid][0]
    assert xs.min() <= -30 + 1e-9 and xs.max() >= 30 - 1e-9
    before = xs.copy()
    _pan(w, dx=25.0)
    assert not np.array_equal(w.drawn[uid][0], before)
    w.vb.setRange(xRange=(-5, 5), yRange=(-3.5, 3.5), padding=0)
    wait(100)
    xs = w.drawn[uid][0]
    assert xs.min() == pytest.approx(-15) and xs.max() == pytest.approx(15)


def test_asymptotes_in_window():
    w = make("tan(x)")
    assert np.isnan(w.drawn[datas(w)[0].uid][1]).any()


# ---- robustness ----------------------------------------------------------------------------------------------------------------------

def _invariants(w):
    w.refresh()
    ds = datas(w)
    assert len(ds) == w.editor.document().blockCount() == len(w.parsed)
    assert len({d.uid for d in ds}) == len(ds)
    assert set(w.items) <= {d.uid for d in ds} and set(w.drawn) <= {d.uid for d in ds}
    for d, r in zip(ds, w.parsed):
        assert d.kind == r.kind
    c = w.editor.textCursor()
    assert 0 <= c.blockNumber() < len(ds)
    if w.editor.vim.mode == "normal" and c.block().text():
        assert c.positionInBlock() < len(c.block().text())


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_random_keys_never_break_invariants(seed):
    rnd = random.Random(seed)
    w = make("y = x", "a = 2", "f(x) = x^2", "# note", "(1, f(1))")
    normal = list("hjklwbe0$iaIAoOxdDcCyYpPu") + ["dd", "cc", "yy", "dw", "cw", "diw", "ciw", "daw", "caw",
                                                  "di(", "ci(", "di)", "dq", "dix"]
    text = list("ab x(y)+1=#2*")
    for _ in range(250):
        if w.editor.vim.mode == "normal":
            pick = rnd.choice(normal + ["<Esc>", "<C-r>", "<C-r>", "u"])
            if pick == "<Esc>":
                esc(w)
            elif pick == "<C-r>":
                ctrl_r(w)
            else:
                keys(w, pick)
        else:
            pick = rnd.random()
            if pick < 0.12:
                esc(w)
            elif pick < 0.22:
                enter(w)
            elif pick < 0.27:
                QTest.keyClick(w.editor, Qt.Key_Backspace)
            else:
                keys(w, rnd.choice(text))
        _invariants(w)


def test_idle_editor_does_not_keep_refreshing():
    w = make("y = sin(x)", "# note")
    count = []
    orig = w.redraw
    w.redraw = lambda: (count.append(1), orig())[1]
    wait(400)
    assert count == []                                         # re-highlighting must not retrigger evaluation


def test_palette_is_dracula_in_order_and_cycles():
    assert [c.lower() for c in ui.PALETTE] == ["#ff5555", "#ffb86c", "#f1fa8c", "#50fa7b", "#8be9fd", "#bd93f9"]
    w = make(*["y = x"] * 7)
    assert colors(w)[:6] == ui.PALETTE and colors(w)[6] == ui.PALETTE[0]
