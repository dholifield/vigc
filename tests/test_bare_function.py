"""Regression tests: a user function written without arguments must be an error line, never a crash."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

import engine  # noqa: E402
from test_ui import make, datas, lines, wait  # noqa: E402

DEF = "f(x)=sin(2x)-3"


@pytest.mark.parametrize("text", ["f", "f+1", "2f", "(f, 1)", "x = f", "y = f", "a = f",
                                  "g(x) = f", "y = f + x", "(f(1), f)", "f + f"])
def test_unapplied_user_function_is_an_error(text):
    row = engine.analyze([DEF, text])[-1]
    assert row.kind == "error"
    assert "needs an argument" in row.error and "f(x)" in row.error


@pytest.mark.parametrize("text,kind", [("f(x)", "curve"), ("f(2)", "calc"), ("y = f(x)", "curve"),
                                      ("x = f(1)", "vline"), ("(f(1), 2)", "points")])
def test_applied_user_function_still_works(text, kind):
    assert engine.analyze([DEF, text])[-1].kind == kind


def test_bare_function_in_the_ui_is_red_and_does_not_raise(capsys):
    w = make(DEF, "f", "f+1", "2f", "(f, 1)", "x = f", "f(2)")
    ds = datas(w)
    for i in range(1, 6):
        assert ds[i].error and not ds[i].plottable
    assert not ds[6].error and ds[6].msg.startswith("-3.7568")
    w.redraw()
    assert "Traceback" not in capsys.readouterr().err


def test_evaluation_exception_marks_row_as_error_instead_of_escaping(monkeypatch):
    w = make("2+2", "y = x")

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(engine, "eval_scalar", boom)
    monkeypatch.setattr(engine, "sample_curve", boom)
    w.redraw()                                           # must not raise
    ds = datas(w)
    assert "can't evaluate" in ds[0].error and "can't evaluate" in ds[1].error
    assert ds[0].uid not in w.drawn
