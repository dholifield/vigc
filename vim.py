"""Vim-style modal editing for GraphCalc: pure text/cursor logic, no Qt.

The editor supplies a small "doc" object (see the Doc protocol below); Vim
turns key names into edits on it. Everything works on single lines: motions and
text objects never cross a line boundary (an expression is one line).

Key names: a single character ("h", "$", "("), "Esc" or "C-r".
"""
from __future__ import annotations

from typing import Callable, Protocol

__all__ = ["Vim", "Doc", "motion_w", "motion_b", "motion_e", "obj_iw", "obj_aw", "obj_paren"]


class Doc(Protocol):
    def line_count(self) -> int: ...
    def line(self, row: int) -> str: ...
    def cursor(self) -> tuple[int, int]: ...
    def set_cursor(self, row: int, col: int) -> None: ...
    def replace(self, row: int, c0: int, c1: int, text: str) -> None: ...   # replace line[c0:c1]
    def insert_line(self, row: int, text: str) -> None: ...                # new line at index row
    def delete_lines(self, r0: int, r1: int) -> None: ...                  # inclusive; never leaves 0 lines
    def begin(self) -> None: ...                                           # start of one undo step
    def end(self) -> None: ...
    def undo(self) -> None: ...
    def redo(self) -> None: ...


# --------------------------------------------------------------------------
# pure helpers: character classes, motions, text objects
# --------------------------------------------------------------------------

def char_class(c: str) -> int:
    """0 = blank, 1 = word character (letters, digits, _), 2 = other symbol."""
    if c in " \t":
        return 0
    return 1 if (c.isalnum() or c == "_") else 2


def first_nonblank(line: str) -> int:
    for i, c in enumerate(line):
        if c not in " \t":
            return i
    return max(len(line) - 1, 0)


def motion_w(line: str, col: int) -> int:
    """Start of the next word; len(line) if there is none (callers clamp)."""
    n = len(line)
    if col >= n:
        return n
    i, cls = col, char_class(line[col])
    if cls:
        while i < n and char_class(line[i]) == cls:
            i += 1
    while i < n and char_class(line[i]) == 0:
        i += 1
    return i


def motion_b(line: str, col: int) -> int:
    """Start of the previous word (0 if there is none)."""
    i = min(col, len(line))
    if i <= 0:
        return 0
    i -= 1
    while i > 0 and char_class(line[i]) == 0:
        i -= 1
    cls = char_class(line[i])
    if cls == 0:
        return 0
    while i > 0 and char_class(line[i - 1]) == cls:
        i -= 1
    return i


def motion_e(line: str, col: int) -> int:
    """End (last character) of the current or next word; stays put if there is none."""
    n = len(line)
    i = col + 1
    while i < n and char_class(line[i]) == 0:
        i += 1
    if i >= n:
        return max(min(col, n - 1), 0)
    cls = char_class(line[i])
    while i + 1 < n and char_class(line[i + 1]) == cls:
        i += 1
    return i


def _run(line: str, col: int) -> tuple[int, int]:
    """[start, end) of the run of same-class characters containing col."""
    n, cls = len(line), char_class(line[col])
    s = col
    while s > 0 and char_class(line[s - 1]) == cls:
        s -= 1
    e = col + 1
    while e < n and char_class(line[e]) == cls:
        e += 1
    return s, e


def obj_iw(line: str, col: int):
    """'inner word': the run under the cursor (word, symbols or blanks). None on an empty line."""
    if not line:
        return None
    return _run(line, min(col, len(line) - 1))


def obj_aw(line: str, col: int):
    """'a word': the word plus trailing blanks (or leading blanks if there are none)."""
    if not line:
        return None
    col = min(col, len(line) - 1)
    s, e = _run(line, col)
    n = len(line)
    if char_class(line[col]) == 0:                  # on blanks: blanks + the following word
        if e < n:
            e = _run(line, e)[1]
        return s, e
    e2 = e
    while e2 < n and char_class(line[e2]) == 0:
        e2 += 1
    if e2 > e:
        return s, e2
    while s > 0 and char_class(line[s - 1]) == 0:
        s -= 1
    return s, e


def obj_paren(line: str, col: int):
    """'inner parentheses': (start, end) of the text inside the innermost ( ) around col,
    or None. The cursor may be on either parenthesis."""
    if not line:
        return None
    col = min(col, len(line) - 1)
    if line[col] == "(":
        o = col
    else:
        o, depth = -1, 0
        for i in range(col - 1, -1, -1):
            if line[i] == ")":
                depth += 1
            elif line[i] == "(":
                if depth == 0:
                    o = i
                    break
                depth -= 1
        if o < 0:
            return None
    depth = 0
    for j in range(o + 1, len(line)):
        if line[j] == "(":
            depth += 1
        elif line[j] == ")":
            if depth == 0:
                return o + 1, j
            depth -= 1
    return None


# --------------------------------------------------------------------------
# the modal state machine
# --------------------------------------------------------------------------

class Vim:
    """Normal / insert mode. In insert mode only Esc is handled (key() returns False for
    everything else so the host editor inserts the text itself)."""

    def __init__(self, doc: Doc, on_commit: Callable[[], None] | None = None,
                 on_mode: Callable[[str], None] | None = None):
        self.doc = doc
        self.mode = "insert"
        self.op: str | None = None        # pending operator: 'd', 'c' or 'y'
        self.obj: str | None = None       # pending text-object prefix: 'i' or 'a'
        self.replace_pending = False      # 'r' pressed, waiting for the replacement character
        self.g_pending = False            # 'g' pressed, waiting for the second 'g' (gg)
        self.register: tuple[str, bool] = ("", False)    # (text, linewise)
        self.register_meta = None         # line colour/visibility stored with a linewise yank (host-defined)
        self.on_commit = on_commit
        self.on_mode = on_mode

    # ---- public ----------------------------------------------------------
    def key(self, k: str) -> bool:
        """Handle a key. Returns True if it was consumed."""
        if self.mode == "insert":
            if k == "Esc":
                self._leave_insert()
                return True
            return False
        self._normal(k)
        return True

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.op = self.obj = None
        self.replace_pending = False
        self.g_pending = False
        if self.on_mode:
            self.on_mode(mode)

    # ---- helpers ---------------------------------------------------------
    def _pos(self):
        row, col = self.doc.cursor()
        return row, col, self.doc.line(row)

    def _put_cursor(self, row: int, col: int, insert: bool = False) -> None:
        line = self.doc.line(row)
        hi = len(line) if insert else max(len(line) - 1, 0)
        self.doc.set_cursor(row, max(0, min(col, hi)))

    def _enter_insert(self, col: int | None = None) -> None:
        row, c, line = self._pos()
        self.set_mode("insert")                        # first: insert-mode cursors may sit past the last char
        self.doc.set_cursor(row, max(0, min(c if col is None else col, len(line))))

    def _leave_insert(self) -> None:
        row, col, _ = self._pos()
        self.set_mode("normal")
        self._put_cursor(row, col - 1)
        if self.on_commit:
            self.on_commit()

    def clamp_cursor(self) -> None:
        """Keep the normal-mode cursor on a character (call after undo, mouse clicks...)."""
        row, col, _ = self._pos()
        self._put_cursor(row, col)

    # ---- normal mode -------------------------------------------------------
    def _normal(self, k: str) -> None:
        if k == "Esc":
            self.op = self.obj = None
            self.replace_pending = False
            self.g_pending = False
            return
        if self.g_pending:
            self.g_pending = False
            if k == "g":
                self._put_cursor(0, self._pos()[1])
            return                                         # anything else cancels
        if self.replace_pending:
            self.replace_pending = False
            if len(k) == 1 and k.isprintable():
                self._replace_char(k)
            return                                         # anything else (e.g. C-r) cancels
        if self.op is not None:
            self._pending(k)
            return
        row, col, line = self._pos()
        n = len(line)
        count = self.doc.line_count()
        if k == "h":
            self._put_cursor(row, col - 1)
        elif k == "l":
            self._put_cursor(row, col + 1)
        elif k == "j":
            self._put_cursor(min(row + 1, count - 1), col)
        elif k == "k":
            self._put_cursor(max(row - 1, 0), col)
        elif k == "0":
            self._put_cursor(row, 0)
        elif k == "$":
            self._put_cursor(row, n - 1)
        elif k == "w":
            self._put_cursor(row, motion_w(line, col))
        elif k == "b":
            self._put_cursor(row, motion_b(line, col))
        elif k == "e":
            self._put_cursor(row, motion_e(line, col))
        elif k == "i":
            self._enter_insert(col)
        elif k == "a":
            self._enter_insert(col + 1 if n else 0)
        elif k == "I":
            self._enter_insert(first_nonblank(line) if line.strip() else 0)
        elif k == "A":
            self._enter_insert(n)
        elif k in ("o", "O"):
            at = row + 1 if k == "o" else row
            self.doc.begin()
            self.doc.insert_line(at, "")
            self.doc.end()
            self.set_mode("insert")
            self.doc.set_cursor(at, 0)
        elif k == "x":
            if n:
                self._delete(row, col, col + 1)
        elif k == "s":                               # substitute char: delete it and insert (like cl)
            self._change(row, col, col + 1 if n else col)
        elif k == "D":
            if n:
                self._delete(row, col, n)
        elif k == "C":
            self._change(row, col, n)
        elif k == "r":
            if n:
                self.replace_pending = True
        elif k == "g":
            self.g_pending = True
        elif k == "G":
            self._put_cursor(count - 1, col)
        elif k in ("d", "c", "y"):
            self.op = k
        elif k in ("p", "P"):
            self._paste(k == "p")
        elif k == "u":
            self.doc.undo()
            self.clamp_cursor()
        elif k == "C-r":
            self.doc.redo()
            self.clamp_cursor()
        # anything else is ignored (never inserts text)

    def _pending(self, k: str) -> None:
        """Second (or third) key of d / c / y commands."""
        op = self.op
        if self.obj is not None:                       # waiting for the object: w ( )
            prefix, self.obj, self.op = self.obj, None, None
            row, col, line = self._pos()
            rng = None
            if k == "w":
                rng = (obj_iw if prefix == "i" else obj_aw)(line, col)
            elif k in "()" and prefix == "i":
                rng = obj_paren(line, col)
            if rng is None and op == "c" and k == "w" and not line:
                rng = (0, 0)                           # like vim: ciw on an empty line starts inserting
            if rng is not None:
                self._operate(op, row, rng[0], rng[1])
            return
        if k in ("i", "a"):
            self.obj = k                               # keep the operator
            return
        self.op = None
        row, col, line = self._pos()
        if k == op:                                    # dd / cc / yy
            self._linewise(op, row, line)
        elif k == "w":
            if op == "c" and col < len(line) and char_class(line[col]):
                end = _run(line, col)[1]               # cw behaves like ce
            else:
                end = motion_w(line, col)
            self._operate(op, row, col, max(end, col))
        # any other key cancels the pending operator

    # ---- operators ----------------------------------------------------------
    def _operate(self, op: str, row: int, s: int, e: int) -> None:
        if op == "d":
            if e > s:
                self._delete(row, s, e)
        elif op == "c":
            self._change(row, s, e)
        else:                                          # y
            self.register = (self.doc.line(row)[s:e], False)
            self.register_meta = None
            self._put_cursor(row, s)

    def _replace_char(self, ch: str) -> None:
        """r{char}: replace the character under the cursor; cursor stays, mode stays NORMAL."""
        row, col, line = self._pos()
        if not line:
            return
        col = min(col, len(line) - 1)
        if line[col] != ch:
            self.doc.begin()
            self.doc.replace(row, col, col + 1, ch)
            self.doc.end()
        self._put_cursor(row, col)

    def _delete(self, row: int, s: int, e: int) -> None:
        self.register = (self.doc.line(row)[s:e], False)
        self.register_meta = None
        self.doc.begin()
        self.doc.replace(row, s, e, "")
        self.doc.end()
        self._put_cursor(row, s)

    def _change(self, row: int, s: int, e: int) -> None:
        if e > s:
            self._delete(row, s, e)
        self.set_mode("insert")
        self.doc.set_cursor(row, s)

    def _line_meta(self, row: int):
        """Colour etc. of a line, if the host document keeps any (optional Doc method)."""
        get = getattr(self.doc, "line_meta", None)
        return get(row) if get else None

    def _linewise(self, op: str, row: int, line: str) -> None:
        self.register = (line, True)
        self.register_meta = self._line_meta(row)
        if op == "y":
            return
        if op == "d":
            self.doc.begin()
            if self.doc.line_count() == 1:
                self.doc.replace(row, 0, len(line), "")
            else:
                self.doc.delete_lines(row, row)
            self.doc.end()
            row = min(row, self.doc.line_count() - 1)
            self._put_cursor(row, first_nonblank(self.doc.line(row)))
        else:                                          # cc
            self.doc.begin()
            self.doc.replace(row, 0, len(line), "")
            self.doc.end()
            self.set_mode("insert")
            self.doc.set_cursor(row, 0)

    def _paste(self, after: bool) -> None:
        text, linewise = self.register
        row, col, line = self._pos()
        if linewise:
            at = row + 1 if after else row
            self.doc.begin()
            self.doc.insert_line(at, text)
            put = getattr(self.doc, "set_line_meta", None)
            if put and self.register_meta is not None:
                put(at, self.register_meta)           # the pasted line gets the yanked line's colour
            self.doc.end()
            self._put_cursor(at, first_nonblank(text))
        elif text:
            at = min(col + 1, len(line)) if after else col
            self.doc.begin()
            self.doc.replace(row, at, at, text)
            self.doc.end()
            self._put_cursor(row, at + len(text) - 1)
