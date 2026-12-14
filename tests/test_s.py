"""vim 's': substitute the character under the cursor and enter INSERT."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_vim import run  # noqa: E402
from test_ui import make, esc, keys, lines  # noqa: E402


def test_s_deletes_char_and_enters_insert():
    doc, v = run(["abcd"], "ls")
    assert doc.lines == ["acd"] and v.mode == "insert" and (doc.row, doc.col) == (0, 1)


def test_s_on_last_char_and_single_char_line():
    doc, v = run(["abc"], "$s")
    assert doc.lines == ["ab"] and v.mode == "insert" and doc.col == 2
    doc, v = run(["a"], "s")
    assert doc.lines == [""] and v.mode == "insert" and doc.col == 0


def test_s_on_empty_line_just_enters_insert():
    doc, v = run([""], "s")
    assert doc.lines == [""] and v.mode == "insert" and doc.undo_stack == []


def test_s_yanks_the_deleted_char_like_x():
    doc, v = run(["abc"], "s<Esc>p")
    assert doc.lines == ["bac"] and v.register == ("a", False)


def test_s_undo_grouping_matches_cl():
    for cmd in ("s", "x", "cw"):
        doc, v = run(["abc"], cmd)
        assert len(doc.undo_stack) == 1, cmd
    doc, _ = run(["abc"], "s<Esc>u")
    assert doc.lines == ["abc"]


def test_s_in_the_editor_types_and_commits_and_undo_matches_cw():
    def undo_trace(cmd):
        w = make("y = x")
        esc(w)
        keys(w, "0" + cmd)
        assert w.editor.vim.mode == "insert"
        keys(w, "ab")
        esc(w)
        out = [lines(w)]
        for _ in range(3):
            keys(w, "u")
            out.append(lines(w))
        return out
    s = undo_trace("s")
    assert s[0] == ["ab = x"]
    assert s == undo_trace("cw")                           # same undo steps as cw
    assert s[1] == [" = x"] and s[2] == ["y = x"]
