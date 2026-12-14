#!/usr/bin/env python3
"""GraphCalc - a small Desmos-style graphing calculator. Run: python graphcalc.py"""
import sys

from PySide6 import QtWidgets

from ui import GraphCalc


def main() -> int:
    app = QtWidgets.QApplication(sys.argv)
    app.setStyle("Fusion")      # consistent widget drawing, independent of the system theme
    win = GraphCalc()
    win.show()
    win.editor.setFocus()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
