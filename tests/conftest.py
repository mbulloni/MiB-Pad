import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["MIBPAD_NO_UPDATE_CHECK"] = "1"

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from mibpad import session


@pytest.fixture()
def winenv(tmp_path, monkeypatch):
    """Configurazione e impostazioni isolate, così i test non toccano quelle vere."""
    app = QApplication.instance() or QApplication([])
    cfg = tmp_path / "cfg"
    monkeypatch.setattr(session, "CONFIG", cfg)
    monkeypatch.setattr(session, "SESSION_FILE", cfg / "session.json")
    monkeypatch.setattr(session, "BUFFERS", cfg / "buffers")
    QSettings.setPath(QSettings.Format.NativeFormat, QSettings.Scope.UserScope, str(tmp_path / "qs"))
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "qs"))
    return app, tmp_path
