"""Saving/loading line colours and visibility in one footer comment line."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ui  # noqa: E402
from test_ui import make, esc, keys, lines, datas, _app  # noqa: E402
from test_files import ctrl, patch_dialogs  # noqa: E402
from PySide6 import QtCore  # noqa: E402


def state(w):
    return [(d.color.upper(), d.visible) for d in datas(w)]


def save_to(w, path, monkeypatch):
    patch_dialogs(monkeypatch, save=str(path))
    ctrl(w, QtCore.Qt.Key_S)
    return Path(path).read_text(encoding="utf-8")


def load_from(w, path, monkeypatch):
    patch_dialogs(monkeypatch, open_=str(path))
    ctrl(w, QtCore.Qt.Key_O)


def prepared():
    w = make("x^2", "y = 2x", "# note", "x = 0", "y = sin(x)")
    esc(w)
    w.editor.set_line_color(0, "#FFB86C")
    w.editor.toggle_line(3)                       # hide x = 0
    _app.processEvents()
    return w


def test_saved_file_has_footer_with_colours_and_hidden(tmp_path, monkeypatch):
    w = prepared()
    text = save_to(w, tmp_path / "a.txt", monkeypatch)
    body, saved = ui.split_color_footer(text)
    assert body == "x^2\ny = 2x\n# note\nx = 0\ny = sin(x)"
    st = state(w)
    entries = text.splitlines()[-1]
    assert entries.startswith("#graphcalc colors: ")
    assert f"1={st[0][0]}" in entries and f"4=-{st[3][0]}" in entries
    assert " 3=" not in entries                    # comment line has no circle


def test_round_trip_restores_colours_and_visibility(tmp_path, monkeypatch):
    w = prepared()
    before = state(w)
    p = tmp_path / "rt.txt"
    save_to(w, p, monkeypatch)
    w2 = make("y = 1")
    load_from(w2, p, monkeypatch)
    assert lines(w2) == lines(w)
    after = state(w2)
    for i in (0, 1, 3, 4):
        assert after[i] == before[i], (i, before, after)
    assert after[3][1] is False
    assert not w2.editor.document().isModified()


def test_file_without_footer_loads_as_before(tmp_path, monkeypatch):
    p = tmp_path / "plain.txt"
    p.write_text("y = x\ny = 2x\n", encoding="utf-8")
    w = make("")
    load_from(w, p, monkeypatch)
    assert lines(w) == ["y = x", "y = 2x"]
    assert all(v for _, v in state(w))


def test_comment_that_is_not_the_footer_is_kept(tmp_path, monkeypatch):
    p = tmp_path / "c.txt"
    p.write_text("y = x\n#graphcalc colours: 1=#FF5555\n#graphcalc colors: 1=#FF5555\ny = 2x\n", encoding="utf-8")
    w = make("")
    load_from(w, p, monkeypatch)
    assert lines(w) == ["y = x", "#graphcalc colours: 1=#FF5555", "#graphcalc colors: 1=#FF5555", "y = 2x"]


def test_malformed_footer_entries_are_ignored(tmp_path, monkeypatch):
    p = tmp_path / "m.txt"
    p.write_text("y = x\ny = 2x\n#graphcalc colors: 1=#FFB86C 2=blue 9=#FF5555 x=1 0=#FF5555 2=-#50FA7B\n\n",
                 encoding="utf-8")
    w = make("")
    load_from(w, p, monkeypatch)
    assert lines(w) == ["y = x", "y = 2x"]
    st = state(w)
    assert st[0] == ("#FFB86C", True)
    assert st[1] == ("#50FA7B", False)


def test_footer_only_file_loads_empty(tmp_path, monkeypatch):
    p = tmp_path / "f.txt"
    p.write_text("#graphcalc colors: 1=#FFB86C\n", encoding="utf-8")
    w = make("y = x")
    load_from(w, p, monkeypatch)
    assert lines(w) == [""]
    assert not w.editor.document().isModified()


def test_load_with_footer_is_one_undo_step(tmp_path, monkeypatch):
    p = tmp_path / "u.txt"
    p.write_text("y = x\ny = 2x\n#graphcalc colors: 2=#FFB86C\n", encoding="utf-8")
    w = make("2^10/3", "x = 1")
    esc(w)
    load_from(w, p, monkeypatch)
    assert lines(w) == ["y = x", "y = 2x"]
    keys(w, "u")
    assert lines(w) == ["2^10/3", "x = 1"]
