import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QSettings
from PySide6.QtWidgets import QApplication, QFileDialog

from mibpad import session
from mibpad.main_window import MainWindow


@pytest.fixture()
def env(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    cfg = tmp_path / "cfg"
    monkeypatch.setattr(session, "CONFIG", cfg)
    monkeypatch.setattr(session, "SESSION_FILE", cfg / "session.json")
    monkeypatch.setattr(session, "BUFFERS", cfg / "buffers")
    QSettings.setPath(QSettings.Format.NativeFormat, QSettings.Scope.UserScope, str(tmp_path / "qs"))
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "qs"))
    return app, tmp_path


def texts(win):
    return [(w.tabText(i), w.widget(i).toPlainText(), w.widget(i).document().isModified())
            for w in [win.tabs] for i in range(w.count())]


def test_hot_exit_restores_unsaved_documents(env):
    app, tmp = env
    real = tmp / "prog.py"
    real.write_text("a = 1\nb = 2\n")

    w1 = MainWindow([str(real)], restore=False)
    w1.new_doc()
    untitled = w1.editor()
    untitled.setPlainText("appunti non salvati\nsecondo rigo")
    cur = untitled.textCursor()
    cur.setPosition(10)
    untitled.setTextCursor(cur)
    w1.tabs.setCurrentIndex(0)
    ed = w1.editor()
    ed.setPlainText("a = 1\nb = 2\nc = 3\n")      # modifica non salvata
    ed.document().setModified(True)
    cur = ed.textCursor()
    cur.setPosition(7)
    ed.setTextCursor(cur)
    ed.go_to_line(2)
    ed.toggle_bookmark()
    w1.close()

    assert real.read_text() == "a = 1\nb = 2\n"          # su disco nulla è cambiato

    w2 = MainWindow([], restore=True)
    rows = texts(w2)
    assert len(rows) == 2
    assert rows[0][1] == "a = 1\nb = 2\nc = 3\n" and rows[0][2] is True
    assert rows[1][0].startswith("senza nome") and rows[1][1] == "appunti non salvati\nsecondo rigo"
    assert rows[1][2] is True                           # non va mai perso in silenzio
    assert w2.docs[w2.tabs.widget(0)].path == str(real)
    assert w2.tabs.widget(0).bookmarks() == [1]
    w2.tabs.setCurrentIndex(1)
    assert w2.editor().textCursor().position() == 10   # riapre al punto in cui era

    # salvataggio con nome successivo del documento temporaneo
    target = tmp / "appunti.txt"
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(target), ""))
    assert w2.save_as()
    assert target.read_text() == "appunti non salvati\nsecondo rigo"
    assert not w2.editor().document().isModified()
    assert w2.tabs.tabText(1) == "appunti.txt"
    w2.close()

    w3 = MainWindow([], restore=True)
    names = [t for t, _, _ in texts(w3)]
    assert "appunti.txt" in names
    w3.close()


def test_periodic_backup_survives_crash(env):
    app, tmp = env
    w1 = MainWindow([], restore=False)
    w1.editor().setPlainText("bozza importante")
    w1.editor().document().setModified(True)
    w1._backup_session()                 # come il timer ogni 8 secondi; niente closeEvent = crash
    w2 = MainWindow([], restore=True)
    assert texts(w2)[0][1] == "bozza importante"
    w2.close()
    w1._closing = True


def test_untitled_numbering_and_empty_session(env):
    app, tmp = env
    w = MainWindow([], restore=False)
    w.new_doc()
    w.new_doc()
    names = sorted(w.tabs.tabText(i) for i in range(w.tabs.count()))
    assert names == ["senza nome 1", "senza nome 2", "senza nome 3"]
    w.close()
    w2 = MainWindow([], restore=True)      # i documenti vuoti non vengono riproposti
    assert w2.tabs.count() == 1
    w2.close()
