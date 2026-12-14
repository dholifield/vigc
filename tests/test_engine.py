import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engine import (analyze, break_jumps, eval_points, eval_scalar, format_number,
                    nearest_hit, sample_curve, slider_values)


def one(text, *others):
    return analyze([text, *others])[0]


def curve_y(rows, i, xs, **values):
    vals = {**slider_values(rows), **values}
    return np.asarray(rows[i].fn(np.asarray(xs, float), *[vals[p] for p in rows[i].params]))


# ---- parsing ---------------------------------------------------------------

@pytest.mark.parametrize("text, x, expected", [
    ("y = x^2", 3, 9),
    ("x^2", 3, 9),
    ("2x", 3, 6),
    ("2x^2", 3, 18),
    ("sin x", math.pi / 2, 1),
    ("sin(pi x)", 0.5, 1),
    ("sqrt(x)", 16, 4),
    ("abs(x)", -3, 3),
    ("e^x", 0, 1),
    ("ln(x)", math.e, 1),
    ("log10(x)", 1000, 3),
    ("exp(x)", 1, math.e),
    ("floor(x)", 2.7, 2),
    ("ceil(x)", 2.2, 3),
    ("(x+1)(x-1)", 3, 8),
    ("y = 2.5x", 2, 5),
    ("x(x+1)", 2, 6),
    ("atan(x)", 1, math.pi / 4),
    ("tanh(x)", 0, 0),
])
def test_curve_parsing(text, x, expected):
    r = one(text)
    assert r.kind == "curve", r.error
    assert curve_y([r], 0, [x])[0] == pytest.approx(expected)


def test_constant_curve():
    r = one("y = 3")
    assert r.kind == "curve"
    xs, ys = sample_curve(r, {}, -5, 5, 50, -5, 5)
    assert np.all(ys == 3)


# ---- calculator rows ---------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("2^10/3", 1024 / 3),
    ("sqrt(2)*pi", math.sqrt(2) * math.pi),
    ("2 + 3 * 4", 14),
    ("sin(pi/2)", 1),
    ("2pi", 2 * math.pi),
    ("3(4+1)", 15),
])
def test_calculator(text, expected):
    r = one(text)
    assert r.kind == "calc", r.error
    assert eval_scalar(r, {}) == pytest.approx(expected)


def test_number_format():
    assert format_number(1024 / 3) == "341.3333333"
    assert format_number(1024) == "1024"
    assert format_number(float("inf")) == "undefined"


def test_calc_errors():
    assert one("1/0").kind == "error"
    assert one("sqrt(-1)").kind == "calc"          # parses ...
    with pytest.raises(ValueError):                # ... but isn't a real number
        eval_scalar(one("sqrt(-1)"), {})


# ---- variables, sliders ---------------------------------------------------------

def test_variable_and_slider_use():
    rows = analyze(["y = a*sin(b x)", "a = 2", "b = 1"])
    assert rows[1].kind == rows[2].kind == "var" and rows[1].base
    assert slider_values(rows) == {"a": 2.0, "b": 1.0}
    assert rows[0].params == ("a", "b")
    assert curve_y(rows, 0, [math.pi / 2])[0] == pytest.approx(2)
    assert curve_y(rows, 0, [math.pi / 2], a=5)[0] == pytest.approx(5)   # live slider change


def test_undefined_variable_is_reported():
    r = one("y = a*x")
    assert r.kind == "error" and r.undefined == ("a",)
    assert "undefined" in r.error
    r = analyze(["y = a*x", "a = 1"])[0]
    assert r.kind == "curve" and not r.error


def test_derived_variable():
    rows = analyze(["b = 2a", "a = 3", "b + 1"])
    assert rows[0].kind == "var" and not rows[0].base
    vals = slider_values(rows)
    assert eval_scalar(rows[0], vals) == 6
    assert eval_scalar(rows[2], vals) == 7
    vals["a"] = 10
    assert eval_scalar(rows[2], vals) == 21


def test_reserved_and_duplicate_names():
    assert one("x = 3").kind == "vline"          # x = ... is a vertical line, not a variable
    assert one("e = 3").kind == "error"
    rows = analyze(["a = 1", "a = 2"])
    assert rows[0].kind == "var" and rows[1].kind == "error"


# ---- user functions & dependencies ---------------------------------------------------

def test_function_definition_and_use():
    rows = analyze(["f(x) = x^2 + 1", "f(x-2)", "y = f(x)*a", "a = 3", "f(2)"])
    assert rows[0].kind == "func"
    assert curve_y(rows, 1, [3])[0] == pytest.approx(2)
    assert curve_y(rows, 2, [2])[0] == pytest.approx(15)
    assert rows[4].kind == "calc" and eval_scalar(rows[4], {}) == 5


def test_definition_order_does_not_matter():
    rows = analyze(["y = f(x)", "f(x) = g(x) + 1", "g(t) = 2t"])
    assert [r.kind for r in rows] == ["curve", "func", "func"]
    assert curve_y(rows, 0, [3])[0] == 7


def test_function_with_slider_inside():
    rows = analyze(["f(x) = a x", "y = f(x)", "a = 4"])
    assert rows[0].kind == "func" and rows[1].kind == "curve"
    assert rows[1].params == ("a",)
    assert curve_y(rows, 1, [2])[0] == 8


def test_function_with_two_parameters():
    rows = analyze(["h(u, v) = u + 2v", "h(1, 2)"])
    assert eval_scalar(rows[1], {}) == 5


def test_function_wrong_argument_count_is_error_not_crash():
    rows = analyze(["f(x) = x", "f(1, 2)", "y = x"])
    assert rows[1].kind == "error"
    assert rows[2].kind == "curve"


def test_cycles_are_detected_and_isolated():
    rows = analyze(["a = b", "b = a", "f(x) = g(x)", "g(x) = f(x)", "c = c + 1", "y = a*x", "y = x"])
    assert [r.kind for r in rows[:5]] == ["error"] * 5
    assert all("circular" in r.error for r in rows[:5])
    assert rows[5].kind == "error"          # uses an invalid variable
    assert rows[6].kind == "curve"          # unrelated row unaffected


def test_function_cannot_use_x_unless_parameter():
    assert analyze(["f(t) = x*t"])[0].kind == "error"


# ---- points --------------------------------------------------------------------------

def test_single_point():
    r = one("(1, 2)")
    assert r.kind == "points"
    xs, ys = eval_points(r, {})
    assert list(xs) == [1] and list(ys) == [2]


def test_point_with_expressions_and_sliders():
    rows = analyze(["(a, f(a))", "f(x) = x^2/4", "a = 2"])
    assert rows[0].kind == "points" and rows[0].params == ("a",)
    xs, ys = eval_points(rows[0], {"a": 2.0})
    assert (xs[0], ys[0]) == (2, 1)
    xs, ys = eval_points(rows[0], {"a": 4.0})
    assert (xs[0], ys[0]) == (4, 4)


def test_point_list():
    r = one("(1,2), (3,4), (5, 6)")
    assert r.kind == "points"
    xs, ys = eval_points(r, {})
    assert list(xs) == [1, 3, 5] and list(ys) == [2, 4, 6]


@pytest.mark.parametrize("bad", ["(1, 2, 3)", "(x, 1)", "y = (1, 2)", "a = (1, 2)", "(1, y)"])
def test_bad_points(bad):
    assert one(bad).kind == "error"


# ---- asymptotes / sampling ------------------------------------------------------------

def no_vertical_flip(ys, view_h):
    """True if no drawn segment goes from one side of zero to the other across the whole view."""
    a, b = ys[:-1], ys[1:]
    with np.errstate(invalid="ignore"):
        return not np.any((np.abs(b - a) > view_h) & (np.sign(a) != np.sign(b)))


def test_tan_breaks_at_asymptotes():
    r = one("tan(x)")
    xs, ys = sample_curve(r, {}, -10, 10, 800, -7.5, 7.5)
    nan_count = int(np.isnan(ys).sum())
    assert nan_count >= 6                              # asymptotes at +-pi/2, +-3pi/2, +-5pi/2 (+-7pi/2)
    assert no_vertical_flip(ys, 15)


def test_reciprocal_breaks_and_not_continuous_curve():
    r = one("1/x")
    xs, ys = sample_curve(r, {}, -5, 5, 801, -5, 5)
    assert np.isnan(ys).any()
    assert no_vertical_flip(ys, 10)


def test_smooth_curve_not_broken():
    r = one("sin(x)")
    xs, ys = sample_curve(r, {}, -10, 10, 800, -2, 2)
    assert not np.isnan(ys).any()


def test_non_finite_become_nan_and_sqrt_domain():
    r = one("sqrt(x)")
    xs, ys = sample_curve(r, {}, -4, 4, 81, -3, 3)
    assert np.isnan(ys[xs < 0]).all() and np.isfinite(ys[xs >= 0]).all()
    r = one("log(x)")
    xs, ys = sample_curve(r, {}, -1, 1, 41, -3, 3)
    assert np.isnan(ys[xs <= 0]).all()


def test_break_jumps_direct():
    xs = np.arange(6.0)
    ys = np.array([1.0, 2.0, 100.0, -100.0, -2.0, np.inf])
    nx, ny = break_jumps(xs, ys, 10)
    assert len(nx) == len(xs) + 1
    assert np.isnan(ny[3]) and np.isnan(ny[-1])


def test_huge_values_are_clipped():
    r = one("1/x^2")
    xs, ys = sample_curve(r, {}, -1, 1, 1001, -5, 5)
    assert np.nanmax(ys) <= 5 + 20 * 10


# ---- errors ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad", [
    "sin(", "2 +", "y = ", "f(x) =", "x +* 3", "y = x <= 2", "x == 3", "a b = 3", "3!",
    "__import__('os')", "x.__class__", "().__class__", "foo bar(", "y = x = 2", "1 +",
])
def test_invalid_rows_give_error_and_do_not_raise(bad):
    r = one(bad)
    assert r.kind == "error" and r.error


def test_bad_row_does_not_block_others():
    rows = analyze(["sin(", "y = x^2", "garbage ))", "2+2"])
    assert [r.kind for r in rows] == ["error", "curve", "error", "calc"]


def test_empty_and_whitespace():
    assert one("").kind == "empty"
    assert one("   ").kind == "empty"


def test_no_code_execution():
    r = one("open('/tmp/pwned', 'w')")
    assert r.kind != "points"
    assert not Path("/tmp/pwned").exists()


# ---- hover snapping ---------------------------------------------------------------------

def test_nearest_hit_snaps_to_curve():
    xs = np.linspace(-5, 5, 101)
    ys = xs ** 2
    # 1 pixel = 0.05 units; mouse 0.2 units (4 px) above the curve at x=2
    hit = nearest_hit([("c", xs, ys)], 2.0, 4.2, 0.05, 0.05)
    assert hit is not None and hit[0] == "c"
    assert hit[1] == pytest.approx(2.0, abs=0.1) and hit[2] == pytest.approx(hit[1] ** 2, abs=0.05)
    assert nearest_hit([("c", xs, ys)], 2.0, 8.0, 0.05, 0.05) is None   # too far away


def test_nearest_hit_points_and_priority():
    cands = [("curve", np.array([0.0, 10.0]), np.array([0.0, 0.0])),
             ("pt", np.array([5.0]), np.array([0.2]))]
    key, x, y = nearest_hit(cands, 5.0, 0.15, 0.1, 0.1)
    assert key == "pt" and (x, y) == (5.0, 0.2)
    assert nearest_hit(cands, 5.0, 3.0, 0.1, 0.1) is None


def test_nearest_hit_skips_nan_gaps():
    xs = np.array([0.0, 1.0, 1.0, 4.0, 5.0])
    ys = np.array([0.0, 0.0, np.nan, 0.0, 0.0])
    assert nearest_hit([("c", xs, ys)], 2.5, 0.0, 0.1, 0.1) is None     # inside the gap
    assert nearest_hit([("c", xs, ys)], 0.5, 0.0, 0.1, 0.1) is not None


# ---- vertical lines -------------------------------------------------------------------

@pytest.mark.parametrize("text", ["x = 2", "x = -3", "x=pi", "x = 2a", "x = f(1)"])
def test_vertical_lines_are_parsed(text):
    rows = analyze([text, "a = 3", "f(x) = x + 1"])
    assert rows[0].kind == "vline", rows[0].error
    assert not rows[0].base


def test_vertical_line_values_and_sliders():
    rows = analyze(["x = 2", "x = a", "x = f(1)", "a = 3", "f(x) = x + 1"])
    vals = slider_values(rows)
    assert eval_scalar(rows[0], vals) == 2
    assert eval_scalar(rows[1], vals) == 3
    assert eval_scalar(rows[2], vals) == 2
    vals["a"] = -4
    assert eval_scalar(rows[1], vals) == -4


def test_x_equals_is_not_a_variable_definition():
    rows = analyze(["x = 2", "y = x", "a = x + 1"])
    assert rows[0].kind == "vline"
    assert rows[1].kind == "curve"                 # x is still the curve variable
    assert rows[2].kind == "error"                 # x can't be used as a value elsewhere


@pytest.mark.parametrize("bad, msg", [("x = y", "x = f(y) not supported"), ("x = y + 1", "x = f(y) not supported"),
                                      ("x = x + 1", "can't depend on x"), ("x = ", "missing")])
def test_bad_vertical_lines(bad, msg):
    r = one(bad)
    assert r.kind == "error" and msg in r.error


def test_vertical_line_undefined_variable_reported_for_auto_slider():
    r = one("x = a")
    assert r.kind == "error" and r.undefined == ("a",)
    rows = analyze(["x = a", "a = 1"])
    assert rows[0].kind == "vline" and [r.text for r in rows if r.base] == ["a = 1"]


def test_hover_on_vertical_line_snaps_to_mouse_y():
    xs, ys = np.array([2.0, 2.0]), np.array([-7.0, 7.0])
    hit = nearest_hit([("v", xs, ys)], 2.1, 3.3, 0.03, 0.02)
    assert hit is not None and hit[1] == pytest.approx(2.0) and hit[2] == pytest.approx(3.3)
    assert nearest_hit([("v", xs, ys)], 4.0, 3.3, 0.03, 0.02) is None


# ---- comments ---------------------------------------------------------------------------

def test_comment_only_line_is_empty_not_an_error():
    for text in ["# constants", "   # indented", "#", "#y = x^2", "# sin("]:
        r = one(text)
        assert r.kind == "empty" and not r.error, text


def test_trailing_comment_is_ignored():
    r = one("y = x # a note")
    assert r.kind == "curve" and curve_y([r], 0, [3])[0] == 3
    rows = analyze(["a = 2 # slider", "b = a*2  #double", "2^3 # eight", "(1, 2) # point", "x = 4 # line",
                    "f(x) = x + 1 # fn", "f(1)"])
    assert [r.kind for r in rows] == ["var", "var", "calc", "points", "vline", "func", "calc"]
    assert rows[0].base and rows[0].value == 2
    assert eval_scalar(rows[2], {}) == 8


def test_comment_hides_invalid_text_but_expression_part_still_validated():
    assert one("y = sin( # unbalanced").kind == "error"      # the expression part is "y = sin("
    assert one("y = x # sin(").kind == "curve"
    assert one("a = # nothing").kind == "error"
