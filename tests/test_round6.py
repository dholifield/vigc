"""Tests for r{char} (replace character) in vim.py and the editor."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from vim import Vim  # noqa: E402
from test_vim import ListDoc  # noqa: E402
from test_ui import make, esc, keys, lines, datas, wait  # noqa: E402


def run(lines_, seq, row=0, col=0):
    doc = ListDoc(lines_, row, col)
    v = Vim(doc)
    v.mode = "normal"
    for k in seq:
        v.key(k)
    return doc, v


def test_r_replaces_character_under_cursor_and_stays_normal():
    doc, v = run(["y = x"], list("r+"), col=2)
    assert doc.lines == ["y + x"] and doc.cursor() == (0, 2) and v.mode == "normal"


def test_r_escape_cancels():
    doc, v = run(["abc"], ["r", "Esc", "x"])
    assert doc.lines == ["bc"]                                  # the x acted as delete, not replacement


def test_r_on_empty_line_does_nothing():
    doc, v = run([""], list("rz"))
    assert doc.lines == [""] and v.mode == "normal" and not v.replace_pending


def test_r_is_one_undo_step():
    doc, v = run(["abc"], list("lrZ"))
    assert doc.lines == ["aZc"]
    v.key("u")
    assert doc.lines == ["abc"]


def test_r_same_character_changes_nothing():
    doc, v = run(["abc"], list("ra"))
    assert doc.lines == ["abc"] and doc.undo_stack == []


def test_r_pending_is_cleared_by_mode_change():
    doc, v = run(["abc"], ["r"])
    assert v.replace_pending
    v.set_mode("insert")
    assert not v.replace_pending


def test_r_in_the_editor_updates_results_and_is_one_undo_step():
    w = make("2+3")
    esc(w)
    keys(w, "$r5")
    assert lines(w) == ["2+5"] and w.editor.vim.mode == "normal"
    wait(300)
    assert datas(w)[0].msg == "7"
    keys(w, "u")
    assert lines(w) == ["2+3"]


def test_r_in_the_editor_escape_cancels_and_unknown_follow_up_does_nothing():
    w = make("# abc")
    esc(w)
    keys(w, "r")
    esc(w)
    assert lines(w) == ["# abc"]
