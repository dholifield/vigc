"""The gap after the gutter divider matches the gap between a colour circle and the divider."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ui  # noqa: E402
from test_ui import make, esc, keys, _app  # noqa: E402


def test_gap_after_divider_matches_gap_before_it():
    w = make("y = x", "a = 2")
    w.editor.setFocus()
    esc(w)
    keys(w, "j")                      # cursor off the first line so its block doesn't touch the text start
    _app.processEvents()
    img = w.grab().toImage()
    bg = ui.PANEL_BG.lower()
    colour = w.editor.document().firstBlock().userData().color.lower()
    rows = [y for y in range(img.height()) if img.pixelColor(13, y).name() == colour]
    assert rows
    row = rows[len(rows) // 2]        # middle of the first circle
    div = next(x for x in range(img.width()) if img.pixelColor(x, row).name() == ui.DIVIDER.lower())
    circle_right = max(x for x in range(div) if img.pixelColor(x, row).name() != bg)
    before = div - circle_right - 1
    # left edge of the first character cell = left edge of the NORMAL block on that character
    ed = w.editor
    keys(w, "k")
    _app.processEvents()
    text_left = ed.viewport().geometry().x() + ed.cursorRect().left()
    after = text_left - div - 1
    assert before == after == 5, (before, after)
