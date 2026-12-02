import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import re

import pytest

from mibpad import findutil as fu
from mibpad.main_window import MainWindow


def rx(p, **kw):
    return fu.compile_pattern(p, regex=kw.pop("regex", True), case=kw.pop("case", True), word=kw.pop("word", False))


def test_newline_escapes_in_pattern_and_replacement():
    text = "a;\nb;\nc"
    assert [m.span() for m in rx(r";\r\n").finditer(text)] == [(1, 3), (4, 6)]
    assert [m.span() for m in rx(r";\n").finditer(text)] == [(1, 3), (4, 6)]
    assert [m.span() for m in rx(r";\r?\n").finditer(text)] == [(1, 3), (4, 6)]
    assert [m.span() for m in rx(r"[\r\n]+").finditer(text)] == [(2, 3), (5, 6)]
    m = next(rx(";").finditer(text))
    assert fu.expand(m, r";\r\n", regex=True) == ";\n"
    assert fu.expand(m, r";\n\t-", regex=True) == ";\n\t-"
    assert fu.expand(m, r"\r", regex=True) == ""
    assert fu.expand(m, r"a\\b", regex=True) == "a\\b"            # \\ resta una barra
    assert fu.expand(m, r";\r\n", regex=False) == r";\r\n"         # senza regex è testo letterale


def test_groups_and_named_groups():
    m = next(rx(r"(?<k>\w+)=(\d+)").finditer("x=12"))
    assert fu.expand(m, r"$2:$1", regex=True) == "12:x"
    assert fu.expand(m, r"${2}-\1-\g<k>", regex=True) == "12-x-x"
    assert fu.expand(m, "$9", regex=True) == "$9"                    # gruppo inesistente: testo com'è
    with pytest.raises(re.error):
        rx("(")


def test_word_and_case_and_plain_mode():
    assert len(list(rx("foo", word=True, case=False).finditer("Foo foobar foo"))) == 2
    assert len(list(rx("a.b", regex=False).finditer("a.b axb"))) == 1


def test_crlf_mode_for_files_keeps_real_crlf():
    p = fu.compile_pattern(r";\r\n", regex=True, case=True, word=False, crlf=True)
    assert [m.span() for m in p.finditer("a;\r\nb;\nc;\r\n")] == [(1, 4), (8, 11)]
    m = next(fu.compile_pattern(";", regex=True, case=True, word=False, crlf=True).finditer("a;"))
    assert fu.expand(m, r";\r\n", regex=True, crlf=True) == ";\r\n"


def test_search_forward_backward_wrap_and_empty_matches():
    r = rx("ab")
    t = "ab-ab-ab"
    assert fu.search_forward(r, t, 0)[0].span() == (0, 2)
    assert fu.search_forward(r, t, 7)[0].span() == (0, 2) and fu.search_forward(r, t, 7)[1] is True
    assert fu.search_backward(r, t, 5)[0].span() == (3, 5)
    m, wrapped = fu.search_backward(r, t, 1)
    assert m.span() == (6, 8) and wrapped
    assert fu.search_forward(rx("zz"), t, 0) == (None, False)
    assert fu.count(rx(r"^"), "a\nb") == 0                          # le corrispondenze vuote non contano


# ------------------------------------------------------------------ finestra


def window(winenv, text):
    w = MainWindow([], restore=False)
    w.show()
    ed = w.editor()
    ed.setPlainText(text)
    return w, ed


def test_replace_semicolon_with_semicolon_crlf_regex(winenv):
    """Il caso segnalato: cerca `;` e sostituisci con `;\\r\\n` in modalità regex."""
    w, ed = window(winenv, "select 1; select 2; select 3;")
    fb = w.findbar
    fb.regex.setChecked(True)
    fb.find.setText(";")
    fb.repl.setText(r";\r\n")
    fb.replace_all()
    assert ed.toPlainText() == "select 1;\n select 2;\n select 3;\n"
    assert fb.info.text() == "3 sostituzioni"
    ed.undo()                                                       # un solo passo di annulla
    assert ed.toPlainText() == "select 1; select 2; select 3;"
    w.close()


def test_multiline_search_matches_across_lines_and_highlights(winenv):
    w, ed = window(winenv, "a;\nb;\nc;")
    fb = w.findbar
    fb.regex.setChecked(True)
    fb.find.setText(r";\r\n")
    assert fb.info.text() == "2 corrispondenze"
    assert ed.textCursor().selectedText().replace(" ", "\n") == ";\n"
    assert fb.step(True) and ed.textCursor().selectionStart() == 4
    assert fb.step(True) and ed.textCursor().selectionStart() == 1 and fb.info.text() == "ricominciato"
    assert fb.step(False) and ed.textCursor().selectionStart() == 4
    w.close()


def test_replace_with_groups_and_selection_only(winenv):
    w, ed = window(winenv, "x=1\ny=2\nz=3")
    fb = w.findbar
    fb.regex.setChecked(True)
    fb.find.setText(r"(\w)=(\d)")
    fb.repl.setText(r"$2=\1")
    cur = ed.textCursor()
    cur.setPosition(0)
    cur.setPosition(7, cur.MoveMode.KeepAnchor)                      # solo le prime due righe
    ed.setTextCursor(cur)
    fb.replace_all()
    assert ed.toPlainText() == "1=x\n2=y\nz=3"
    assert "nella selezione" in fb.info.text()
    w.close()


def test_replace_one_and_next_and_line_anchors(winenv):
    w, ed = window(winenv, "uno\ndue\ntre")
    fb = w.findbar
    fb.regex.setChecked(True)
    fb.find.setText("^")
    assert fb.info.text() == "non trovato"                           # solo corrispondenze vuote
    fb.find.setText(r"^(\w)")
    fb.repl.setText(r"-\1")
    fb.replace_all()
    assert ed.toPlainText() == "-uno\n-due\n-tre"
    fb.regex.setChecked(False)
    fb.find.setText("-d")
    fb.repl.setText("D")
    fb.replace_one()                                                 # seleziona la prima
    fb.replace_one()                                                 # sostituisce
    assert ed.toPlainText() == "-uno\nDue\n-tre"
    w.close()


def test_invalid_regex_is_reported(winenv):
    w, ed = window(winenv, "abc")
    fb = w.findbar
    fb.regex.setChecked(True)
    fb.find.setText("(")
    assert "regex non valida" in fb.info.text()
    assert not fb.step(True)
    w.close()


def test_find_in_files_multiline_and_crlf_replace(winenv, tmp_path, qtbot=None):
    from mibpad.sidebar import FindInFiles, SearchWorker
    f = tmp_path / "a.sql"
    f.write_bytes(b"select 1;\r\nselect 2;\r\nselect 3;")
    fi = FindInFiles()
    fi.set_root(str(tmp_path))
    fi.regex.setChecked(True)
    fi.query.setText(r";\r\n")
    pat = fi._pattern()
    w = SearchWorker(str(tmp_path), pat, [])
    got = []
    w.found.connect(lambda path, hits: got.append(hits))
    w.run()
    assert got and [h[0] for h in got[0]] == [1, 2]                  # trovate anche su due righe
    # sostituzione: \r\n reale e gruppi
    fi.repl.setText(r";\r\n-- $0x")
    from mibpad import findutil
    new = pat.sub(lambda m: findutil.expand(m, fi.repl.text(), regex=True, crlf=True), f.read_bytes().decode())
    assert new.count("\r\n-- ") == 2
