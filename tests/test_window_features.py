import subprocess

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from mibpad.main_window import MainWindow


def new_window(winenv):
    w = MainWindow([], restore=False)
    w.show()
    return w


# ---------------------------------------------------------------------- SQL


def test_sql_format_document_selection_and_statement(winenv):
    w = new_window(winenv)
    ed = w.editor()
    ed.set_language("sql")
    ed.setPlainText("select a,b from t where x=1;\nselect c from u;")
    w.sql_run("format")
    assert ed.toPlainText() == "SELECT\n    a,\n    b\nFROM t\nWHERE x = 1;\n\nSELECT c\nFROM u;"

    ed.setPlainText("select a,b from t;\nselect c,d from u;")
    cur = ed.textCursor()
    cur.setPosition(len("select a,b from t;\n") + 3)
    ed.setTextCursor(cur)
    w.sql_run("statement")
    assert ed.toPlainText() == "select a,b from t;\nSELECT\n    c,\n    d\nFROM u;"

    ed.setPlainText("select a from t where x=1")
    w.sql_run("compact")
    assert ed.toPlainText() == "SELECT a FROM t WHERE x = 1"
    w.sql_run("lower")
    assert ed.toPlainText() == "select a from t where x = 1"
    w.close()


def test_sql_select_all_formats_every_statement(winenv):
    w = new_window(winenv)
    ed = w.editor()
    ed.set_language("sql")
    ed.setPlainText("begin;\nselect a,b from t;\n\nselect c from u where x=1;\ncommit;")
    ed.selectAll()
    w.sql_run("format")
    assert ed.toPlainText() == ("BEGIN;\n\nSELECT\n    a,\n    b\nFROM t;\n\nSELECT c\nFROM u\nWHERE x = 1;\n\n"
                                "COMMIT;")
    w.close()


def test_sql_select_all_on_a_stored_procedure_script(winenv):
    w = new_window(winenv)
    ed = w.editor()
    ed.set_language("sql")
    src = ("DELIMITER $$\nCREATE PROCEDURE p()\nBEGIN\n  DECLARE v INT;\n  SET v = (select max(a) from t);\n"
           "  if v>1 then update t set a=1 where id=2; end if;\nEND$$ DELIMITER;\n")
    ed.setPlainText(src)
    ed.selectAll()
    w.sql_run("format")
    assert ed.toPlainText() == ("DELIMITER $$\nCREATE PROCEDURE p()\nBEGIN\n    DECLARE v INT;\n    SET v = (\n"
                                "        SELECT MAX(a)\n        FROM t\n    );\n    IF v > 1 THEN\n        UPDATE t\n"
                                "        SET a = 1\n        WHERE id = 2;\n    END IF;\nEND$$\nDELIMITER ;\n")
    assert "istruzioni" in w.statusBar().currentMessage()
    w.close()


def test_sql_compress_expand_toggle_and_undo(winenv):
    w = new_window(winenv)
    ed = w.editor()
    ed.set_language("sql")
    ed.setPlainText("select a,b\nfrom t\nwhere x=1;\nselect c from u;")
    w.sql_run("toggle")                                  # su più righe -> comprime
    assert ed.toPlainText() == "SELECT a, b FROM t WHERE x = 1;\nSELECT c FROM u;"
    assert "compresso" in w.statusBar().currentMessage()
    w.sql_run("toggle")                                  # ogni istruzione su una riga -> espande
    expanded = "SELECT\n    a,\n    b\nFROM t\nWHERE x = 1;\n\nSELECT c\nFROM u;"
    assert ed.toPlainText() == expanded
    w.sql_run("compact")
    assert ed.toPlainText() != expanded
    ed.undo()                                            # un solo passo di annulla
    assert ed.toPlainText() == expanded
    ed.setPlainText("select a from t where x=1")
    w.sql_run("format")                                  # «Espandi (annulla la compressione)»
    assert ed.toPlainText() == "SELECT a\nFROM t\nWHERE x = 1"
    w._actions_by_text["Comprimi / espandi (alterna)"].trigger()
    assert ed.toPlainText() == "SELECT a FROM t WHERE x = 1"
    w.close()


def test_sql_inside_code_keeps_base_indent(winenv):
    w = new_window(winenv)
    ed = w.editor()
    ed.setPlainText('$q = "\n    select a,b from t where x=1\n";')
    cur = ed.textCursor()
    start = ed.toPlainText().index("select")
    cur.setPosition(start)
    cur.setPosition(start + len("select a,b from t where x=1"), cur.MoveMode.KeepAnchor)
    ed.setTextCursor(cur)
    w.sql_run("format")
    assert ed.toPlainText() == '$q = "\n    SELECT\n        a,\n        b\n    FROM t\n    WHERE x = 1\n";'
    w.close()


def test_sql_options_change_style(winenv):
    w = new_window(winenv)
    w.sql = {**w.sql, "style": "river", "keyword_case": "lower"}
    ed = w.editor()
    ed.setPlainText("SELECT a FROM t WHERE x=1")
    w.sql_run("format")
    assert ed.toPlainText() == "select a\n  from t\n where x = 1"
    w.close()


# -------------------------------------------------------------------- macro


def test_macro_records_keys_and_actions_and_replays(winenv):
    w = new_window(winenv)
    ed = w.editor()
    ed.setPlainText("uno\ndue\ntre")
    ed.go_to_line(1)
    w.toggle_recording()
    QTest.keyClicks(ed, "- ")
    w._actions_by_text["Duplica riga"].trigger()
    QTest.keyClick(ed, Qt.Key.Key_Down)
    QTest.keyClick(ed, Qt.Key.Key_Down)
    QTest.keyClick(ed, Qt.Key.Key_Home)
    w.toggle_recording()
    assert any(s[0] == "act" for s in w._macro) and any(s[0] == "key" for s in w._macro)
    assert ed.toPlainText().startswith("- uno\n- uno\n")
    before = ed.toPlainText()
    w.play_macro(1)
    assert ed.toPlainText() != before
    w.close()


def test_macro_save_and_load(winenv):
    app, tmp = winenv
    w = new_window(winenv)
    w._macro = [("key", int(Qt.Key.Key_X), 0, "x")]
    d = w._macro_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / "prova.json").write_text('[["key", %d, 0, "x"]]' % int(Qt.Key.Key_X))
    w._refresh_macro_menu()
    assert [a.text() for a in w.macro_menu.actions()] == ["prova"]
    ed = w.editor()
    ed.setPlainText("")
    w.macro_menu.actions()[0].trigger()
    assert ed.toPlainText() == "x"
    w.close()


# ------------------------------------------------------------- vista divisa


def test_split_view_shares_text_and_closes_with_tab(winenv):
    w = new_window(winenv)
    ed = w.editor()
    ed.setPlainText("ciao")
    w.toggle_split()
    assert w.split is not None
    clone = w.split.editor
    clone.setPlainText("ciao mondo")
    assert ed.toPlainText() == "ciao mondo"
    assert w._doc_for(clone) is w.docs[ed]
    assert not clone.allow_fold
    w.flip_split()
    w.toggle_split()
    assert w.split is None
    w.toggle_split()
    w.close_tab(0, remember=False)
    assert w.split is None
    w.close()


# ------------------------------------------------------------------- ricerca


def test_find_bar_highlights_and_counts(winenv):
    w = new_window(winenv)
    ed = w.editor()
    ed.setPlainText("foo bar foo baz foo")
    w.findbar.open()
    w.findbar.find.setText("foo")
    assert w.findbar.info.text() == "3 corrispondenze"
    assert ed.textCursor().selectedText() == "foo"
    w.findbar.find.setText("zzz")
    assert w.findbar.info.text() == "non trovato"
    w.findbar.hide()
    assert ed._search is None
    w.close()


def test_minimap_option(winenv):
    w = new_window(winenv)
    w._opt("minimap")(True)
    assert all(e.minimap_on for e in w._all_editors())
    w._opt("minimap")(False)
    assert not w.editor().minimap_on
    w.close()


# ----------------------------------------------------------------------- git


def test_git_markers_revert_and_diff_tab(winenv):
    app, tmp = winenv

    def git(*a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=tmp, check=True,
                       capture_output=True)
    git("init", "-q")
    f = tmp / "x.py"
    f.write_text("a = 1\nb = 2\nc = 3\n")
    git("add", ".")
    git("commit", "-qm", "init")

    w = MainWindow([str(f)], restore=False)
    w.show()
    app.processEvents()
    ed = w.editor()
    assert ed.git_old is not None and ed._diff == {}
    ed.setPlainText("a = 1\nb = 20\nc = 3\nd = 4\n")
    ed.refresh_git()
    assert ed._diff == {1: "mod", 3: "add"}
    ed.go_to_line(2)
    w._actions_by_text["Annulla la modifica in questo blocco"].trigger()
    assert ed.toPlainText() == "a = 1\nb = 2\nc = 3\nd = 4\n"
    w.diff_with_head()
    diff_ed = w.editor()
    assert diff_ed.language == "diff" and "+d = 4" in diff_ed.toPlainText()
    w.close()
