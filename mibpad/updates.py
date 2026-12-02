"""Aggiornamenti dalle release GitHub del progetto (modulo puro, senza Qt).

Confronta l'ultima release con la versione in uso. Se MiB-Pad è stato installato con `install.sh`
(c'è il file `.installed` nella cartella del programma) scarica l'archivio della release, ne verifica
il checksum SHA-256 e lancia l'`install.sh` contenuto, che sostituisce il programma in un colpo solo.
In una copia di sviluppo (senza `.installed`) si limita ad indicare la pagina della release.

MIBPAD_UPDATE_FEED sposta il controllo su un altro indirizzo (prove).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import __version__

FEED = "https://api.github.com/repos/mbulloni/MiB-Pad/releases/latest"
ASSET_RE = re.compile(r"^mib-pad-[\w.\-]+\.tar\.gz$")


class UpdateError(Exception):
    pass


@dataclass
class UpdateInfo:
    current: str
    latest: str
    newer: bool
    notes: str = ""
    url: str = ""
    mode: str = "manual"          # installed | manual
    asset: dict | None = None     # {name, url, size}
    checksum: dict | None = None  # {name, url}
    extra: dict = field(default_factory=dict)


def feed_url() -> str:
    return os.environ.get("MIBPAD_UPDATE_FEED") or FEED


def compare(a: str, b: str) -> int:
    """-1, 0, 1 confrontando «0.10.0» con «0.9.2» numericamente (la v iniziale è ignorata)."""
    pa = [int(x) if x.isdigit() else 0 for x in re.split(r"[.\-]", a.lstrip("v"))]
    pb = [int(x) if x.isdigit() else 0 for x in re.split(r"[.\-]", b.lstrip("v"))]
    n = max(len(pa), len(pb))
    pa += [0] * (n - len(pa))
    pb += [0] * (n - len(pb))
    return (pa > pb) - (pa < pb)


def install_root() -> Path:
    return Path(__file__).resolve().parent.parent


def mode(root: Path | None = None) -> str:
    return "installed" if ((root or install_root()) / ".installed").exists() else "manual"


def _open(url: str, timeout: int = 15):
    if not url.startswith("https://") and not os.environ.get("MIBPAD_UPDATE_FEED"):
        raise UpdateError(f"Indirizzo non sicuro: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": f"MiB-Pad/{__version__}",
                                               "Accept": "application/vnd.github+json"})
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError("Nessuna release pubblicata (o repository non raggiungibile).") from exc
        if exc.code in (403, 429):
            raise UpdateError("GitHub ha limitato le richieste: riprova tra qualche minuto.") from exc
        raise UpdateError(f"Il server ha risposto con un errore (HTTP {exc.code}).") from exc
    except OSError as exc:
        raise UpdateError(f"Connessione non riuscita: {exc}") from exc


def check(current: str | None = None, root: Path | None = None) -> UpdateInfo:
    current = current or __version__
    with _open(feed_url()) as r:
        try:
            j = json.loads(r.read().decode("utf-8"))
        except ValueError as exc:
            raise UpdateError("Risposta non valida dal server degli aggiornamenti.") from exc
    tag = str(j.get("tag_name", "")).lstrip("v")
    if not tag:
        raise UpdateError("Nessuna release pubblicata.")
    assets = j.get("assets") or []
    asset = next(({"name": a["name"], "url": a["browser_download_url"], "size": a.get("size", 0)}
                  for a in assets if ASSET_RE.match(a.get("name", ""))), None)
    checksum = None
    if asset:
        checksum = next(({"name": a["name"], "url": a["browser_download_url"]}
                         for a in assets if a.get("name") == asset["name"] + ".sha256"), None)
    return UpdateInfo(current, tag, compare(tag, current) > 0, str(j.get("body") or ""),
                      str(j.get("html_url") or ""), mode(root), asset, checksum)


def download(url: str, dest: Path, size: int = 0, progress: Callable[[int, int], None] | None = None) -> str:
    """Scarica in `dest`; ritorna lo SHA-256 del contenuto."""
    h = hashlib.sha256()
    done = 0
    try:
        with _open(url, timeout=30) as r, open(dest, "wb") as out:
            total = int(r.headers.get("Content-Length") or size or 0)
            while True:
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    except OSError as exc:
        dest.unlink(missing_ok=True)
        raise UpdateError(f"Download non riuscito: {exc}") from exc
    if size and done != size:
        dest.unlink(missing_ok=True)
        raise UpdateError(f"Download incompleto: {done} byte invece di {size}.")
    return h.hexdigest()


def _safe_extract(archive: Path, dest: Path) -> None:
    with tarfile.open(archive, "r:gz") as tf:
        for m in tf.getmembers():
            p = Path(m.name)
            if p.is_absolute() or ".." in p.parts or not (m.isfile() or m.isdir()):
                raise UpdateError(f"Archivio non valido: {m.name}")
        try:
            tf.extractall(dest, filter="data")
        except TypeError:  # Python senza filtri: i controlli sopra bastano
            tf.extractall(dest)


def _version_of(top: Path) -> str:
    text = (top / "mibpad" / "__init__.py").read_text("utf-8")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    if not m:
        raise UpdateError("L'archivio non contiene la versione.")
    return m.group(1)


def install(info: UpdateInfo, root: Path | None = None,
            progress: Callable[[int, int], None] | None = None) -> str:
    """Scarica e installa la release descritta da `info`. Ritorna la nuova versione."""
    root = root or install_root()
    if mode(root) != "installed":
        raise UpdateError("Questa copia non è stata installata con install.sh: scarica la release dalla pagina.")
    if not info.asset or not info.checksum:
        raise UpdateError("La release non contiene l'archivio e il checksum richiesti.")
    prefix = root.parents[2]  # <prefix>/share/mib-pad/app
    tmp = Path(tempfile.mkdtemp(prefix="mibpad-update-"))
    try:
        archive = tmp / info.asset["name"]
        digest = download(info.asset["url"], archive, int(info.asset.get("size") or 0), progress)
        with _open(info.checksum["url"]) as r:
            expected = r.read().decode("utf-8", "replace").split()[0].lower()
        if digest.lower() != expected:
            raise UpdateError("Il checksum dell'archivio non corrisponde: aggiornamento annullato.")
        stage = tmp / "stage"
        stage.mkdir()
        _safe_extract(archive, stage)
        tops = [d for d in stage.iterdir() if d.is_dir() and (d / "install.sh").exists()]
        if len(tops) != 1:
            raise UpdateError("Archivio inatteso: manca install.sh.")
        top = tops[0]
        if _version_of(top) != info.latest:
            raise UpdateError("La versione nell'archivio non corrisponde alla release.")
        r = subprocess.run(["bash", str(top / "install.sh"), "--update"], capture_output=True, text=True,
                           timeout=900, env={**os.environ, "MIBPAD_PREFIX": str(prefix)})
        if r.returncode != 0:
            raise UpdateError("Installazione non riuscita:\n" + (r.stderr or r.stdout)[-600:])
        return info.latest
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def launcher(root: Path | None = None) -> Path:
    """Il comando `mib-pad` dell'installazione corrente."""
    return (root or install_root()).parents[2] / "bin" / "mib-pad"
