import hashlib
import http.server
import io
import json
import shutil
import subprocess
import tarfile
import threading
from pathlib import Path

import pytest

from mibpad import updates

REPO = Path(__file__).resolve().parent.parent


class Server:
    def __init__(self, files: dict[str, bytes]):
        self.files = files
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = outer.files.get(self.path)
                if body is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()


def make_release(tmp: Path, version: str, *, evil: str | None = None, label: str | None = None) -> bytes:
    """Archivio di una release finta: il programma attuale con un'altra versione."""
    top = tmp / f"mib-pad-{version}"
    shutil.copytree(REPO / "mibpad", top / "mibpad", ignore=shutil.ignore_patterns("__pycache__"))
    for f in ("requirements.txt", "install.sh"):
        shutil.copy(REPO / f, top / f)
    init = top / "mibpad" / "__init__.py"
    init.write_text(init.read_text().replace(updates.__version__, label or version))
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        tf.add(top, arcname=top.name)
        if evil:
            info = tarfile.TarInfo(evil)
            info.size = 1
            tf.addfile(info, io.BytesIO(b"x"))
    return buf.getvalue()


def feed(base: str, version: str, archive: bytes, *, sha: str | None = None, with_sha: bool = True) -> dict:
    name = f"mib-pad-{version}.tar.gz"
    assets = [{"name": name, "browser_download_url": f"{base}/{name}", "size": len(archive)}]
    if with_sha:
        assets.append({"name": name + ".sha256", "browser_download_url": f"{base}/{name}.sha256"})
    return {"tag_name": f"v{version}", "body": "Novità di prova", "html_url": "https://example.test/r", "assets": assets}


@pytest.fixture()
def installed(tmp_path):
    """Un'installazione finta in un prefisso temporaneo (venv senza pip, stesse librerie)."""
    prefix = tmp_path / "prefix"
    app = prefix / "share" / "mib-pad" / "app"
    shutil.copytree(REPO / "mibpad", app / "mibpad", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(REPO / "requirements.txt", app / "requirements.txt")
    (app / ".installed").write_text("test")
    subprocess.run(["python3", "-m", "venv", "--without-pip", str(prefix / "share" / "mib-pad" / "venv")], check=True)
    return prefix, app


def serve(monkeypatch, tmp_path, version, **kw):
    arch = make_release(tmp_path / f"rel-{version}", version, **{k: v for k, v in kw.items() if k in ("evil", "label")})
    name = f"mib-pad-{version}.tar.gz"
    sha = kw.get("sha") or hashlib.sha256(arch).hexdigest()
    srv = Server({})
    files = {f"/{name}": arch, "/feed": b""}
    if kw.get("with_sha", True):
        files[f"/{name}.sha256"] = f"{sha}  {name}\n".encode()
    srv.files = files
    srv.files["/feed"] = json.dumps(feed(srv.base, version, arch, with_sha=kw.get("with_sha", True))).encode()
    monkeypatch.setenv("MIBPAD_UPDATE_FEED", srv.base + "/feed")
    return srv


def test_compare_versions():
    assert updates.compare("0.10.0", "0.9.9") == 1
    assert updates.compare("v1.0", "1.0.0") == 0
    assert updates.compare("1.2", "1.10") == -1


def test_check_reports_newer_and_current(monkeypatch, tmp_path):
    srv = serve(monkeypatch, tmp_path, "9.9.9")
    try:
        info = updates.check(current="0.4.0")
        assert info.newer and info.latest == "9.9.9" and info.notes == "Novità di prova"
        assert info.asset["name"] == "mib-pad-9.9.9.tar.gz" and info.checksum
        assert not updates.check(current="9.9.9").newer
        assert not updates.check(current="10.0.0").newer
    finally:
        srv.close()


def test_http_errors_have_readable_messages(monkeypatch):
    srv = Server({})
    monkeypatch.setenv("MIBPAD_UPDATE_FEED", srv.base + "/manca")
    try:
        with pytest.raises(updates.UpdateError, match="Nessuna release"):
            updates.check()
    finally:
        srv.close()


def test_check_errors(monkeypatch):
    monkeypatch.setenv("MIBPAD_UPDATE_FEED", "http://127.0.0.1:1/feed")
    with pytest.raises(updates.UpdateError):
        updates.check()
    monkeypatch.delenv("MIBPAD_UPDATE_FEED")
    with pytest.raises(updates.UpdateError):
        updates._open("http://example.com/x")      # niente http fuori dalle prove


def test_install_replaces_program_and_writes_launcher(monkeypatch, tmp_path, installed):
    prefix, app = installed
    srv = serve(monkeypatch, tmp_path, "9.9.9")
    try:
        info = updates.check(current="0.4.0", root=app)
        assert info.mode == "installed"
        seen = []
        assert updates.install(info, root=app, progress=lambda a, b: seen.append(a)) == "9.9.9"
        assert '__version__ = "9.9.9"' in (app / "mibpad" / "__init__.py").read_text()
        assert (app / ".installed").exists() and (app / "install.sh").exists()
        launcher = prefix / "bin" / "mib-pad"
        assert launcher.exists() and str(app) in launcher.read_text()
        assert updates.launcher(app) == launcher
        assert (prefix / "share" / "applications" / "mib-pad.desktop").exists()
        assert seen and not list(app.parent.glob("app.*"))        # niente residui .new/.old
    finally:
        srv.close()


def test_bad_checksum_leaves_install_untouched(monkeypatch, tmp_path, installed):
    prefix, app = installed
    srv = serve(monkeypatch, tmp_path, "9.9.9", sha="0" * 64)
    try:
        info = updates.check(current="0.4.0", root=app)
        before = (app / "mibpad" / "__init__.py").read_text()
        with pytest.raises(updates.UpdateError, match="checksum"):
            updates.install(info, root=app)
        assert (app / "mibpad" / "__init__.py").read_text() == before
    finally:
        srv.close()


def test_release_without_checksum_is_refused(monkeypatch, tmp_path, installed):
    prefix, app = installed
    srv = serve(monkeypatch, tmp_path, "9.9.9", with_sha=False)
    try:
        info = updates.check(current="0.4.0", root=app)
        with pytest.raises(updates.UpdateError, match="checksum"):
            updates.install(info, root=app)
    finally:
        srv.close()


def test_path_traversal_and_wrong_version_refused(monkeypatch, tmp_path, installed):
    prefix, app = installed
    srv = serve(monkeypatch, tmp_path / "a", "9.9.9", evil="../fuori.txt")
    try:
        info = updates.check(current="0.4.0", root=app)
        with pytest.raises(updates.UpdateError, match="non valido"):
            updates.install(info, root=app)
    finally:
        srv.close()
    srv = serve(monkeypatch, tmp_path / "b", "9.9.8", label="1.2.3")
    try:
        info = updates.check(current="0.4.0", root=app)
        with pytest.raises(updates.UpdateError, match="non corrisponde"):
            updates.install(info, root=app)
    finally:
        srv.close()
    assert not (tmp_path / "fuori.txt").exists()


def test_development_copy_is_not_overwritten(monkeypatch, tmp_path):
    srv = serve(monkeypatch, tmp_path, "9.9.9")
    try:
        info = updates.check(current="0.4.0", root=REPO)        # la cartella del progetto non ha .installed
        assert info.newer and info.mode == "manual"
        with pytest.raises(updates.UpdateError, match="install.sh"):
            updates.install(info, root=REPO)
    finally:
        srv.close()


# ------------------------------------------------------------------ interfaccia


def test_worker_check_and_install_emit_signals(monkeypatch, tmp_path, installed, winenv):
    from mibpad.main_window import UpdateWorker
    prefix, app = installed
    srv = serve(monkeypatch, tmp_path, "9.9.9")
    try:
        got = []
        w = UpdateWorker()
        w.checked.connect(got.append)
        w.run()
        assert got and got[0].newer and got[0].latest == "9.9.9"
        info = updates.check(current="0.4.0", root=app)
        done, prog = [], []
        w2 = UpdateWorker(info)
        monkeypatch.setattr(updates, "install_root", lambda: app)
        w2.installed.connect(done.append)
        w2.progress.connect(lambda a, b: prog.append(a))
        w2.run()
        assert done == ["9.9.9"] and prog
    finally:
        srv.close()


def test_worker_reports_errors_instead_of_raising(monkeypatch, winenv):
    from mibpad.main_window import UpdateWorker
    monkeypatch.setenv("MIBPAD_UPDATE_FEED", "http://127.0.0.1:1/feed")
    errs = []
    w = UpdateWorker()
    w.failed.connect(errs.append)
    w.run()
    assert errs and "Connessione" in errs[0]


def test_window_messages_and_auto_check_interval(monkeypatch, winenv):
    import time
    from PySide6.QtWidgets import QMessageBox
    from mibpad.main_window import MainWindow
    w = MainWindow([], restore=False)
    shown = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: shown.append(a[2])))
    w._on_checked(updates.UpdateInfo("0.4.0", "0.4.0", False), manual=True)
    assert "aggiornato" in shown[0]
    w._on_checked(updates.UpdateInfo("0.4.0", "0.4.0", False), manual=False)    # in silenzio all'avvio
    assert len(shown) == 1
    assert float(w.settings.value("last_update_check", 0)) > time.time() - 5

    calls = []
    monkeypatch.delenv("MIBPAD_NO_UPDATE_CHECK")
    monkeypatch.setattr(w, "check_updates", lambda manual=True: calls.append(manual))
    w._auto_check_updates()                       # appena controllato: niente
    assert calls == []
    w.settings.setValue("last_update_check", time.time() - 7 * 3600)
    w._auto_check_updates()
    assert calls == [False]
    w.auto_update = False
    w._auto_check_updates()
    assert calls == [False]
    w.close()
