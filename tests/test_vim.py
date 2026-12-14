"""Unit tests for vim.py (no Qt)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vim import (Vim, motion_b, motion_e, motion_w, obj_aw, obj_iw, obj_paren)


class ListDoc:
    """Minimal in-memory Doc with an undo stack (one step per begin/end pair)."""

    def __init__(self, lines, row=0, col=0):
        self.lines = list(lines)
        self.row, self.col = row, col
        self.undo_stack, self.redo_stack = [], []
        self._depth, self._pre = 0, None

    def line_count(self): return len(self.lines)
    def line(self, row): return self.lines[row]
    def cursor(self): return self.row, self.col
    def set_cursor(self, row, col): self.row, self.col = row, col

    def replace(self, row, c0, c1, text):
        self.lines[row] = self.lines[row][:c0] + text + self.lines[row][c1:]

    def insert_line(self, row, text): self.lines.insert(row, text)

    def delete_lines(self, r0, r1):
        del self.lines[r0:r1 + 1]
        assert self.lines, "delete_lines must never be asked to remove every line"

    def begin(self):
        if self._depth == 0:
            self._pre = (list(self.lines), (self.row, self.col))
        self._depth += 1

    def end(self):
        self._depth -= 1
        if self._depth == 0 and self._pre[0] != self.lines:
            self.undo_stack.append(self._pre)
            self.redo_stack.clear()

    def undo(self):
        if self.undo_stack:
            self.redo_stack.append((list(self.lines), (self.row, self.col)))
            self.lines, (self.row, self.col) = self.undo_stack.pop()

    def redo(self):
        if self.redo_stack:
            self.undo_stack.append((list(self.lines), (self.row, self.col)))
            self.lines, (self.row, self.col) = self.redo_stack.pop()


def run(lines, keys, row=0, col=0, mode="normal"):
    """Run a key sequence; special keys are written as <Esc> / <C-r>."""
    doc = ListDoc(lines, row, col)
    v = Vim(doc)
    v.mode = mode
    toks, i = [], 0
    while i < len(keys):
        if keys[i] == "<" and ">" in keys[i:] and keys[i + 1:i + 4] in ("Esc", "C-r"):
            j = keys.index(">", i)
            toks.append(keys[i + 1:j])
            i = j + 1
        else:
            toks.append(keys[i])
            i += 1
    for t in toks:
        v.key(t)
    return doc, v


# ---- word motions ---------------------------------------------------------------------

@pytest.mark.parametrize("line, col, w, b, e", [
    ("foo bar", 0, 4, 0, 2),
    ("foo bar", 2, 4, 0, 6),      # e from the end of a word jumps to the next word end
    ("foo bar", 4, 7, 0, 6),      # w past the last word -> len (callers clamp)
    ("foo bar", 6, 7, 4, 6),
    ("a+b", 0, 1, 0, 1),
    ("a+b", 1, 2, 0, 2),
    ("sin(x)", 0, 3, 0, 2),
    ("  x", 0, 2, 0, 2),
    ("x_1 y", 0, 4, 0, 2),        # underscore and digits are word characters
    ("", 0, 0, 0, 0),
])
def test_word_motions(line, col, w, b, e):
    assert motion_w(line, col) == w
    assert motion_b(line, col) == b
    assert motion_e(line, col) == e


def test_b_goes_to_start_of_previous_word_from_blank_and_symbol_runs():
    assert motion_b("foo  bar", 5) == 0
    assert motion_b("foo  bar", 6) == 5
    assert motion_b("a+++b", 4) == 1       # a run of symbols is one word
    assert motion_b("  foo", 2) == 0


# ---- text objects ----------------------------------------------------------------------------

def test_iw():
    assert obj_iw("foo bar", 1) == (0, 3)
    assert obj_iw("foo bar", 3) == (3, 4)          # on the blank
    assert obj_iw("a+*b", 2) == (1, 3)             # symbol run
    assert obj_iw("", 0) is None
    assert obj_iw("foo", 99) == (0, 3)             # cursor past the end is clamped


def test_aw():
    assert obj_aw("foo bar baz", 4) == (4, 8)      # trailing blanks included
    assert obj_aw("foo bar", 4) == (3, 7)          # last word: leading blanks instead
    assert obj_aw("foo", 1) == (0, 3)
    assert obj_aw("foo   bar", 4) == (3, 9)        # on blanks: blanks + next word
    assert obj_aw("", 0) is None


def test_paren_object():
    assert obj_paren("f(a, b)", 3) == (2, 6)
    assert obj_paren("f(a, b)", 1) == (2, 6)       # on the opening paren
    assert obj_paren("f(a, b)", 6) == (2, 6)       # on the closing paren
    assert obj_paren("f(g(x)+1)", 4) == (4, 5)     # innermost
    assert obj_paren("f(g(x)+1)", 7) == (2, 8)     # after the inner pair -> outer
    assert obj_paren("f(g(x)+1)", 5) == (4, 5)     # on the inner ')'
    assert obj_paren("no parens", 3) is None
    assert obj_paren("(a) b", 4) is None           # outside any pair
    assert obj_paren("(a", 1) is None              # unbalanced
    assert obj_paren("a)", 0) is None
    assert obj_paren("()", 0) == (1, 1)            # empty pair
    assert obj_paren("", 0) is None


# ---- cursor movement ---------------------------------------------------------------------------

def test_hl_clamped_in_normal_mode():
    doc, _ = run(["abc"], "lllll")
    assert doc.cursor() == (0, 2)
    doc, _ = run(["abc"], "hhh", col=1)
    assert doc.cursor() == (0, 0)


def test_jk_clamp_column_to_line():
    doc, _ = run(["abcdef", "ab", "abcdef"], "j", col=5)
    assert doc.cursor() == (1, 1)
    doc, _ = run(["abcdef", "ab"], "jjj")
    assert doc.cursor() == (1, 0)
    doc, _ = run(["a", "b"], "kkk", row=1)
    assert doc.cursor() == (0, 0)


def test_zero_dollar_w_b_e_cursor():
    doc, _ = run(["foo bar"], "$")
    assert doc.cursor() == (0, 6)
    doc, _ = run(["foo bar"], "$0")
    assert doc.cursor() == (0, 0)
    doc, _ = run(["foo bar baz"], "ww")
    assert doc.cursor() == (0, 8)
    doc, _ = run(["foo bar"], "ww")                # no further word: stays on the last character
    assert doc.cursor() == (0, 6)
    doc, _ = run(["foo bar"], "$b")
    assert doc.cursor() == (0, 4)
    doc, _ = run(["foo bar"], "e")
    assert doc.cursor() == (0, 2)


def test_motions_on_empty_line():
    doc, _ = run([""], "hlwbe$0jk")
    assert doc.cursor() == (0, 0) and doc.lines == [""]


# ---- insert / append / open ---------------------------------------------------------------------------

def test_i_a_I_A_set_insert_mode_and_position():
    doc, v = run(["  foo"], "i", col=3)
    assert v.mode == "insert" and doc.cursor() == (0, 3)
    doc, v = run(["  foo"], "a", col=3)
    assert v.mode == "insert" and doc.cursor() == (0, 4)
    doc, v = run(["  foo"], "I", col=4)
    assert doc.cursor() == (0, 2) and v.mode == "insert"
    doc, v = run(["  foo"], "A")
    assert doc.cursor() == (0, 5) and v.mode == "insert"
    doc, v = run([""], "a")
    assert doc.cursor() == (0, 0)


def test_o_and_O():
    doc, v = run(["a", "b"], "o")
    assert doc.lines == ["a", "", "b"] and doc.cursor() == (1, 0) and v.mode == "insert"
    doc, v = run(["a", "b"], "O", row=1)
    assert doc.lines == ["a", "", "b"] and doc.cursor() == (1, 0) and v.mode == "insert"
    doc, v = run(["a"], "O")
    assert doc.lines == ["", "a"] and doc.cursor() == (0, 0)
    doc, v = run(["a"], "o")
    assert doc.lines == ["a", ""] and doc.cursor() == (1, 0)


def test_esc_leaves_insert_moves_left_and_commits():
    commits = []
    doc = ListDoc(["abc"], 0, 2)
    v = Vim(doc, on_commit=lambda: commits.append(1))
    assert v.mode == "insert"
    assert v.key("x") is False                      # insert mode: the host inserts the text
    assert v.key("Esc") is True
    assert v.mode == "normal" and doc.cursor() == (0, 1) and commits == [1]
    v.key("i")
    doc.set_cursor(0, 0)
    v.key("Esc")
    assert doc.cursor() == (0, 0)


def test_mode_callback():
    modes = []
    v = Vim(ListDoc(["a"]), on_mode=modes.append)
    v.key("Esc")
    v.key("i")
    v.key("Esc")
    assert modes == ["normal", "insert", "normal"]


# ---- deleting -----------------------------------------------------------------------------------------

def test_x():
    doc, v = run(["abc"], "x", col=1)
    assert doc.lines == ["ac"] and v.register == ("b", False)
    doc, _ = run(["abc"], "x", col=2)                # last char: cursor moves left
    assert doc.lines == ["ab"] and doc.cursor() == (0, 1)
    doc, v = run([""], "x")                          # empty line: nothing happens
    assert doc.lines == [""] and v.register == ("", False)


def test_dd():
    doc, v = run(["a", "b", "c"], "dd", row=1)
    assert doc.lines == ["a", "c"] and doc.cursor() == (1, 0) and v.register == ("b", True)
    doc, _ = run(["a", "b", "c"], "dd", row=2)       # last line: cursor goes up
    assert doc.lines == ["a", "b"] and doc.cursor() == (1, 0)
    doc, _ = run(["only"], "dd")                     # only line: leave one empty line
    assert doc.lines == [""] and doc.cursor() == (0, 0)
    doc, _ = run(["a", "b"], "dd")
    assert doc.lines == ["b"]
    doc, _ = run(["  indented", "x"], "dd")
    assert doc.lines == ["x"]


def test_D_and_C():
    doc, v = run(["foo bar"], "D", col=3)
    assert doc.lines == ["foo"] and doc.cursor() == (0, 2) and v.register == (" bar", False)
    doc, v = run(["foo bar"], "C", col=3)
    assert doc.lines == ["foo"] and v.mode == "insert" and doc.cursor() == (0, 3)
    doc, v = run([""], "D")
    assert doc.lines == [""] and v.mode == "normal"
    doc, v = run([""], "C")
    assert v.mode == "insert"


def test_cc():
    doc, v = run(["foo", "bar"], "cc")
    assert doc.lines == ["", "bar"] and v.mode == "insert" and v.register == ("foo", True)


def test_dw_cw():
    doc, _ = run(["foo bar baz"], "dw", col=4)
    assert doc.lines == ["foo baz"]
    doc, _ = run(["foo bar"], "dw", col=4)           # last word: to the end of the line
    assert doc.lines == ["foo "] and doc.cursor() == (0, 3)
    doc, v = run(["foo bar baz"], "cw", col=4)       # cw does not eat the following blank
    assert doc.lines == ["foo  baz"] and v.mode == "insert" and doc.cursor() == (0, 4)
    doc, v = run(["foo bar"], "cw", col=6)           # on the last character of a word
    assert doc.lines == ["foo ba"] and v.mode == "insert"
    doc, _ = run(["a+b"], "dw")
    assert doc.lines == ["+b"]
    doc, _ = run([""], "dw")
    assert doc.lines == [""]
    doc, v = run([""], "cw")
    assert v.mode == "insert"


def test_diw_ciw_daw_caw():
    doc, v = run(["foo bar baz"], "diw", col=5)
    assert doc.lines == ["foo  baz"] and v.register == ("bar", False)
    doc, v = run(["foo bar baz"], "ciw", col=5)
    assert doc.lines == ["foo  baz"] and v.mode == "insert" and doc.cursor() == (0, 4)
    doc, _ = run(["foo bar baz"], "daw", col=5)
    assert doc.lines == ["foo baz"]
    doc, v = run(["foo bar baz"], "caw", col=5)
    assert doc.lines == ["foo baz"] and v.mode == "insert"
    doc, _ = run(["foo bar"], "daw", col=5)          # last word takes the blank before it
    assert doc.lines == ["foo"] and doc.cursor() == (0, 2)


def test_ciw_on_symbol():
    doc, v = run(["a+*b"], "ciw", col=1)
    assert doc.lines == ["ab"] and v.mode == "insert" and doc.cursor() == (0, 1)
    doc, _ = run(["x^2"], "diw", col=1)
    assert doc.lines == ["x2"]


def test_word_objects_on_empty_line():
    doc, v = run([""], "diw")
    assert doc.lines == [""] and v.mode == "normal"
    doc, v = run([""], "ciw")                        # like vim: ciw on an empty line starts inserting
    assert doc.lines == [""] and v.mode == "insert"
    doc, v = run([""], "daw")
    assert doc.lines == [""] and v.mode == "normal"


def test_di_paren_and_ci_paren():
    doc, v = run(["f(a, g(b))"], "di(", col=4)
    assert doc.lines == ["f()"] and v.register == ("a, g(b)", False)
    doc, v = run(["f(a, g(b))"], "ci(", col=7)         # innermost pair
    assert doc.lines == ["f(a, g())"] and v.mode == "insert" and doc.cursor() == (0, 7)
    doc, _ = run(["f(a, g(b))"], "di)", col=4)         # ')' is an alias
    assert doc.lines == ["f()"]
    doc, v = run(["f(a, g(b))"], "ci)", col=1)         # on '('
    assert doc.lines == ["f()"] and v.mode == "insert"


def test_paren_object_not_found_is_a_noop():
    doc, v = run(["no parens"], "di(", col=2)
    assert doc.lines == ["no parens"] and v.mode == "normal" and v.op is None
    doc, v = run(["no parens"], "ci(", col=2)
    assert doc.lines == ["no parens"] and v.mode == "normal"     # stays in normal mode
    doc, v = run(["(a) b"], "ci(", col=4)
    assert doc.lines == ["(a) b"] and v.mode == "normal"
    doc, v = run(["f()"], "ci(", col=1)                          # empty pair: insert between them
    assert doc.lines == ["f()"] and v.mode == "insert" and doc.cursor() == (0, 2)
    doc, v = run(["f()"], "di(", col=1)
    assert doc.lines == ["f()"]


# ---- yank / paste ----------------------------------------------------------------------------------------------

def test_yy_p_linewise():
    doc, v = run(["a", "b"], "yyp")
    assert doc.lines == ["a", "a", "b"] and doc.cursor() == (1, 0) and v.register == ("a", True)
    doc, _ = run(["a", "b"], "yyP", row=1)
    assert doc.lines == ["a", "b", "b"] is False or doc.lines == ["a", "b", "b"]
    doc, _ = run(["a", "b"], "ddp")
    assert doc.lines == ["b", "a"] and doc.cursor() == (1, 0)
    doc, _ = run(["a", "b"], "ddP")
    assert doc.lines == ["a", "b"] and doc.cursor() == (0, 0)
    doc, _ = run(["  x"], "yyp")
    assert doc.cursor() == (1, 2)                      # first non-blank


def test_yyP_pastes_above():
    doc, _ = run(["a", "b"], "yyP", row=1)             # yank 'b' and paste above it
    assert doc.lines == ["a", "b", "b"] and doc.cursor() == (1, 0)
    doc, _ = run(["a", "b"], "jyykP")
    assert doc.lines == ["b", "a", "b"] and doc.cursor() == (0, 0)


def test_charwise_paste():
    doc, _ = run(["abc"], "xp")
    assert doc.lines == ["bac"] and doc.cursor() == (0, 1)
    doc, _ = run(["abc"], "xP")
    assert doc.lines == ["abc"] and doc.cursor() == (0, 0)
    doc, _ = run(["abcd"], "$xp")                      # x on the last char, cursor on 'c'; p pastes after it
    assert doc.lines == ["abcd"] and doc.cursor() == (0, 3)
    doc, _ = run(["foo bar"], "yiwP", col=4)           # yank a word, paste before the cursor
    assert doc.lines == ["foo barbar"] and doc.cursor() == (0, 6)
    doc, _ = run([""], "p")                            # empty register: nothing
    assert doc.lines == [""]


def test_paste_charwise_into_empty_line():
    doc = ListDoc(["bc", ""], 1, 0)
    v = Vim(doc)
    v.mode = "normal"
    v.register = ("zz", False)
    v.key("p")
    assert doc.lines == ["bc", "zz"] and doc.cursor() == (1, 1)


def test_yank_does_not_modify_and_yw_yiw_yi_paren():
    doc, v = run(["foo bar"], "yw")
    assert doc.lines == ["foo bar"] and v.register == ("foo ", False)
    doc, v = run(["foo bar"], "yiw", col=5)
    assert v.register == ("bar", False) and doc.cursor() == (0, 4)
    doc, v = run(["f(a)"], "yi(", col=1)
    assert v.register == ("a", False)


# ---- undo / redo -----------------------------------------------------------------------------------------------------

def test_undo_redo_one_step_per_command():
    doc, _ = run(["a", "b", "c"], "ddu")
    assert doc.lines == ["a", "b", "c"]
    doc, _ = run(["a", "b", "c"], "ddu<C-r>")
    assert doc.lines == ["b", "c"]
    doc, _ = run(["foo bar"], "xxxu")
    assert doc.lines == ["o bar"]                       # three x's = three steps, one undone
    doc, _ = run(["foo bar"], "dwuu")                   # extra undo with an empty stack is harmless
    assert doc.lines == ["foo bar"]
    doc, _ = run(["a"], "o<Esc>u")
    assert doc.lines == ["a"]


def test_undo_clamps_cursor():
    doc, _ = run(["abc"], "xxuu")
    assert doc.lines == ["abc"] and doc.cursor()[1] <= 2


# ---- pending state, unknown keys ---------------------------------------------------------------------------------------------

def test_unknown_keys_never_insert_text():
    doc, v = run(["abc"], "qzQ1239;'\"[]{}<>~!@#%^&*-_=+/?|\\,.")
    assert doc.lines == ["abc"] and v.mode == "normal"


def test_esc_and_unknown_keys_clear_pending_operator():
    doc, v = run(["abc def"], "d<Esc>w")
    assert doc.lines == ["abc def"] and v.op is None and doc.cursor() == (0, 4)
    doc, v = run(["abc def"], "di<Esc>w")
    assert v.op is None and v.obj is None and doc.lines == ["abc def"]
    doc, v = run(["abc def"], "dq")                       # unknown second key cancels
    assert v.op is None and doc.lines == ["abc def"]
    doc, v = run(["abc def"], "dix")                     # unknown object cancels
    assert v.op is None and v.obj is None and doc.lines == ["abc def"]
    doc, v = run(["abc def"], "dax")
    assert v.op is None and v.obj is None and doc.lines == ["abc def"]


def test_insert_mode_returns_false_for_text_keys():
    doc = ListDoc(["abc"])
    v = Vim(doc)
    assert all(v.key(c) is False for c in "hello dd:wq") and doc.lines == ["abc"]


def test_vim_commands_are_single_undo_steps():
    doc, _ = run(["foo bar"], "ciw")
    assert len(doc.undo_stack) == 1
    doc, _ = run(["a", "b"], "ddp")
    assert len(doc.undo_stack) == 2
