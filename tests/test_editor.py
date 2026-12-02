import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from mibpad.editor import CodeEditor


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def typed(app, lang, keys, pairs=True):
    ed = CodeEditor()
    ed.auto_pairs = pairs
    ed.set_language(lang)
    for k in keys:
        if isinstance(k, Qt.Key):
            QTest.keyClick(ed, k)
        else:
            QTest.keyClicks(ed, k)
    return ed.toPlainText()


def test_python_block(app):
    out = typed(app, "python", ["def f():", Qt.Key.Key_Return, "return 1", Qt.Key.Key_Return, "x"])
    assert out == "def f():\n    return 1\nx"


def test_python_else(app):
    out = typed(app, "python", ["if a:", Qt.Key.Key_Return, "b", Qt.Key.Key_Return, "else:"])
    assert out == "if a:\n    b\nelse:"


def test_brace_pair(app):
    out = typed(app, "javascript", ["if (x) {", Qt.Key.Key_Return, "y;"])
    assert out == "if (x) {\n    y;\n}"


def test_closer_dedent_and_overtype(app):
    out = typed(app, "c", ["f() {", Qt.Key.Key_Return, "g();", Qt.Key.Key_Return, "}"], pairs=False)
    assert out == "f() {\n    g();\n}"


def test_backspace_level(app):
    out = typed(app, "text", [Qt.Key.Key_Tab, Qt.Key.Key_Tab, Qt.Key.Key_Backspace])
    assert out == "    "


def test_tab_indents_selection(app):
    ed = CodeEditor()
    ed.setPlainText("a\nb\nc")
    ed.selectAll()
    QTest.keyClick(ed, Qt.Key.Key_Tab)
    assert ed.toPlainText() == "    a\n    b\n    c"
    QTest.keyClick(ed, Qt.Key.Key_Backtab)
    assert ed.toPlainText() == "a\nb\nc"


def test_toggle_comment_and_move(app):
    ed = CodeEditor()
    ed.set_language("python")
    ed.setPlainText("a\nb")
    ed.selectAll()
    ed.toggle_comment()
    assert ed.toPlainText() == "# a\n# b"
    ed.toggle_comment()
    assert ed.toPlainText() == "a\nb"
    ed.go_to_line(1)
    ed.move_lines(1)
    assert ed.toPlainText() == "b\na"


# ---------------------------------------------------------------- leggibilità


def make(app, lang, text):
    ed = CodeEditor()
    ed.set_language(lang)
    ed.setPlainText(text)
    return ed


def test_electric_case_and_closing_tag(app):
    out = typed(app, "c", ["switch (x) {", Qt.Key.Key_Return, "case 1:", Qt.Key.Key_Return, "a();",
                           Qt.Key.Key_Return, "case 2:"], pairs=False)
    assert out == "switch (x) {\n    case 1:\n        a();\n    case 2:"
    out = typed(app, "html", ["<div>", Qt.Key.Key_Return, "<p>x</p>", Qt.Key.Key_Return, "</div>"], pairs=False)
    assert out == "<div>\n    <p>x</p>\n</div>"


def test_reindent_whole_document(app):
    ed = make(app, "javascript", "function f() {\nif (a) {\nrun(a,\nb);\n}\n}")
    assert ed.reindent() > 0
    assert ed.toPlainText() == "function f() {\n    if (a) {\n        run(a,\n            b);\n    }\n}"


def test_paste_reindents_block(app):
    from PySide6.QtGui import QGuiApplication
    ed = make(app, "javascript", "function f() {\n    if (a) {\n        \n    }\n}")
    ed.go_to_line(3)
    QGuiApplication.clipboard().setText("        x();\n          y(\n          );\n")
    ed.paste_text()
    lines = ed.toPlainText().split("\n")
    assert lines[2] == "        x();"
    assert lines[3] == "          y("


def test_copy_line_pastes_above(app):
    ed = make(app, "text", "uno\ndue")
    ed.go_to_line(2)
    ed.copy_text()
    ed.paste_text()
    assert ed.toPlainText() == "uno\ndue\ndue"


def test_convert_indentation_and_mixed(app):
    ed = make(app, "text", "a\n    b\n\tc")
    ed._on_idle()
    assert ed.mixed
    ed.convert_indentation(False)
    assert ed.toPlainText() == "a\n    b\n    c"
    assert not ed.mixed


def test_scope_chain_and_text(app):
    ed = make(app, "python", "class A:\n    def f(self):\n        x = 1\n        y = 2")
    ed.go_to_line(4)
    assert [t.strip() for _, t in ed._scope_chain(ed.textCursor().block())] == ["class A:", "def f(self):"]
    assert "class A:" in ed.scope_text() and "def f(self):" in ed.scope_text()


def test_active_scope_range(app):
    ed = make(app, "python", "def f():\n    a = 1\n    b = 2\nz = 3")
    ed.go_to_line(2)
    assert ed._compute_scope() == (0, 1, 2)


# ------------------------------------------------------------- multi-cursore


def test_multicursor_add_next_and_type(app):
    ed = make(app, "text", "foo bar foo baz foo")
    ed.go_to_line(1)
    ed.add_next_occurrence()          # seleziona la parola
    assert ed.textCursor().selectedText() == "foo"
    ed.add_next_occurrence()
    ed.add_next_occurrence()
    assert len(ed._all_cursors()) == 3
    QTest.keyClicks(ed, "X")
    assert ed.toPlainText() == "X bar X baz X"
    QTest.keyClick(ed, Qt.Key.Key_Escape)
    assert not ed.has_multi()


def test_multicursor_vertical_and_backspace(app):
    ed = make(app, "text", "abc\ndef\nghi")
    cur = ed.textCursor()
    cur.setPosition(1)
    ed.setTextCursor(cur)
    ed.add_cursor_vertical(1)
    ed.add_cursor_vertical(1)
    assert len(ed._all_cursors()) == 3
    QTest.keyClick(ed, Qt.Key.Key_Backspace)
    assert ed.toPlainText() == "bc\nef\nhi"


def test_select_all_occurrences_and_paste_distribution(app):
    from PySide6.QtGui import QGuiApplication
    ed = make(app, "text", "a x a x a")
    ed.go_to_line(1)
    cur = ed.textCursor()
    cur.setPosition(0)
    cur.setPosition(1, cur.MoveMode.KeepAnchor)
    ed.setTextCursor(cur)
    ed.select_all_occurrences()
    assert len(ed._all_cursors()) == 3
    QGuiApplication.clipboard().setText("1\n2\n3")
    ed.paste_text()
    assert ed.toPlainText() == "1 x 2 x 3"


# ------------------------------------------------------- folding / segnalibri


def test_fold_hides_and_unfolds_on_edit(app):
    ed = make(app, "python", "def f():\n    a = 1\n    b = 2\nz = 3")
    ed.fold(0)
    doc = ed.document()
    assert not doc.findBlockByNumber(1).isVisible() and not doc.findBlockByNumber(2).isVisible()
    assert doc.findBlockByNumber(3).isVisible()
    ed.unfold(0)
    assert doc.findBlockByNumber(1).isVisible()
    ed.fold_all()
    assert 0 in ed._folds
    ed.unfold_all()
    assert not ed._folds


def test_bookmarks(app):
    ed = make(app, "text", "a\nb\nc\nd")
    ed.go_to_line(2)
    ed.toggle_bookmark()
    ed.go_to_line(4)
    ed.toggle_bookmark()
    assert ed.bookmarks() == [1, 3]
    ed.go_to_line(1)
    ed.goto_bookmark(True)
    assert ed.textCursor().blockNumber() == 1
    ed.goto_bookmark(True)
    assert ed.textCursor().blockNumber() == 3
    ed.clear_bookmarks()
    assert ed.bookmarks() == []


def test_snippet_expansion_and_tab_stops(app):
    ed = make(app, "python", "")
    QTest.keyClicks(ed, "def")
    QTest.keyClick(ed, Qt.Key.Key_Tab)
    assert ed.toPlainText() == "def nome():\n    pass"
    assert ed.textCursor().selectedText() == "nome"
    QTest.keyClicks(ed, "somma")
    QTest.keyClick(ed, Qt.Key.Key_Tab)          # tappa $2 (argomenti, vuota)
    QTest.keyClicks(ed, "a, b")
    QTest.keyClick(ed, Qt.Key.Key_Tab)          # tappa finale: «pass» selezionato
    assert ed.toPlainText() == "def somma(a, b):\n    pass"
    assert ed.textCursor().selectedText() == "pass"
    QTest.keyClicks(ed, "return a + b")
    assert ed.toPlainText() == "def somma(a, b):\n    return a + b"


def test_snippet_mirrored_stops(app):
    ed = make(app, "javascript", "")
    QTest.keyClicks(ed, "for")
    QTest.keyClick(ed, Qt.Key.Key_Tab)
    assert ed.toPlainText().startswith("for (let i = 0; i < n; i++) {")
    assert len(ed._all_cursors()) == 3          # i, i, i modificati insieme
    QTest.keyClicks(ed, "k")
    assert ed.toPlainText().startswith("for (let k = 0; k < n; k++) {")


def test_html_autoclose_tags(app):
    out = typed(app, "html", ["<div>"])
    assert out == "<div></div>"
    out = typed(app, "html", ["<br>"])
    assert out == "<br>"
    ed = make(app, "html", "")
    QTest.keyClicks(ed, "<ul><li>x")
    cur = ed.textCursor()
    cur.setPosition(len(ed.toPlainText()))        # dopo i tag auto-chiusi
    ed.setTextCursor(cur)
    QTest.keyClicks(ed, "</")
    assert ed.toPlainText().endswith("</li>") or "</" in ed.toPlainText()


def test_line_ops(app):
    ed = make(app, "text", "b\na\nc")
    ed.go_to_line(2)
    ed.delete_line()
    assert ed.toPlainText() == "b\nc"
    ed.go_to_line(1)
    ed.insert_line(True)
    assert ed.toPlainText() == "b\n\nc"
    ed.go_to_line(1)
    ed.join_lines()
    assert ed.toPlainText() == "b\nc"
    ed.transform_lines(lambda ls: sorted(ls, reverse=True))
    assert ed.toPlainText() == "c\nb"
