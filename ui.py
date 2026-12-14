"""Qt / pyqtgraph user interface for GraphCalc. All math lives in engine.py and
all vim logic in vim.py; this file wires them to one text editor and a plot.

Design
* ONE QTextEdit (ExprEditor), one expression per line. The engine sees each
  line as one row; blank lines are empty rows.
* Per-line state (colour, visibility, evaluation result) lives in a
  QTextBlockUserData (LineData), so it follows the line when lines are inserted
  or deleted. Qt may drop or move that data on structural edits; every structural
  edit made by this app (vim o/O/dd/p, auto-sliders, Enter at the start of a
  line) re-attaches it explicitly, and any line left without data just gets a
  fresh colour. Undo/redo of a deleted line brings it back with a new colour.
* Sliders are in a panel below the editor. Dragging rewrites only the number in
  the variable's line (merged into one undo step per drag) and re-evaluates
  without re-parsing.
"""
from __future__ import annotations

import ctypes
import itertools
import math
import os
import re

import shiboken6

import numpy as np

# PySide6 must be imported before pyqtgraph so pyqtgraph uses it (even if PyQt is installed too)
from PySide6 import QtCore, QtGui, QtWidgets as W
import pyqtgraph as pg

import engine
import vim

# ---- dark theme ---------------------------------------------------------------
PANEL_BG = "#1e1e1e"      # expression list
PLOT_BG = "#121212"       # plot
TEXT = "#e8e8e8"
ERROR = "#ff6b6b"         # lines with an error
MISSING = "#FFA94D"       # lines whose only problem is undefined variables
COMMENT = "#50FA7B"       # '# comment' part of a line (Dracula green)
COMMENT_ITALIC = False    # show comments in italic
RESULT = "#7a7a7a"        # result rows: the hooked arrow and the value
DIVIDER = "#4a4a4a"       # thin line between the gutter circles and the text
MUTED = "#8a8a8a"
SEPARATOR = "#333333"
AXIS = "#707070"

pg.setConfigOptions(antialias=True, background=PLOT_BG, foreground=AXIS)

# Candidate line-colour palettes (see palettes.png). The app uses PALETTES[PALETTE_NAME].
PALETTES = {
    "monokai": ["#FF6188", "#FC9867", "#FFD866", "#A9DC76", "#78DCE8", "#AB9DF2"],
    "desmos": ["#FF5A5F", "#4DA3FF", "#4CC26A", "#B07CFF", "#FFA03A", "#E8E8E8"],
    "catppuccin": ["#F38BA8", "#FAB387", "#F9E2AF", "#A6E3A1", "#89DCEB", "#CBA6F7"],
    "tokyo_night": ["#F7768E", "#FF9E64", "#E0AF68", "#9ECE6A", "#7DCFFF", "#BB9AF7"],
    "gruvbox": ["#FB4934", "#FE8019", "#FABD2F", "#B8BB26", "#8EC07C", "#D3869B"],
    "nord": ["#BF616A", "#D08770", "#EBCB8B", "#A3BE8C", "#88C0D0", "#B48EAD"],
    "dracula": ["#FF5555", "#FFB86C", "#F1FA8C", "#50FA7B", "#8BE9FD", "#BD93F9"],
    "one_dark": ["#E06C75", "#D19A66", "#E5C07B", "#98C379", "#56B6C2", "#C678DD"],
    "rose_pine": ["#EB6F92", "#F6C177", "#EBBCBA", "#9CCFD8", "#C4A7E7", "#E0DEF4"],
}
PALETTE_NAME = "dracula"
PALETTE = PALETTES[PALETTE_NAME]
RAINBOW = PALETTE[::-1]    # parenthesis colours by nesting depth: the curve colours, reversed (outermost purple)
STYLE = f"""
QWidget {{ background: {PANEL_BG}; color: {TEXT}; }}
QTextEdit {{ border: none; selection-background-color: #3a5a80; selection-color: white; }}
QLineEdit {{ background: transparent; border: none; color: {MUTED}; font-size: 11px;
             border-bottom: 1px solid transparent; }}
QLineEdit:focus {{ border-bottom: 1px solid #555555; }}
QScrollArea {{ border: none; border-top: 1px solid {SEPARATOR}; }}
QScrollBar:vertical {{ background: {PANEL_BG}; width: 8px; }}
QScrollBar::handle:vertical {{ background: #444444; border-radius: 4px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QSlider::groove:horizontal {{ height: 3px; background: #3d3d3d; border-radius: 1px; }}
QSlider::sub-page:horizontal {{ background: #6d6d6d; border-radius: 1px; }}
QSlider::handle:horizontal {{ background: #d0d0d0; width: 12px; height: 12px; margin: -5px 0; border-radius: 6px; }}
QSlider::handle:horizontal:hover {{ background: #ffffff; }}
"""
SLIDER_STEPS = 1000
GUTTER_W = 26          # colour-circle area, ending with the 1 px divider at its right edge
GUTTER_PAD = 2         # gap after the divider: matches the gap between a circle and the divider
LEFT_W = GUTTER_W + GUTTER_PAD   # whole left margin (gutter widget and viewport margin)
PAD = 1.0            # sample this many view widths/heights beyond each edge of the visible range
SCALE_TOL = 0.15     # resample when the zoom (view width/height) changes by more than this fraction
VIEW_THROTTLE_MS = 20
TEXT_DEBOUNCE_MS = 120
PLOTTABLE = ("curve", "points", "vline")

_uids = itertools.count(1)


COLOR_FOOTER = "#graphcalc colors:"


def split_color_footer(text: str) -> tuple[str, dict[int, tuple[str, bool]]]:
    """If the last non-empty line is a colour footer, return the text without it (and the blank
    lines after it) plus {0-based line: (colour, visible)}. Otherwise return the text unchanged."""
    lines = text.split("\n")
    k = len(lines) - 1
    while k >= 0 and not lines[k].strip():
        k -= 1
    if k < 0 or not lines[k].startswith(COLOR_FOOTER):
        return text, {}
    out: dict[int, tuple[str, bool]] = {}
    for tok in lines[k][len(COLOR_FOOTER):].split():
        m = re.fullmatch(r"(\d+)=(-?)(#[0-9A-Fa-f]{6})", tok)
        if m and int(m.group(1)) >= 1:
            out[int(m.group(1)) - 1] = (m.group(3).upper(), m.group(2) != "-")
    return "\n".join(lines[:k]), out


class LineData(QtGui.QTextBlockUserData):
    """State attached to one line (text block)."""

    def __init__(self, color: str, uid: int | None = None, visible: bool = True):
        super().__init__()
        self.uid = next(_uids) if uid is None else uid
        self.color = color
        self.visible = visible
        self.kind = "empty"       # engine row kind of the latest evaluation
        self.error = ""           # error message ("" = valid); drives the red text and tooltip
        self.msg = ""             # calculator result shown on the row under the line
        self.missing = False      # error is only undefined variables (orange text)

    def clone(self) -> "LineData":
        d = LineData(self.color, self.uid, self.visible)
        d.kind, d.error, d.msg, d.missing = self.kind, self.error, self.msg, self.missing
        return d

    @property
    def plottable(self) -> bool:
        return self.kind in PLOTTABLE


def paren_colors(expr: str) -> dict[int, str]:
    """{index: colour} for every parenthesis in one expression. Matching pairs share the
    colour of their nesting depth (cycling through RAINBOW); unmatched ones are ERROR red."""
    out: dict[int, str] = {}
    stack: list[int] = []
    for i, ch in enumerate(expr):
        if ch == "(":
            stack.append(i)
        elif ch == ")":
            if stack:
                opener = stack.pop()
                out[opener] = out[i] = RAINBOW[len(stack) % len(RAINBOW)]   # depth = enclosing parens
            else:
                out[i] = ERROR
    for opener in stack:
        out[opener] = ERROR
    return out


class LineColors(QtGui.QSyntaxHighlighter):
    """Line colours: red text if the line has an error, grey # comment, rainbow parentheses."""

    def highlightBlock(self, text: str) -> None:
        d = self.currentBlock().userData()
        bad = d is not None and bool(d.error)
        i = text.find("#")
        end = len(text) if i < 0 else i
        fmt = QtGui.QTextCharFormat()
        base = TEXT if not bad else (MISSING if d.missing else ERROR)
        fmt.setForeground(QtGui.QColor(base))
        self.setFormat(0, end, fmt)
        for pos, color in paren_colors(text[:end]).items():     # parens in the comment stay grey
            pf = QtGui.QTextCharFormat()
            pf.setForeground(QtGui.QColor(color))
            if color == ERROR:                                 # unmatched: underlined, so it differs from depth-0 red
                pf.setUnderlineStyle(QtGui.QTextCharFormat.WaveUnderline)
                pf.setUnderlineColor(QtGui.QColor(ERROR))
            self.setFormat(pos, 1, pf)
        if i >= 0:
            cf = QtGui.QTextCharFormat()
            cf.setForeground(QtGui.QColor(COMMENT))
            cf.setFontItalic(COMMENT_ITALIC)
            self.setFormat(i, len(text) - i, cf)


class QtDoc:
    """Adapter that lets vim.Vim edit an ExprEditor (implements vim.Doc)."""

    def __init__(self, editor: "ExprEditor"):
        self.ed = editor
        self._cur = QtGui.QTextCursor(editor.document())

    @property
    def doc(self) -> QtGui.QTextDocument:
        return self.ed.document()

    def _block(self, row: int) -> QtGui.QTextBlock:
        return self.doc.findBlockByNumber(row)

    def line_count(self) -> int:
        return self.doc.blockCount()

    def line(self, row: int) -> str:
        return self._block(row).text()

    def cursor(self) -> tuple[int, int]:
        c = self.ed.textCursor()
        return c.blockNumber(), c.positionInBlock()

    def set_cursor(self, row: int, col: int) -> None:
        b = self._block(row)
        c = QtGui.QTextCursor(b)
        c.setPosition(b.position() + max(0, min(col, len(b.text()))))
        self.ed.setTextCursor(c)
        self.ed.ensureCursorVisible()

    def replace(self, row: int, c0: int, c1: int, text: str) -> None:
        b = self._block(row)
        c = QtGui.QTextCursor(self.doc)
        c.setPosition(b.position() + c0)
        if c1 > c0:
            c.setPosition(b.position() + c1, QtGui.QTextCursor.KeepAnchor)
        if text:
            c.insertText(text)
        elif c1 > c0:
            c.removeSelectedText()

    def insert_line(self, row: int, text: str) -> None:
        """New line at index row. The cursor stays on the same logical line."""
        snap, (crow, ccol) = self.ed.snapshot(), self.cursor()
        c = QtGui.QTextCursor(self.doc)
        if row >= self.line_count():
            c.movePosition(QtGui.QTextCursor.End)
            c.insertText("\n" + text)
        else:
            c.setPosition(self._block(row).position())
            c.insertText(text + "\n")
        self.ed.reattach(snap[:row] + [None] + snap[row:])
        self.set_cursor(crow + 1 if row <= crow else crow, ccol)

    def delete_lines(self, r0: int, r1: int) -> None:
        snap, n = self.ed.snapshot(), self.line_count()
        c = QtGui.QTextCursor(self.doc)
        if r0 == 0 and r1 == n - 1:                       # everything: leave one empty line
            c.select(QtGui.QTextCursor.Document)
            expected = [None]
        elif r1 < n - 1:                                  # up to the start of the next line
            c.setPosition(self._block(r0).position())
            c.setPosition(self._block(r1 + 1).position(), QtGui.QTextCursor.KeepAnchor)
            expected = snap[:r0] + snap[r1 + 1:]
        else:                                             # through the last line: take the newline before it
            prev, last = self._block(r0 - 1), self._block(r1)
            c.setPosition(prev.position() + len(prev.text()))
            c.setPosition(last.position() + len(last.text()), QtGui.QTextCursor.KeepAnchor)
            expected = snap[:r0]
        c.removeSelectedText()
        self.ed.reattach(expected)

    def line_meta(self, row: int):
        d = self._block(row).userData()
        return None if d is None else (d.color, d.visible)

    def set_line_meta(self, row: int, meta) -> None:
        b = self._block(row)
        self.ed.ensure_data()
        d = b.userData()
        if d is not None:
            d.color, d.visible = meta

    def begin(self) -> None:
        self._cur.beginEditBlock()

    def end(self) -> None:
        self._cur.endEditBlock()

    def undo(self) -> None:
        self.ed.undo()

    def redo(self) -> None:
        self.ed.redo()


HOLD_MS = 400            # press this long on a colour circle to open the colour popup


def parse_hex(text: str) -> str | None:
    """'#RRGGBB' or 'RRGGBB' (any case) -> '#rrggbb'; None if it is not a valid colour."""
    t = text.strip()
    if t.startswith("#"):
        t = t[1:]
    return "#" + t.lower() if re.fullmatch(r"[0-9a-fA-F]{6}", t) else None


class ColorPopup(W.QFrame):
    """Small popup: the palette swatches plus a hex field. Clicking a swatch or pressing
    Enter with a valid hex colour picks it; an invalid hex value is ignored."""

    def __init__(self, editor: "ExprEditor", line: int, parent=None):
        super().__init__(parent, QtCore.Qt.Popup)
        self.ed, self.line = editor, line
        self.setStyleSheet(f"QFrame {{ background: #2a2a2a; border: 1px solid #444444; }}"
                           f"QLineEdit {{ background: #1e1e1e; color: {TEXT}; border: 1px solid #444444;"
                           f" padding: 2px 4px; font-size: 12px; }}")
        grid = W.QGridLayout(self)
        grid.setContentsMargins(6, 6, 6, 6)
        grid.setSpacing(4)
        for i, c in enumerate(PALETTE):
            b = W.QToolButton()
            b.setFixedSize(22, 22)
            b.setCursor(QtCore.Qt.PointingHandCursor)
            b.setStyleSheet(f"QToolButton {{ background: {c}; border: 1px solid #555555; border-radius: 11px; }}")
            b.clicked.connect(lambda _=False, c=c: self.pick(c))
            grid.addWidget(b, 0, i)
        self.hex = W.QLineEdit()
        self.hex.setPlaceholderText("#RRGGBB")
        self.hex.setMaxLength(7)
        self.hex.returnPressed.connect(self._hex_entered)
        grid.addWidget(self.hex, 1, 0, 1, len(PALETTE))

    def pick(self, color: str) -> None:
        self.ed.set_line_color(self.line, color)
        self.close()

    def _hex_entered(self) -> None:
        c = parse_hex(self.hex.text())
        if c is not None:
            self.pick(c)


class Gutter(W.QWidget):
    """Left margin of the editor: the colour circles. A quick click toggles visibility,
    holding the button for HOLD_MS opens the colour popup."""

    def __init__(self, editor: "ExprEditor"):
        super().__init__(editor)
        self.ed = editor
        self._press_line = -1
        self._held = False
        self._timer = QtCore.QTimer(self, singleShot=True, interval=HOLD_MS, timeout=self._hold)

    def sizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(LEFT_W, 0)

    def paintEvent(self, event) -> None:
        self.ed.paint_gutter(event)

    def _line_at(self, y: float) -> int:
        c = self.ed.cursorForPosition(QtCore.QPoint(GUTTER_W + 1, int(y)))
        geo = self.ed.blockBoundingGeometry(c.block()).translated(self.ed.contentOffset())
        return c.blockNumber() if geo.top() <= y < geo.bottom() else -1

    def mousePressEvent(self, event) -> None:
        if event.button() != QtCore.Qt.LeftButton:
            return
        self._press_line, self._held = self._line_at(event.position().y()), False
        datas = self.ed.datas()
        if 0 <= self._press_line < len(datas) and datas[self._press_line].plottable:
            self._timer.start()

    def mouseReleaseEvent(self, event) -> None:
        self._timer.stop()
        if event.button() == QtCore.Qt.LeftButton and not self._held and self._press_line >= 0:
            self.ed.toggle_line(self._press_line)
        self._press_line = -1

    def _hold(self) -> None:
        if self._press_line < 0:
            return
        self._held = True
        self.ed.open_color_popup(self._press_line)


# ---- undo-history-neutral block format changes -------------------------------------------
# Changing a block's bottom margin through QTextCursor records an undo step. Qt can skip
# recording while undo/redo is disabled, but the public setUndoRedoEnabled(False) clears the
# history, so the internal "undo enabled" flag is switched off directly for the duration of the
# change. The flag's address is found once by probing scratch documents (no offsets assumed),
# and verified; if it cannot be found, result rows are simply not given extra space.

def _private_ptr(doc) -> int:
    return ctypes.c_void_p.from_address(shiboken6.getCppPointer(doc)[0] + 8).value   # QObject::d_ptr


def _find_undo_flag_offset():
    docs = [QtGui.QTextDocument() for _ in range(3)]
    ptrs = [_private_ptr(d) for d in docs]
    size = 2048
    before = [ctypes.string_at(p, size) for p in ptrs]
    docs[1].setUndoRedoEnabled(False)
    docs[2].setUndoRedoEnabled(False)
    docs[2].setUndoRedoEnabled(True)
    after1 = ctypes.string_at(ptrs[1], size)
    after2 = ctypes.string_at(ptrs[2], size)
    hits = [i for i in range(size)
            if before[1][i] == 1 and after1[i] == 0 and before[2][i] == 1 and after2[i] == 1
            and before[0][i] == 1]
    return hits[0] if len(hits) == 1 else None


_UNDO_FLAG_OFFSET = None
_UNDO_FLAG_PROBED = False


def _undo_flag_addr(doc):
    """Address of the document's undo-enabled flag, or None if it could not be located safely."""
    global _UNDO_FLAG_OFFSET, _UNDO_FLAG_PROBED
    if not _UNDO_FLAG_PROBED:
        _UNDO_FLAG_PROBED = True
        try:
            _UNDO_FLAG_OFFSET = _find_undo_flag_offset()
        except Exception:
            _UNDO_FLAG_OFFSET = None
    if _UNDO_FLAG_OFFSET is None:
        return None
    addr = _private_ptr(doc) + _UNDO_FLAG_OFFSET
    if ctypes.c_ubyte.from_address(addr).value != int(doc.isUndoRedoEnabled()):
        return None                                       # sanity check failed: do not touch memory
    return addr


class ExprEditor(W.QTextEdit):
    committed = QtCore.Signal()       # Enter pressed or insert mode left
    toggled = QtCore.Signal()         # a visibility circle was clicked
    color_changed = QtCore.Signal()   # a line's colour was picked in the popup
    mode_changed = QtCore.Signal(str)
    save_requested = QtCore.Signal()
    open_requested = QtCore.Signal()

    def __init__(self):
        super().__init__()
        self.setFrameShape(W.QFrame.NoFrame)
        self.setLineWrapMode(W.QTextEdit.NoWrap)
        self.setAcceptRichText(False)      # plain text only
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        font = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
        font.setPointSize(11)
        self.setFont(font)
        self.document().setDocumentMargin(3)
        self._color_i = 0
        self._guard = False
        self.gutter = Gutter(self)
        self.setViewportMargins(LEFT_W, 0, 0, 0)
        self.highlighter = LineColors(self.document())
        self.qdoc = QtDoc(self)
        self.vim = vim.Vim(self.qdoc, on_commit=self.committed.emit, on_mode=self._on_mode)
        self.verticalScrollBar().valueChanged.connect(lambda _: self.gutter.update())
        self.document().blockCountChanged.connect(lambda _: self.gutter.update())
        self.document().contentsChange.connect(lambda *_: self.gutter.update())
        self._elided = set()          # lines whose result did not fit and is shown elided
        self.cursorPositionChanged.connect(self._on_cursor)
        self.cursorPositionChanged.connect(self._repaint_old_cursor)
        self._last_cell = None         # viewport rect of the cursor cell last painted
        self._on_mode("insert")

    # ---- per-line data --------------------------------------------------------------
    def _blocks(self):
        b = self.document().firstBlock()
        while b.isValid():
            yield b
            b = b.next()

    def _new_color(self) -> str:
        c = PALETTE[self._color_i % len(PALETTE)]
        self._color_i += 1
        return c

    def ensure_data(self) -> None:
        """Every line gets its own LineData (new lines get the next palette colour)."""
        seen = set()
        for b in self._blocks():
            d = b.userData()
            if d is None or d.uid in seen:
                d = LineData(self._new_color())
                b.setUserData(d)
            seen.add(d.uid)

    def datas(self) -> list[LineData]:
        self.ensure_data()
        return [b.userData() for b in self._blocks()]

    def lines(self) -> list[str]:
        return [b.text() for b in self._blocks()]

    def snapshot(self) -> list:
        return [(b.userData().clone() if b.userData() is not None else None) for b in self._blocks()]

    def reattach(self, expected: list) -> None:
        """Give every line the LineData it should have after a structural edit (None = fresh)."""
        blocks = list(self._blocks())
        if len(blocks) != len(expected):
            return                                         # ensure_data() will repair it later
        for b, d in zip(blocks, expected):
            b.setUserData(d.clone() if d is not None else LineData(self._new_color()))

    def set_lines(self, lines: list[str]) -> None:
        self.setPlainText("\n".join(lines))
        self.document().clearUndoRedoStacks()
        self.ensure_data()

    def set_line_text(self, line: int, text: str, merge: bool = False) -> None:
        """Replace line text, touching only the part that differs (keeps the cursor in place).
        merge=True joins this edit to the previous undo step."""
        b = self.document().findBlockByNumber(line)
        old = b.text()
        if not b.isValid() or old == text:
            return
        i = 0
        while i < min(len(old), len(text)) and old[i] == text[i]:
            i += 1
        j = 0
        while j < min(len(old), len(text)) - i and old[len(old) - 1 - j] == text[len(text) - 1 - j]:
            j += 1
        c = QtGui.QTextCursor(self.document())
        c.setPosition(b.position() + i)
        c.setPosition(b.position() + len(old) - j, QtGui.QTextCursor.KeepAnchor)
        if merge:
            c.joinPreviousEditBlock()
        else:
            c.beginEditBlock()
        c.insertText(text[i:len(text) - j])
        c.endEditBlock()

    def toggle_line(self, line: int) -> bool:
        """Show/hide the curve on a line (only plottable lines). Returns True if toggled."""
        datas = self.datas()
        if 0 <= line < len(datas) and datas[line].plottable:
            datas[line].visible = not datas[line].visible
            self.gutter.update()
            self.toggled.emit()
            return True
        return False

    def set_line_color(self, line: int, color: str) -> None:
        datas = self.datas()
        if 0 <= line < len(datas):
            datas[line].color = color
            self.color_changed.emit()
            self.gutter.update()

    def open_color_popup(self, line: int) -> "ColorPopup":
        pop = ColorPopup(self, line, self)
        b = self.document().findBlockByNumber(line)
        geo = self.blockBoundingGeometry(b).translated(self.contentOffset())
        pop.move(self.gutter.mapToGlobal(QtCore.QPoint(GUTTER_W, int(geo.bottom()))))
        pop.show()
        self.color_popup = pop
        return pop

    def refresh_highlight(self) -> None:
        self.highlighter.rehighlight()
        self.gutter.update()
        self.viewport().update()

    # ---- geometry (QTextEdit has no blockBoundingGeometry / contentOffset) -----------------
    def blockBoundingGeometry(self, block) -> QtCore.QRectF:
        return self.document().documentLayout().blockBoundingRect(block)

    def contentOffset(self) -> QtCore.QPointF:
        return QtCore.QPointF(-self.horizontalScrollBar().value(), -self.verticalScrollBar().value())

    def firstVisibleBlock(self) -> QtGui.QTextBlock:
        top = self.verticalScrollBar().value()
        b = self.document().firstBlock()
        while b.next().isValid() and self.blockBoundingGeometry(b).bottom() < top:
            b = b.next()
        return b

    def _text_height(self, block) -> float:
        """Height of the text part of a block (without a result-row bottom margin)."""
        return self.blockBoundingGeometry(block).height()      # the rect does not include the bottom margin

    # ---- result rows: extra space under calculator lines --------------------------------------
    def set_result_rows(self, want: list[bool]) -> None:
        """Give every calculator line a bottom margin of one line height (its result row) and
        remove it elsewhere, without adding anything to the undo history."""
        blocks = list(self._blocks())
        if len(blocks) != len(want):
            return
        h = float(self.fontMetrics().lineSpacing())
        todo = [(b, h if w else 0.0) for b, w in zip(blocks, want)
                if b.blockFormat().bottomMargin() != (h if w else 0.0)]
        if not todo:
            return
        addr = _undo_flag_addr(self.document())
        if addr is None:
            return
        flag = ctypes.c_ubyte.from_address(addr)
        saved = flag.value
        flag.value = 0                                   # format changes are not recorded while off
        try:
            for b, m in todo:
                cur = QtGui.QTextCursor(b)
                f = b.blockFormat()
                f.setBottomMargin(m)
                cur.setBlockFormat(f)
        finally:
            flag.value = saved
        self.viewport().update()
        self.gutter.update()

    # ---- painting ---------------------------------------------------------------------
    def _row_height(self, block, geo) -> float:
        h = geo.height()
        return min(h, self.fontMetrics().lineSpacing()) if not block.next().isValid() else h

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        p = QtGui.QPainter(self.viewport())
        w, off = self.viewport().width(), self.contentOffset()
        block = self.firstVisibleBlock()
        while block.isValid():
            geo = self.blockBoundingGeometry(block).translated(off)
            if geo.top() > event.rect().bottom():
                break
            d = block.userData()
            m = block.blockFormat().bottomMargin()
            if d is not None and d.msg and m > 0:
                top = geo.bottom()
                fm = self.fontMetrics()
                gray = QtGui.QColor(RESULT)
                # hooked arrow at the left, under the start of the equation
                ax = geo.left() + fm.horizontalAdvance(" ") * 0.5 + 3
                self._draw_hook_arrow(p, ax, top, m, gray)
                text_left = ax + 8 + 9                        # arrow width + a small gap
                rect = QtCore.QRectF(text_left, top, w - 8 - text_left, m)
                align = QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter
                text = d.msg
                if fm.horizontalAdvance(text) > rect.width():
                    text = fm.elidedText(text, QtCore.Qt.ElideRight, int(rect.width()))
                    self._elided.add(block.blockNumber())
                else:
                    self._elided.discard(block.blockNumber())
                p.setPen(gray)
                p.drawText(rect, align, text)
            block = block.next()
        self._paint_block_cursor(p)
        p.end()

    def _paint_block_cursor(self, p) -> None:
        """NORMAL mode: QTextEdit's overwrite cursor is barely visible on the dark theme, so draw
        a light block with the character under it in the panel colour."""
        if self.vim.mode != "normal" or not self.hasFocus():
            return
        r = QtCore.QRectF(self.cursorRect())
        c = self.textCursor()
        text = c.block().text()
        col = c.positionInBlock()
        ch = text[col] if col < len(text) else ""
        cw = self.fontMetrics().horizontalAdvance(ch if ch and ch != "\t" else "0")
        r.setWidth(max(cw, 2))
        p.fillRect(r, QtGui.QColor(TEXT))
        if ch:
            p.setPen(QtGui.QColor(PANEL_BG))
            p.setFont(self.font())
            p.drawText(r, QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, ch)

    @staticmethod
    def _draw_hook_arrow(p, x: float, top: float, h: float, color) -> None:
        """Small arrow pointing down and then right: the answer is on this row."""
        p.save()
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        pen = QtGui.QPen(color, 1.4)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        pen.setJoinStyle(QtCore.Qt.RoundJoin)
        p.setPen(pen)
        cy = top + h * 0.55
        p.drawLine(QtCore.QPointF(x, top + h * 0.15), QtCore.QPointF(x, cy))
        p.drawLine(QtCore.QPointF(x, cy), QtCore.QPointF(x + 8, cy))
        p.drawLine(QtCore.QPointF(x + 5, cy - 3), QtCore.QPointF(x + 8, cy))
        p.drawLine(QtCore.QPointF(x + 5, cy + 3), QtCore.QPointF(x + 8, cy))
        p.restore()

    def paint_gutter(self, event) -> None:
        p = QtGui.QPainter(self.gutter)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        p.fillRect(event.rect(), QtGui.QColor(PANEL_BG))
        off = self.contentOffset()
        block = self.firstVisibleBlock()
        while block.isValid():
            geo = self.blockBoundingGeometry(block).translated(off)
            if geo.top() > event.rect().bottom():
                break
            h = self._text_height(block)
            d = block.userData()
            if d is not None and d.plottable:
                center = QtCore.QPointF(GUTTER_W / 2, geo.top() + (h - 1) / 2)
                color = QtGui.QColor(d.color)
                if d.visible:
                    p.setPen(QtCore.Qt.NoPen)
                    p.setBrush(color)
                    p.drawEllipse(center, 6.5, 6.5)
                else:
                    p.setPen(QtGui.QPen(color, 1.8))
                    p.setBrush(QtCore.Qt.NoBrush)
                    p.drawEllipse(center, 5.6, 5.6)
            block = block.next()
        p.fillRect(QtCore.QRectF(GUTTER_W - 1, 0, 1, self.gutter.height()), QtGui.QColor(DIVIDER))
        p.end()

    def gutter_click(self, y: float) -> None:
        c = self.cursorForPosition(QtCore.QPoint(GUTTER_W + 1, int(y)))
        geo = self.blockBoundingGeometry(c.block()).translated(self.contentOffset())
        if geo.top() <= y < geo.bottom():
            self.toggle_line(c.blockNumber())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        cr = self.contentsRect()
        self.gutter.setGeometry(QtCore.QRect(cr.left(), cr.top(), LEFT_W, cr.height()))


    def viewportEvent(self, event) -> bool:
        if event.type() == QtCore.QEvent.ToolTip:           # error message when hovering a red line
            block = self.cursorForPosition(event.pos()).block()
            geo = self.blockBoundingGeometry(block).translated(self.contentOffset())
            d = block.userData()
            y = event.pos().y()
            m = block.blockFormat().bottomMargin()
            if d is not None and d.msg and m > 0 and geo.bottom() <= y < geo.bottom() + m:
                if block.blockNumber() in self._elided:      # full value of an elided result
                    W.QToolTip.showText(event.globalPos(), d.msg, self.viewport())
                else:
                    W.QToolTip.hideText()
            elif d is not None and d.error and geo.top() <= y < geo.bottom():
                W.QToolTip.showText(event.globalPos(), d.error, self.viewport())
            else:
                W.QToolTip.hideText()
            return True
        return super().viewportEvent(event)

    # ---- modes and keys ---------------------------------------------------------------------
    def _on_mode(self, mode: str) -> None:
        self.setOverwriteMode(mode == "normal")              # typing replaces characters in normal mode
        self.setCursorWidth(0 if mode == "normal" else 1)    # block cursor is painted by _paint_block_cursor
        self.mode_changed.emit(mode)
        self.viewport().update()
        # the old caret is not repainted by hiding it: repaint its cell (wider than the caret) too
        r = self.cursorRect()
        self.viewport().update(r.adjusted(-2, -2, self.fontMetrics().horizontalAdvance("0") + 2, 2))
        QtCore.QTimer.singleShot(0, self.viewport().update)

    def _cursor_cell(self):
        """The cursor's character cell, one full character wide even on an empty line."""
        r = QtCore.QRect(self.cursorRect())
        r.setWidth(max(r.width(), self.fontMetrics().horizontalAdvance("0")))
        return r.adjusted(-2, -2, 2, 2)

    def _repaint_old_cursor(self) -> None:
        """The NORMAL block is wider than the native caret rect on an empty line, so Qt's own
        caret repaint misses its right part and leaves a strip behind. Repaint the old cell."""
        if self._last_cell is not None:
            self.viewport().update(self._last_cell)
        self._last_cell = self._cursor_cell()

    def _on_cursor(self) -> None:
        """Normal mode: the cursor sits on a character, never selects, never past the last one."""
        if self._guard or self.vim.mode != "normal":
            return
        self._guard = True
        try:
            c = self.textCursor()
            changed = c.hasSelection()
            n = len(c.block().text())
            if n and c.positionInBlock() >= n:
                c.setPosition(c.block().position() + n - 1)
                changed = True
            elif c.hasSelection():
                c.setPosition(c.position())
            if changed:
                self.setTextCursor(c)
        finally:
            self._guard = False

    def _normal_key_name(self, e) -> str | None:
        key, mods = e.key(), e.modifiers()
        if key == QtCore.Qt.Key_Escape:
            return "Esc"
        if mods & QtCore.Qt.ControlModifier:
            return "C-r" if key == QtCore.Qt.Key_R else None
        arrows = {QtCore.Qt.Key_Left: "h", QtCore.Qt.Key_Right: "l",
                  QtCore.Qt.Key_Up: "k", QtCore.Qt.Key_Down: "j"}
        if key in arrows:
            return arrows[key]
        t = e.text()
        return t if len(t) == 1 and t.isprintable() else None

    def keyPressEvent(self, e) -> None:
        key, mods = e.key(), e.modifiers()
        if mods & QtCore.Qt.ControlModifier and key in (QtCore.Qt.Key_S, QtCore.Qt.Key_O) \
                and not mods & (QtCore.Qt.AltModifier | QtCore.Qt.MetaModifier):
            (self.save_requested if key == QtCore.Qt.Key_S else self.open_requested).emit()
            return
        if self.vim.mode == "normal":
            name = self._normal_key_name(e)
            if name:
                self.vim.key(name)
            return                                           # normal mode never inserts text
        if key == QtCore.Qt.Key_Escape:
            self.vim.key("Esc")
        elif key in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter) and not mods & QtCore.Qt.ControlModifier:
            self._insert_newline()
        elif key in (QtCore.Qt.Key_Insert, QtCore.Qt.Key_Tab, QtCore.Qt.Key_Backtab):
            return
        else:
            super().keyPressEvent(e)

    def _insert_newline(self) -> None:
        """Enter in insert mode: new line, then commit (create sliders for undefined variables)."""
        c = self.textCursor()
        b = c.block()
        if c.positionInBlock() == 0 and b.text():
            # Enter at the start of a line pushes the whole line down; keep its colour with it
            row = b.blockNumber()
            self.qdoc.begin()
            self.qdoc.insert_line(row, "")
            self.qdoc.end()
            self.qdoc.set_cursor(row + 1, 0)
        else:
            c.insertBlock()
            self.setTextCursor(c)
        self.ensureCursorVisible()
        self.committed.emit()


class SliderRow(W.QWidget):
    """name  [min] ------o------ [max]"""

    moved = QtCore.Signal(object)
    pressed = QtCore.Signal()
    released = QtCore.Signal()
    range_edited = QtCore.Signal(object)

    def __init__(self, name: str, rng: tuple[float, float] = (-10.0, 10.0)):
        super().__init__()
        self.name = name
        self.line = 0                                     # line number of the variable's definition
        label = W.QLabel(name)
        self.label = label
        label.setFixedWidth(GUTTER_W)                       # gutter column: circle area + divider
        label.setAlignment(QtCore.Qt.AlignCenter)          # centred on the circles' centre
        label.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
        self.lo, self.hi = W.QLineEdit(f"{rng[0]:g}"), W.QLineEdit(f"{rng[1]:g}")
        for e in (self.lo, self.hi):
            e.setFixedWidth(44)
            e.setAlignment(QtCore.Qt.AlignCenter)
        self.slider = W.QSlider(QtCore.Qt.Horizontal)
        self.slider.setRange(0, SLIDER_STEPS)
        lay = W.QHBoxLayout(self)
        # content starts where the editor text starts: divider, GUTTER_PAD, then the 3 px document margin
        lay.setContentsMargins(0, 3, 8, 3)
        lay.setSpacing(GUTTER_PAD + 3)
        for w, stretch in ((label, 0), (self.lo, 0), (self.slider, 1), (self.hi, 0)):
            lay.addWidget(w, stretch)
        self.slider.valueChanged.connect(lambda _: self.moved.emit(self))
        self.slider.sliderPressed.connect(self.pressed)
        self.slider.sliderReleased.connect(self.released)
        self.lo.editingFinished.connect(lambda: self.range_edited.emit(self))
        self.hi.editingFinished.connect(lambda: self.range_edited.emit(self))

    def slider_range(self) -> tuple[float, float]:
        try:
            lo, hi = float(self.lo.text()), float(self.hi.text())
        except ValueError:
            return -10.0, 10.0
        return (lo, hi) if lo < hi else (-10.0, 10.0)

    def value(self) -> float:
        lo, hi = self.slider_range()
        return float(f"{lo + self.slider.value() / SLIDER_STEPS * (hi - lo):.4g}")

    def show_value(self, value: float) -> None:
        lo, hi = self.slider_range()
        if not lo <= value <= hi:                         # widen the range to fit typed values
            lo, hi = min(lo, math.floor(value)), max(hi, math.ceil(value))
        self.lo.setText(f"{lo:g}")
        self.hi.setText(f"{hi:g}")
        self.slider.blockSignals(True)
        self.slider.setValue(round((value - lo) / (hi - lo) * SLIDER_STEPS))
        self.slider.blockSignals(False)


class GraphCalc(W.QWidget):
    def __init__(self, rows: list[str] | None = None):
        super().__init__()
        self.setStyleSheet(STYLE)
        self.setWindowTitle("GraphCalc")
        self.resize(1100, 680)
        self.parsed: list[engine.Row] = []
        self.values: dict[str, float] = {}
        self.items: dict[int, pg.PlotDataItem] = {}      # line uid -> plot item
        self.drawn: dict[int, tuple] = {}                # line uid -> (xs, ys) currently drawn
        self.slider_rows: dict[str, SliderRow] = {}
        self._ranges: dict[str, tuple[float, float]] = {}   # remembered slider ranges
        self._internal = False                           # True while the app itself edits text
        self._merge = False                              # merge next slider edit into the previous undo step

        # left column: editor, slider panel, mode indicator
        self.editor = ExprEditor()
        self.slider_box = W.QVBoxLayout()
        self.slider_box.setContentsMargins(0, 0, 0, 0)
        self.slider_box.setSpacing(0)
        self.slider_box.addStretch(1)                      # spare space above the first slider
        self.slider_box.addStretch(1)                      # ... and below the last one (equal)
        inner = W.QWidget()
        inner.setLayout(self.slider_box)
        self.slider_area = W.QScrollArea()
        self.slider_area.setWidgetResizable(True)
        self.slider_area.setWidget(inner)
        self.slider_area.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.slider_area.hide()
        left = W.QWidget()
        left.setFixedWidth(380)
        ll = W.QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)
        ll.addWidget(self.editor, 1)
        ll.addWidget(self.slider_area)
        self.slider_divider = W.QWidget(left)              # continues the gutter divider down through the sliders
        self.slider_divider.setStyleSheet(f"background: {DIVIDER};")
        self.slider_divider.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
        self.slider_divider.hide()

        # right: plot
        self.plot = pg.PlotWidget()
        self.plot.setMenuEnabled(False)
        self.plot.setBackground(PLOT_BG)
        self.plot.hideButtons()
        self.plot.showGrid(x=True, y=True, alpha=0.25)
        self.vb = self.plot.getViewBox()
        self.vb.disableAutoRange()
        self.vb.setLimits(xMin=-1e6, xMax=1e6, yMin=-1e6, yMax=1e6, minXRange=1e-6, minYRange=1e-6)
        self.vb.setRange(xRange=(-10, 10), yRange=(-7, 7), padding=0)
        self.vb.setAspectLocked(True, ratio=1)
        for angle in (0, 90):
            self.plot.addItem(pg.InfiniteLine(pos=0, angle=angle, movable=False,
                                              pen=pg.mkPen(AXIS, width=1.2)), ignoreBounds=True)
        for side in ("bottom", "left"):
            ax = self.plot.getAxis(side)
            ax.setPen(pg.mkPen("#2c2c2c"))
            ax.setTextPen(pg.mkPen("#a0a0a0"))
        self.dot = pg.ScatterPlotItem(size=11, pen=pg.mkPen(PLOT_BG, width=1.5))
        self.dot.setZValue(20)
        self.label = pg.TextItem(anchor=(0, 1), fill=pg.mkBrush(30, 30, 30, 235))
        self.label.setZValue(21)
        for it in (self.dot, self.label):
            it.hide()
            self.plot.addItem(it, ignoreBounds=True)

        lay = W.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(left)
        lay.addWidget(self.plot, 1)
        self.left_panel = left
        left.installEventFilter(self)
        self.slider_area.installEventFilter(self)
        self._resize_from = None        # (mouse x, panel width) while dragging the y-axis label area
        vp = self.plot.viewport()
        vp.setMouseTracking(True)
        vp.installEventFilter(self)

        # timers: debounce text edits; throttle view changes (leading + trailing)
        self._text_timer = QtCore.QTimer(self, singleShot=True, interval=TEXT_DEBOUNCE_MS, timeout=self.refresh)
        self._view_timer = QtCore.QTimer(self, singleShot=True, interval=VIEW_THROTTLE_MS,
                                         timeout=self._view_timer_done)
        self._view_pending = False
        self._sampled = None       # view the curves were last sampled for
        self.vb.sigRangeChanged.connect(self._on_view_changed)
        self.vb.sigResized.connect(self._on_view_changed)
        self.plot.scene().sigMouseMoved.connect(self._on_mouse)

        self.editor.textChanged.connect(self._on_text_changed)
        self.editor.committed.connect(self._on_commit)
        self.editor.save_requested.connect(self.save_file)
        self.editor.open_requested.connect(self.open_file)
        self._last_path = ""                                  # last saved/opened file (dialog starts there)
        self.editor.toggled.connect(self.redraw)
        self.editor.color_changed.connect(self.redraw)
        self.editor.color_popup = None

        if rows:
            self.editor.set_lines(rows)
        self.refresh()

    # ---- dragging the y-axis label area resizes the left panel --------------------------------
    PANEL_MIN = 180

    def _axis_strip_width(self) -> float:
        return self.plot.getAxis("left").geometry().right() + 2

    def _in_axis_strip(self, pos) -> bool:
        return pos.x() <= self._axis_strip_width()

    def _set_panel_width(self, width: float) -> None:
        hi = max(self.PANEL_MIN, int(self.width() * 0.7))
        self.left_panel.setFixedWidth(int(min(max(width, self.PANEL_MIN), hi)))

    def eventFilter(self, obj, ev) -> bool:
        if obj is getattr(self, "left_panel", None) or obj is getattr(self, "slider_area", None):
            if ev.type() in (QtCore.QEvent.Resize, QtCore.QEvent.Show, QtCore.QEvent.Move):
                self._place_slider_divider()
            return False
        if obj is not self.plot.viewport():
            return super().eventFilter(obj, ev)
        t = ev.type()
        vp = self.plot.viewport()
        if t == QtCore.QEvent.MouseButtonPress and ev.button() == QtCore.Qt.LeftButton \
                and self._in_axis_strip(ev.position()):
            self._resize_from = (ev.globalPosition().x(), self.left_panel.width())
            vp.grabMouse()                      # keep receiving moves/release outside the plot
            return True                                   # not a plot pan
        if t == QtCore.QEvent.MouseMove:
            if self._resize_from is not None:
                x0, w0 = self._resize_from
                self._set_panel_width(w0 + ev.globalPosition().x() - x0)
                return True
            if self._in_axis_strip(ev.position()):
                vp.setCursor(QtCore.Qt.SizeHorCursor)
            elif vp.cursor().shape() == QtCore.Qt.SizeHorCursor:
                vp.unsetCursor()
        elif t == QtCore.QEvent.MouseButtonRelease and self._resize_from is not None:
            self._resize_from = None
            vp.releaseMouse()
            return True
        elif t == QtCore.QEvent.Enter and self._in_axis_strip(ev.position()):
            vp.setCursor(QtCore.Qt.SizeHorCursor)
        elif t == QtCore.QEvent.Leave and self._resize_from is None \
                and vp.cursor().shape() == QtCore.Qt.SizeHorCursor:
            vp.unsetCursor()
        return super().eventFilter(obj, ev)

    # ---- text changes -------------------------------------------------------------------
    def _on_text_changed(self) -> None:
        if self._internal:
            return
        self._merge = False
        self._text_timer.start()

    # ---- files ---------------------------------------------------------------------------
    def _saved_text(self) -> str:
        """Editor text plus one footer comment line with the colours/visibility of lines that have a circle."""
        ed = self.editor
        text = ed.toPlainText()
        entries = []
        for i, d in enumerate(ed.datas()):
            if d.plottable:
                entries.append(f"{i + 1}={'' if d.visible else '-'}{d.color.upper()}")
        if entries:
            text += ("\n" if text else "") + COLOR_FOOTER + " " + " ".join(entries)
        return text

    def save_file(self) -> bool:
        """Ctrl+S: always ask where to save (save-as), write the editor text as UTF-8.
        Returns True only if the file was written."""
        ed = self.editor
        path, _ = W.QFileDialog.getSaveFileName(self, "Save expressions", self._last_path,
                                                "Text files (*.txt)")
        if path:
            if not os.path.splitext(path)[1]:
                path += ".txt"
            try:
                with open(path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(self._saved_text())
                self._last_path = path
                ed.document().setModified(False)
                return True
            except OSError as err:
                W.QMessageBox.warning(self, "Save failed", f"Could not save {path}:\n{err.strerror or err}")
            finally:
                ed.setFocus()
        else:
            ed.setFocus()
        return False

    def _unsaved_prompt(self, text: str):
        """Build the unsaved-changes prompt (not shown). Don't Save is the default (Enter),
        Escape means Cancel. Shared by Ctrl+O and quitting."""
        B = W.QMessageBox.StandardButton
        box = W.QMessageBox(W.QMessageBox.Icon.Question, "Unsaved changes", text,
                            B.Save | B.Discard | B.Cancel, self)
        box.button(B.Discard).setText("Don't Save")
        box.setDefaultButton(B.Discard)
        box.setEscapeButton(B.Cancel)
        return box

    def _ask_unsaved(self, text: str):
        """Show the unsaved-changes prompt. Returns Save, Discard (Don't Save) or Cancel."""
        B = W.QMessageBox.StandardButton
        box = self._unsaved_prompt(text)
        box.exec()
        clicked = box.clickedButton()
        ans = box.standardButton(clicked) if clicked is not None else B.Cancel
        box.deleteLater()
        return ans

    def _may_discard(self, text: str) -> bool:
        """True if it is OK to drop the current contents: nothing unsaved, or the user chose
        Don't Save, or chose Save and the save succeeded."""
        ed = self.editor
        if not (ed.document().isModified() and ed.toPlainText().strip()):
            return True
        ans = self._ask_unsaved(text)
        ed.setFocus()
        B = W.QMessageBox.StandardButton
        if ans == B.Discard:
            return True
        if ans == B.Save:
            return self.save_file()
        return False                                       # Cancel / closed

    def closeEvent(self, event) -> None:
        """Window close button / i3 kill: ask about unsaved changes first."""
        if self._may_discard("Save changes before quitting?"):
            super().closeEvent(event)
        else:
            event.ignore()

    def open_file(self) -> None:
        """Ctrl+O: load a text file, replacing the editor contents as one undo step."""
        ed = self.editor
        if not self._may_discard("Save changes before opening another file?"):
            return
        path, _ = W.QFileDialog.getOpenFileName(self, "Open expressions", self._last_path,
                                                "Text files (*.txt);;All files (*)")
        if path:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    text = f.read()
            except (OSError, UnicodeDecodeError) as err:
                W.QMessageBox.warning(self, "Open failed", f"Could not open {path}:\n{err}")
            else:
                self._last_path = path
                text = text.replace("\r\n", "\n").replace("\r", "\n")
                if text.endswith("\n"):
                    text = text[:-1]                   # a trailing newline is not an extra empty line
                text, saved = split_color_footer(text)
                doc = ed.document()
                c = ed.textCursor()
                c.beginEditBlock()                         # replacement + auto sliders = one undo step
                c.select(QtGui.QTextCursor.Document)
                c.insertText(text)
                for b in ed._blocks():                 # loaded lines get fresh colours
                    b.setUserData(None)
                ed.ensure_data()
                for n, (col, vis) in saved.items():    # colours/visibility from the footer
                    blocks = list(ed._blocks())
                    if 0 <= n < len(blocks):
                        d = blocks[n].userData()
                        d.color, d.visible = col, vis
                ed.vim.clamp_cursor()
                try:
                    self._on_commit()                  # refresh + sliders for undefined variables
                finally:
                    c.endEditBlock()
                doc.setModified(False)
        ed.setFocus()

    def _place_slider_divider(self) -> None:
        """Gutter divider continued from the top of the slider panel to the bottom of the window."""
        d = self.slider_divider
        area = self.slider_area
        if area.isHidden():
            d.hide()
            return
        top = area.geometry().top()
        d.setGeometry(GUTTER_W - 1, top, 1, self.left_panel.height() - top)
        d.show()
        d.raise_()

    def _on_commit(self) -> None:
        """Enter / leaving insert mode: parse now and create sliders for undefined variables."""
        self._text_timer.stop()
        self.refresh()
        wanted: dict[str, int] = {}
        for i, row in enumerate(self.parsed):
            for name in row.undefined:
                wanted.setdefault(name, i)
        if wanted:
            self.editor.qdoc.begin()
            for name, i in sorted(wanted.items(), key=lambda kv: -kv[1]):
                self.editor.qdoc.insert_line(i, f"{name} = 1")
            self.editor.qdoc.end()
            self.refresh()

    # ---- sliders -----------------------------------------------------------------------
    def _sync_sliders(self) -> None:
        wanted = [(i, r) for i, r in enumerate(self.parsed) if r.kind == "var" and r.base]
        names = [r.name for _, r in wanted]
        for name in list(self.slider_rows):
            if name not in names:
                sr = self.slider_rows.pop(name)
                self._ranges[name] = sr.slider_range()
                self.slider_box.removeWidget(sr)
                sr.hide()
                sr.setParent(None)
                sr.deleteLater()
        for pos, (i, r) in enumerate(wanted):
            sr = self.slider_rows.get(r.name)
            if sr is None:
                sr = SliderRow(r.name, self._ranges.get(r.name, (-10.0, 10.0)))
                sr.moved.connect(self._on_slide)
                sr.pressed.connect(lambda: setattr(self, "_merge", False))
                sr.released.connect(lambda: setattr(self, "_merge", False))
                sr.range_edited.connect(self._on_range)
                self.slider_rows[r.name] = sr
            self.slider_box.removeWidget(sr)
            self.slider_box.insertWidget(pos + 1, sr)          # keep the order of the definitions
            sr.show()
            sr.line = i
            sr.show_value(r.value)
        n = len(self.slider_rows)
        self.slider_area.setVisible(n > 0)
        self._place_slider_divider()
        self.slider_area.setFixedHeight(min(n * 28 + 4, 170))

    def _on_slide(self, sr: SliderRow) -> None:
        """Slider moved: update the number in the variable's line, then redraw (no re-parse)."""
        v = sr.value()
        self.values[sr.name] = v
        b = self.editor.document().findBlockByNumber(sr.line)
        old = b.text()
        i = old.find("#")
        tail = old[len(old[:i].rstrip()):] if i >= 0 else ""      # keep a trailing comment
        self._internal = True
        try:
            self.editor.set_line_text(sr.line, f"{sr.name} = {v:g}{tail}", merge=self._merge)
        finally:
            self._internal = False
        self._merge = True
        self.redraw()

    def _on_range(self, sr: SliderRow) -> None:
        lo, hi = sr.slider_range()
        sr.lo.setText(f"{lo:g}")
        sr.hi.setText(f"{hi:g}")
        sr.show_value(min(max(self.values.get(sr.name, 0.0), lo), hi))

    # ---- view changes ---------------------------------------------------------------
    def _on_view_changed(self, *_) -> None:
        if self._view_timer.isActive():
            self._view_pending = True       # trailing call once the throttle interval ends
            return
        self._view_timer.start()
        self._resample_if_needed()

    def _view_timer_done(self) -> None:
        if self._view_pending:
            self._view_pending = False
            self._view_timer.start()
            self._resample_if_needed()

    def _view_state(self):
        (x0, x1), (y0, y1) = self.vb.viewRange()
        return x0, x1, y0, y1, self.vb.width()

    def _resample_if_needed(self) -> None:
        """Skip if the visible area is still inside the padded sampled area at a similar scale."""
        if self._sampled is not None:
            x0, x1, y0, y1, px = self._view_state()
            sx0, sx1, sy0, sy1, spx = self._sampled
            w, h = x1 - x0, y1 - y0
            sw, sh = sx1 - sx0, sy1 - sy0
            inside = (sx0 - PAD * sw <= x0 and x1 <= sx1 + PAD * sw
                      and sy0 - PAD * sh <= y0 and y1 <= sy1 + PAD * sh)
            same_scale = (abs(w / sw - 1) <= SCALE_TOL and abs(h / sh - 1) <= SCALE_TOL
                          and abs(px / spx - 1) <= SCALE_TOL)
            if inside and same_scale:
                return
        self.redraw()

    # ---- evaluation + drawing ------------------------------------------------------------
    def refresh(self) -> None:
        """Re-parse every line, update line data / colours / sliders, then redraw."""
        self._text_timer.stop()
        datas = self.editor.datas()
        self.parsed = engine.analyze(self.editor.lines())
        self.values = engine.slider_values(self.parsed)
        for d, row in zip(datas, self.parsed):
            d.kind = row.kind
            d.error = row.error + ("  \u2013 press Enter to add a slider" if row.undefined else "") \
                if row.kind == "error" else ""
            d.missing = bool(d.error) and bool(row.undefined) and row.error.startswith("undefined:")
        self._internal = True        # re-highlighting makes Qt emit textChanged; it is not a user edit
        try:
            self.editor.refresh_highlight()
        finally:
            self._internal = False
        self._sync_sliders()
        self.redraw()

    def redraw(self) -> None:
        """Re-evaluate with current slider values and the current view range."""
        self._sampled = self._view_state()
        (x0, x1), (y0, y1) = self.vb.viewRange()
        w, h = x1 - x0, y1 - y0
        # padded ranges: one view width/height beyond each edge, same density as the visible part
        px0, px1 = x0 - PAD * w, x1 + PAD * w
        py0, py1 = y0 - PAD * h, y1 + PAD * h
        n = int(self.vb.width() * (1 + 2 * PAD)) + 2
        datas = self.editor.datas()
        failed = False
        for d, row in zip(datas, self.parsed):
            data, msg = None, ""
            try:
                data, msg = self._evaluate_row(row, self.values, px0, px1, n, py0, py1)
            except Exception as ex:                  # never let one row's evaluation escape
                data, msg = None, ""
                d.error = f"can't evaluate this ({type(ex).__name__})"
                d.missing = False
                failed = True
            d.msg = msg
            self._set_data(d, row, data if d.visible else None)
        self._internal = True        # margin changes emit textChanged; not a user edit
        try:
            self.editor.set_result_rows([bool(d.msg) for d in datas])
        finally:
            self._internal = False
        live = {d.uid for d in datas}
        for uid in [u for u in self.items if u not in live]:      # lines that no longer exist
            self.plot.removeItem(self.items.pop(uid))
            self.drawn.pop(uid, None)
        if failed:                                   # show the failed row in red
            self._internal = True
            try:
                self.editor.refresh_highlight()
            finally:
                self._internal = False
        self.editor.gutter.update()
        self.editor.viewport().update()

    @staticmethod
    def _evaluate_row(row: engine.Row, values, px0, px1, n, py0, py1):
        """(plot data, result text) for one parsed row."""
        if row.kind == "curve":
            return engine.sample_curve(row, values, px0, px1, n, py0, py1), ""
        if row.kind == "vline":
            try:
                xv = engine.eval_scalar(row, values)
            except ValueError:
                xv = float("nan")
            if np.isfinite(xv):
                return (np.array([xv, xv]), np.array([min(py0, py1), max(py0, py1)])), ""
            return None, ""
        if row.kind == "points":
            return engine.eval_points(row, values), ""
        if row.kind == "calc" or (row.kind == "var" and not row.base):
            try:
                return None, engine.format_number(engine.eval_scalar(row, values))
            except ValueError as ex:
                return None, str(ex)
        return None, ""

    def _set_data(self, d: LineData, row: engine.Row, data) -> None:
        if data is None:
            self.drawn.pop(d.uid, None)
            if d.uid in self.items:
                self.items[d.uid].hide()
            return
        self.drawn[d.uid] = data
        item = self.items.get(d.uid)
        if item is None:
            item = self.items[d.uid] = pg.PlotDataItem(connect="finite")
            self.plot.addItem(item, ignoreBounds=True)
        if row.kind == "points":
            item.setData(*data, pen=None, symbol="o", symbolSize=10,
                         symbolBrush=pg.mkBrush(d.color), symbolPen=pg.mkPen(PLOT_BG, width=1))
        else:
            item.setData(*data, pen=pg.mkPen(d.color, width=2.5), symbol=None, connect="finite")
        item.show()

    # ---- hover ----------------------------------------------------------------------
    def _on_mouse(self, scene_pos) -> None:
        if self.vb.sceneBoundingRect().contains(scene_pos):
            p = self.vb.mapSceneToView(scene_pos)
            self.hover_at(p.x(), p.y())
        else:
            self._hide_hover()

    def _hide_hover(self) -> None:
        self.dot.hide()
        self.label.hide()

    def hover_at(self, x: float, y: float):
        """Snap to the nearest visible curve/point under data position (x, y).
        Shows a dot and a coordinate label; returns (line number, hx, hy) or None."""
        (x0, x1), (y0, y1) = self.vb.viewRange()
        sx = (x1 - x0) / max(self.vb.width(), 1)
        sy = (y1 - y0) / max(self.vb.height(), 1)
        datas = self.editor.datas()
        cands = [(i, *self.drawn[d.uid]) for i, d in enumerate(datas) if d.uid in self.drawn]
        hit = engine.nearest_hit(cands, x, y, sx, sy)
        if hit is None:
            self._hide_hover()
            return None
        i, hx, hy = hit
        color = datas[i].color
        self.dot.setData([hx], [hy], brush=pg.mkBrush(color))
        self.label.setText(f"({_fmt(hx)}, {_fmt(hy)})", color=color)
        self.label.border = pg.mkPen(color)
        flip = hx > x0 + 0.75 * (x1 - x0)
        self.label.setAnchor((1, 1) if flip else (0, 1))
        self.label.setPos(hx + (-8 if flip else 8) * sx, hy + 8 * sy)
        self.dot.show()
        self.label.show()
        return hit


def _fmt(v: float) -> str:
    return "0" if abs(v) < 1e-9 else f"{v:.4g}"
