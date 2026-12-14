"""Render candidate line-colour palettes on the app's dark plot background: palettes.png
Run from the project folder:  QT_QPA_PLATFORM=offscreen python tests/make_palettes.py"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402
import pyqtgraph as pg  # noqa: E402

from ui import PALETTES, PLOT_BG  # noqa: E402

CANDIDATES = [  # (number, title, key in PALETTES)
    (1, "Desmos-like (brightened)", "desmos"),
    (2, "Catppuccin Mocha", "catppuccin"),
    (3, "Tokyo Night", "tokyo_night"),
    (4, "Gruvbox Dark", "gruvbox"),
    (5, "Nord", "nord"),
    (6, "Dracula", "dracula"),
    (7, "One Dark", "one_dark"),
    (8, "Rose Pine", "rose_pine"),
]
CURVES = [lambda x: np.sin(x), lambda x: np.cos(x), lambda x: 0.12 * x * x - 3,
          lambda x: 0.35 * x, lambda x: np.sin(2 * x) * 1.5 + 1.5, lambda x: -np.cos(0.5 * x) - 1.5]

app = QtWidgets.QApplication([])
PW, PH, SW, GAP, TOP = 380, 230, 150, 14, 34
COLS, ROWS = 2, 4
cell_w, cell_h = PW + SW + GAP, PH + TOP + GAP
img_w, img_h = COLS * cell_w + GAP, ROWS * cell_h + GAP + 10

out = QtGui.QImage(img_w, img_h, QtGui.QImage.Format_RGB32)
out.fill(QtGui.QColor("#1e1e1e"))
p = QtGui.QPainter(out)
p.setRenderHint(QtGui.QPainter.Antialiasing)
p.setRenderHint(QtGui.QPainter.TextAntialiasing)

for n, (num, title, key) in enumerate(CANDIDATES):
    pal = PALETTES[key]
    cx = GAP + (n % COLS) * cell_w
    cy = GAP + (n // COLS) * cell_h
    f = QtGui.QFont("Sans", 13, QtGui.QFont.Bold)
    p.setFont(f)
    p.setPen(QtGui.QColor("#f0f0f0"))
    p.drawText(cx, cy + 22, f"{num}.  {title}")

    pw = pg.PlotWidget()
    pw.setBackground(PLOT_BG)
    pw.showGrid(x=True, y=True, alpha=0.25)
    pw.getPlotItem().hideButtons()
    for side in ("bottom", "left"):
        pw.getAxis(side).setPen(pg.mkPen("#2c2c2c"))
        pw.getAxis(side).setTextPen(pg.mkPen("#a0a0a0"))
    pw.setXRange(-10, 10, padding=0)
    pw.setYRange(-5, 5, padding=0)
    xs = np.linspace(-10, 10, 600)
    for col, fn in zip(pal, CURVES):
        pw.plot(xs, fn(xs), pen=pg.mkPen(col, width=2.5))
    pw.resize(PW, PH)
    pw.show()
    app.processEvents()
    p.drawImage(cx, cy + TOP, pw.grab().toImage())
    pw.hide()

    # swatches + hex codes
    sx = cx + PW + GAP
    p.fillRect(sx, cy + TOP, SW, PH, QtGui.QColor(PLOT_BG))
    for i, col in enumerate(pal):
        y = cy + TOP + 12 + i * 36
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(col))
        p.drawRoundedRect(sx + 12, y, 26, 26, 5, 5)
        p.setPen(QtGui.QColor("#e0e0e0"))
        p.setFont(QtGui.QFont("Monospace", 12))
        p.drawText(sx + 48, y + 19, col.upper())
p.end()
path = ROOT / "palettes.png"
out.save(str(path))
print("saved", path)
