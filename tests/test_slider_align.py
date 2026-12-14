"""Slider variable labels centred on the gutter circles, and the divider continued through the slider panel."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ui  # noqa: E402
from test_ui import make, _app  # noqa: E402

BG = ui.PANEL_BG.lower()


def lum(c):
    return c.red() + c.green() + c.blue()


def ink_centre_x(img, x0, x1, y0, y1):
    bg = lum(img.pixelColor(0, y0))
    tot = wsum = 0.0
    for y in range(y0, y1):
        for x in range(x0, x1):
            d = lum(img.pixelColor(x, y)) - bg
            if d > 30:
                tot += d
                wsum += d * x
    return wsum / tot


def circle_centre_x(img):
    for y in range(img.height()):
        xs = [x for x in range(ui.GUTTER_W - 1) if img.pixelColor(x, y).name() != BG]
        if len(xs) >= 12:
            rows = []
            yy = y
            while yy < img.height():
                xs2 = [x for x in range(ui.GUTTER_W - 1) if img.pixelColor(x, yy).name() != BG]
                if not xs2:
                    break
                rows.append((xs2[0], xs2[-1]))
                yy += 1
            widest = max(rows, key=lambda r: r[1] - r[0])
            return (widest[0] + widest[1]) / 2
    raise AssertionError("no circle")


def test_slider_letters_are_centred_on_the_gutter_circles():
    w = make("y = a*sin(b x)", "a = 2", "b = 1", "c = 3", "y = c")
    w.resize(1100, 700)
    _app.processEvents()
    img = w.grab().toImage()
    cc = circle_centre_x(img)
    top = w.slider_area.geometry().top()
    for name, sr in w.slider_rows.items():
        lab = sr.label
        y0 = lab.mapTo(w, lab.rect().topLeft()).y()
        lc = ink_centre_x(img, 0, ui.GUTTER_W - 1, y0, y0 + lab.height())
        assert abs(lc - cc) <= 1, (name, lc, cc)
        assert sr.lo.mapTo(w, sr.lo.rect().topLeft()).x() == ui.LEFT_W + 3   # same gap as the editor text


def test_divider_continues_through_slider_panel_to_the_bottom():
    w = make("y = a x", "a = 2", "b = 1", "y = b")
    w.resize(1100, 700)
    _app.processEvents()
    img = w.grab().toImage()
    x = ui.GUTTER_W - 1
    top = w.slider_area.geometry().top()
    missing = [y for y in range(top, img.height()) if img.pixelColor(x, y).name() not in (ui.DIVIDER.lower(),)]
    # the horizontal separator crosses the divider: it may paint its own pixel there
    missing = [y for y in missing if img.pixelColor(x, y).name() != ui.SEPARATOR.lower()]
    assert not missing, missing
    assert img.pixelColor(x, img.height() - 1).name() == ui.DIVIDER.lower()
    assert img.pixelColor(x, top).name() in (ui.DIVIDER.lower(), ui.SEPARATOR.lower())


def test_no_divider_when_there_are_no_sliders():
    w = make("y = x")
    _app.processEvents()
    assert w.slider_divider.isHidden()
