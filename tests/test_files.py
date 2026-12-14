"""vim gg / G, and Ctrl+S / Ctrl+O save and load."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6 import QtCore  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

import ui  # noqa: E402
from test_vim import run  # noqa: E402
from test_ui import make, esc, keys, lines, _app  # noqa: E402


# ---- gg / G ------------------------------------------------------------------------------------------
def test_gg_and_G_keep_the_column_like_j_k():
    doc, _ = run(["  aa", "bb", "ccdd"], "gg", row=2, col=1)
    assert (doc.row, doc.col) == (0, 1)
    doc, _ = run(["aa", "bb", "ccdd"], "G", row=0, col=3)
    assert (doc.row, doc.col) == (2, 3)
    doc, _ = run(["aa", "b"], "G", row=0, col=1)          # clamped onto the shorter last line
    assert (doc.row, doc.col) == (1, 0)


def test_lone_g_followed_by_other_key_cancels():
    doc, v = run(["aa", "bb", "cc"], "gj", row=1)
    assert doc.row == 1 and not v.g_pending
    doc, v = run(["aa", "bb", "cc"], "gx", row=1)
    assert doc.lines == ["aa", "bb", "cc"] and doc.row == 1
    doc, v = run(["aa", "bb", "cc"], "g<Esc>g", row=1)
    assert doc.row == 1 and v.g_pending


# ---- files -------------------------------------------------------------------------------------------
def ctrl(w, key):
    QTest.keyClick(w.editor, key, QtCore.Qt.ControlModifier)
    _app.processEvents()


def patch_dialogs(monkeypatch, save=None, open_=None, calls=None):
    def gs(*a, **k):
        if calls is not None:
            calls.append(("save", a[2]))
        return (save or "", "")

    def go(*a, **k):
        if calls is not None:
            calls.append(("open", a[2], a[3]))
        return (open_ or "", "")
    monkeypatch.setattr(ui.W.QFileDialog, "getSaveFileName", staticmethod(gs))
    monkeypatch.setattr(ui.W.QFileDialog, "getOpenFileName", staticmethod(go))
    monkeypatch.setattr(ui.W.QMessageBox, "warning", staticmethod(lambda *a, **k: None))


def test_ctrl_s_saves_text_and_appends_txt(tmp_path, monkeypatch):
    target = str(tmp_path / "graph")
    patch_dialogs(monkeypatch, save=target)
    w = make("y = x", "a = 2", "# note")
    esc(w)
    ctrl(w, QtCore.Qt.Key_S)
    assert (tmp_path / "graph.txt").read_text(encoding="utf-8") == "y = x\na = 2\n# note\n#graphcalc colors: 1=#FF5555"
    assert w._last_path == target + ".txt"
    assert w.editor.vim.mode == "normal"


def test_saved_file_has_no_result_rows(tmp_path, monkeypatch):
    target = str(tmp_path / "r.txt")
    patch_dialogs(monkeypatch, save=target)
    w = make("2^10/3")
    esc(w)
    _app.processEvents()
    assert w.editor.document().firstBlock().blockFormat().bottomMargin() > 0   # result row is shown
    ctrl(w, QtCore.Qt.Key_S)
    assert Path(target).read_text(encoding="utf-8") == "2^10/3"


def test_ctrl_o_loads_in_insert_mode_and_creates_sliders(tmp_path, monkeypatch):
    src = tmp_path / "in.txt"
    src.write_text("y = b x\n\ncafé = 1\n", encoding="utf-8")
    patch_dialogs(monkeypatch, open_=str(src))
    w = make("x = 1")
    assert w.editor.vim.mode == "insert"
    ctrl(w, QtCore.Qt.Key_O)
    assert lines(w) == ["b = 1", "y = b x", "", "café = 1"]
    assert "b" in w.slider_rows
    assert w.editor.vim.mode == "insert"


def test_load_then_save_round_trip(tmp_path, monkeypatch):
    src = tmp_path / "rt.txt"
    text = "y = x\ny = 2x\n# c"
    src.write_text(text, encoding="utf-8")
    out = tmp_path / "out.txt"
    patch_dialogs(monkeypatch, save=str(out), open_=str(src))
    w = make("")
    ctrl(w, QtCore.Qt.Key_O)
    ctrl(w, QtCore.Qt.Key_S)
    assert ui.split_color_footer(out.read_text(encoding="utf-8"))[0] == text


def test_load_is_one_undo_step(tmp_path, monkeypatch):
    src = tmp_path / "u.txt"
    src.write_text("y = a x\ny = 2x\n", encoding="utf-8")
    patch_dialogs(monkeypatch, open_=str(src))
    w = make("2^10/3", "x = 1")
    esc(w)
    ctrl(w, QtCore.Qt.Key_O)
    assert lines(w) == ["a = 1", "y = a x", "y = 2x"]
    keys(w, "u")
    assert lines(w) == ["2^10/3", "x = 1"]


def test_cancel_and_errors_change_nothing(tmp_path, monkeypatch):
    patch_dialogs(monkeypatch)
    w = make("y = x")
    esc(w)
    ctrl(w, QtCore.Qt.Key_S)
    ctrl(w, QtCore.Qt.Key_O)
    assert lines(w) == ["y = x"] and w.editor.vim.mode == "normal"
    bad = tmp_path / "bad.txt"
    bad.write_bytes(b"\xff\xfe\x00bad")
    patch_dialogs(monkeypatch, open_=str(bad), save=str(tmp_path / "missing" / "x.txt"))
    ctrl(w, QtCore.Qt.Key_O)
    ctrl(w, QtCore.Qt.Key_S)
    assert lines(w) == ["y = x"]


# ---- unsaved-changes prompt on Ctrl+O ------------------------------------------------------------------
def patch_prompt(monkeypatch, answer, asked):
    def q(self, text):
        asked.append(text)
        return answer
    monkeypatch.setattr(ui.GraphCalc, "_ask_unsaved", q)


def setup_dirty(tmp_path, monkeypatch, answer, save=None):
    src = tmp_path / "new.txt"
    src.write_text("y = 3x\n", encoding="utf-8")
    calls, asked = [], []
    patch_dialogs(monkeypatch, save=save, open_=str(src), calls=calls)
    patch_prompt(monkeypatch, answer, asked)
    w = make("y = x")
    QTest.keyClick(w.editor, QtCore.Qt.Key_End); keys(w, " + 1")
    assert w.editor.document().isModified()
    return w, calls, asked, src


def opened(calls):
    return any(c[0] == "open" for c in calls)


def test_prompt_cancel_aborts_open(tmp_path, monkeypatch):
    w, calls, asked, _ = setup_dirty(tmp_path, monkeypatch, ui.W.QMessageBox.StandardButton.Cancel)
    ctrl(w, QtCore.Qt.Key_O)
    assert asked == ["Save changes before opening another file?"]
    assert not opened(calls) and lines(w) == ["y = x + 1"]


def test_prompt_dont_save_opens(tmp_path, monkeypatch):
    w, calls, asked, _ = setup_dirty(tmp_path, monkeypatch, ui.W.QMessageBox.StandardButton.Discard)
    ctrl(w, QtCore.Qt.Key_O)
    assert asked and opened(calls) and lines(w) == ["y = 3x"]
    assert not any(c[0] == "save" for c in calls)
    assert not w.editor.document().isModified()


def test_prompt_save_saves_then_opens(tmp_path, monkeypatch):
    out = tmp_path / "saved.txt"
    w, calls, asked, _ = setup_dirty(tmp_path, monkeypatch, ui.W.QMessageBox.StandardButton.Save, save=str(out))
    ctrl(w, QtCore.Qt.Key_O)
    assert out.read_text(encoding="utf-8") == "y = x + 1\n#graphcalc colors: 1=#FF5555"
    assert [c[0] for c in calls] == ["save", "open"]
    assert lines(w) == ["y = 3x"]


def test_prompt_save_cancelled_aborts_open(tmp_path, monkeypatch):
    w, calls, asked, _ = setup_dirty(tmp_path, monkeypatch, ui.W.QMessageBox.StandardButton.Save, save=None)
    ctrl(w, QtCore.Qt.Key_O)
    assert [c[0] for c in calls] == ["save"]
    assert lines(w) == ["y = x + 1"] and w.editor.document().isModified()


def test_prompt_save_failed_aborts_open(tmp_path, monkeypatch):
    bad = tmp_path / "no_such_dir" / "s.txt"
    w, calls, asked, _ = setup_dirty(tmp_path, monkeypatch, ui.W.QMessageBox.StandardButton.Save, save=str(bad))
    ctrl(w, QtCore.Qt.Key_O)
    assert [c[0] for c in calls] == ["save"]
    assert lines(w) == ["y = x + 1"]


def test_no_prompt_when_clean_or_blank(tmp_path, monkeypatch):
    src = tmp_path / "new.txt"
    src.write_text("y = 3x\n", encoding="utf-8")
    calls, asked = [], []
    patch_dialogs(monkeypatch, open_=str(src), calls=calls)
    patch_prompt(monkeypatch, ui.W.QMessageBox.StandardButton.Cancel, asked)
    w = make("y = x")
    assert not w.editor.document().isModified()
    ctrl(w, QtCore.Qt.Key_O)
    assert not asked and lines(w) == ["y = 3x"]
    w2 = make("")
    keys(w2, "   ")
    assert w2.editor.document().isModified()
    ctrl(w2, QtCore.Qt.Key_O)
    assert not asked and lines(w2) == ["y = 3x"]


def test_save_clears_modified(tmp_path, monkeypatch):
    patch_dialogs(monkeypatch, save=str(tmp_path / "s.txt"))
    w = make("y = x")
    QTest.keyClick(w.editor, QtCore.Qt.Key_End); keys(w, "1")
    assert w.editor.document().isModified()
    ctrl(w, QtCore.Qt.Key_S)
    assert not w.editor.document().isModified()


# ---- unsaved-changes prompt on quit --------------------------------------------------------------------
def close(w):
    from PySide6 import QtGui
    ev = QtGui.QCloseEvent()
    w.closeEvent(ev)
    _app.processEvents()
    return ev.isAccepted()


def test_quit_prompt_cancel_keeps_window(tmp_path, monkeypatch):
    w, calls, asked, _ = setup_dirty(tmp_path, monkeypatch, ui.W.QMessageBox.StandardButton.Cancel)
    assert close(w) is False
    assert asked == ["Save changes before quitting?"]
    assert lines(w) == ["y = x + 1"]


def test_quit_prompt_dont_save_closes(tmp_path, monkeypatch):
    w, calls, asked, _ = setup_dirty(tmp_path, monkeypatch, ui.W.QMessageBox.StandardButton.Discard)
    assert close(w) is True
    assert not any(c[0] == "save" for c in calls)


def test_quit_prompt_save_saves_then_closes(tmp_path, monkeypatch):
    out = tmp_path / "q.txt"
    w, calls, asked, _ = setup_dirty(tmp_path, monkeypatch, ui.W.QMessageBox.StandardButton.Save, save=str(out))
    assert close(w) is True
    assert out.read_text(encoding="utf-8") == "y = x + 1\n#graphcalc colors: 1=#FF5555"


def test_quit_prompt_save_cancelled_or_failed_keeps_window(tmp_path, monkeypatch):
    w, calls, asked, _ = setup_dirty(tmp_path, monkeypatch, ui.W.QMessageBox.StandardButton.Save, save=None)
    assert close(w) is False
    bad = tmp_path / "missing" / "q.txt"
    w, calls, asked, _ = setup_dirty(tmp_path, monkeypatch, ui.W.QMessageBox.StandardButton.Save, save=str(bad))
    assert close(w) is False


def test_quit_without_unsaved_changes_does_not_ask(tmp_path, monkeypatch):
    asked = []
    patch_prompt(monkeypatch, ui.W.QMessageBox.StandardButton.Cancel, asked)
    w = make("y = x")
    assert close(w) is True
    w2 = make("")
    keys(w2, "  ")
    assert close(w2) is True
    assert asked == []


def test_prompt_default_is_dont_save_and_escape_is_cancel():
    w = make("y = x")
    B = ui.W.QMessageBox.StandardButton
    for text in ("Save changes before opening another file?", "Save changes before quitting?"):
        box = w._unsaved_prompt(text)
        assert box.defaultButton() is box.button(B.Discard)
        assert box.escapeButton() is box.button(B.Cancel)
        assert box.button(B.Discard).text() == "Don't Save"
        box.deleteLater()
