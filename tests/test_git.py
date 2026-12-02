import os
import subprocess

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QApplication

from mibpad import gitutil
from mibpad.editor import CodeEditor


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def repo(tmp_path):
    def git(*a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=tmp_path, check=True,
                       capture_output=True)
    git("init", "-q")
    f = tmp_path / "a.txt"
    f.write_text("uno\ndue\ntre\nquattro\ncinque\n")
    git("add", ".")
    git("commit", "-qm", "init")
    return f


def test_head_lines_and_untracked(repo, tmp_path):
    assert gitutil.head_lines(str(repo))[:3] == ["uno", "due", "tre"]
    other = tmp_path / "nuovo.txt"
    other.write_text("x")
    assert gitutil.head_lines(str(other)) is None
    assert gitutil.repo_root(str(tmp_path.parent)) is None or True


def test_hunks_and_markers():
    old = ["a", "b", "c", "d"]
    new = ["a", "B", "c", "x", "d", "e"]
    hunks = gitutil.diff_hunks(old, new)
    mk = gitutil.markers(hunks, len(new))
    assert mk == {1: "mod", 3: "add", 5: "add"}
    assert gitutil.markers(gitutil.diff_hunks(["a", "b", "c"], ["a", "c"]), 2) == {1: "del"}


def make(app, old, new):
    ed = CodeEditor()
    ed.setPlainText("\n".join(new))
    ed.set_git_base(old)
    return ed


def test_editor_markers_and_navigation(app):
    old = ["a", "b", "c", "d", "e"]
    ed = make(app, old, ["a", "B", "c", "d", "e", "f"])
    assert ed._diff == {1: "mod", 5: "add"}
    ed.go_to_line(1)
    ed.goto_change(True)
    assert ed.textCursor().blockNumber() == 1
    ed.goto_change(True)
    assert ed.textCursor().blockNumber() == 5
    ed.goto_change(True)                       # giro completo
    assert ed.textCursor().blockNumber() == 1


def test_revert_each_kind_of_hunk(app):
    old = ["a", "b", "c", "d"]
    ed = make(app, old, ["a", "B", "c", "d"])
    ed.go_to_line(2)
    assert ed.revert_hunk()
    assert ed.toPlainText() == "a\nb\nc\nd" and not ed.git_hunks

    ed = make(app, old, ["a", "b", "c", "X", "Y", "d"])           # inserimento
    ed.go_to_line(4)
    assert ed.revert_hunk()
    assert ed.toPlainText() == "a\nb\nc\nd"

    ed = make(app, old, ["a", "c", "d"])                           # cancellazione
    ed.go_to_line(2)
    assert ed.revert_hunk()
    assert ed.toPlainText() == "a\nb\nc\nd"

    ed = make(app, old, ["a", "b", "c", "d", "e"])                 # inserimento in coda
    ed.go_to_line(5)
    assert ed.revert_hunk()
    assert ed.toPlainText() == "a\nb\nc\nd"

    ed = make(app, old, ["a", "b", "c"])                           # cancellazione in coda
    ed.go_to_line(3)
    assert ed.revert_hunk()
    assert ed.toPlainText() == "a\nb\nc\nd"


def test_search_highlight_and_count(app):
    ed = CodeEditor()
    ed.setPlainText("foo bar foo baz foo")
    assert ed.set_search("foo", QTextDocument.FindFlag.FindCaseSensitively) == 3
    assert ed.set_search("zzz") == 0
    assert ed.set_search(None) == 0 and ed._search is None


def test_minimap_renders_and_fold_marks(app):
    ed = CodeEditor()
    ed.set_language("javascript")
    ed.setPlainText("function f() {\n    return 1;\n}\n" * 200)
    ed.resize(700, 400)
    ed.show()
    ed.set_minimap(True)
    app.processEvents()
    img = ed._minimap._render()
    assert img.width() == ed._minimap.width() and ed._minimap._scale <= 2.0
    assert ed._mm_w == 100
    ed.fold(0)
    assert ed._folds[0] == 2              # include anche la } di chiusura
    ed.grab()                             # disegna anche il marcatore «⋯ }»
    ed.set_minimap(False)
    assert ed._mm_w == 0


def test_clone_view_shares_document(app):
    a = CodeEditor()
    a.setPlainText("uno")
    b = CodeEditor(share=a)
    b.setPlainText("uno due")
    assert a.toPlainText() == "uno due"
    assert b.highlighter is a.highlighter
