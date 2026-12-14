"""Render the app headlessly with example lines and save screenshot.png.
Run from the project folder:  QT_QPA_PLATFORM=offscreen python tests/make_screenshot.py"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6 import QtWidgets  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from ui import GraphCalc  # noqa: E402

EXAMPLES = ["y = a*sin(b x)", "a = 2", "b = 1", "tan(x)", "f(x)=x^2/4", "f(x-2)",
            "(1, f(1))", "2^10/3", "x = a", "x = -3", "# a comment", "y = sin("]

app = QtWidgets.QApplication([])
app.setStyle("Fusion")
w = GraphCalc(EXAMPLES)
w.resize(1100, 700)
w.show()
app.processEvents()
w.redraw()
QTest.keyClick(w.editor, Qt.Key_Escape)       # leave insert mode: commits and shows NORMAL
app.processEvents()
w.hover_at(1.0, 1.9)                          # near y = 2 sin(x) at x = 1
app.processEvents()
out = ROOT / "screenshot.png"
w.grab().save(str(out))
print("saved", out)
