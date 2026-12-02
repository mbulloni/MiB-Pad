"""Pannello cartella di progetto e ricerca nei file."""
from __future__ import annotations

import fnmatch
import os
import re
import shutil
from pathlib import Path

from PySide6.QtCore import QDir, QModelIndex, QSortFilterProxyModel, Qt, QThread, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QFileSystemModel, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMenu, QMessageBox, QPushButton, QTreeView, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from . import findutil
from .textops import BINARY_EXT, IGNORED_DIRS, looks_binary


class _Filter(QSortFilterProxyModel):
    def filterAcceptsRow(self, row: int, parent: QModelIndex) -> bool:
        src = self.sourceModel()
        idx = src.index(row, 0, parent)
        return not (src.isDir(idx) and src.fileName(idx) in IGNORED_DIRS)


class ProjectTree(QWidget):
    file_activated = Signal(str)
    path_renamed = Signal(str, str)
    path_deleted = Signal(str)

    def __init__(self):
        super().__init__()
        self.root = ""
        self.model = QFileSystemModel(self)
        self.model.setFilter(QDir.Filter.AllEntries | QDir.Filter.NoDotAndDotDot | QDir.Filter.Hidden)
        self.proxy = _Filter(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.tree = QTreeView()
        self.tree.setModel(self.proxy)
        self.tree.setHeaderHidden(True)
        for c in (1, 2, 3):
            self.tree.hideColumn(c)
        self.tree.setAnimated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.doubleClicked.connect(self._activated)
        self.label = QLabel("Nessuna cartella aperta")
        self.label.setContentsMargins(6, 4, 6, 4)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.label)
        lay.addWidget(self.tree, 1)

    def set_root(self, path: str) -> None:
        self.root = path
        self.model.setRootPath(path)
        self.tree.setRootIndex(self.proxy.mapFromSource(self.model.index(path)))
        self.label.setText(Path(path).name.upper() or path)
        self.label.setToolTip(path)

    def _path(self, idx: QModelIndex) -> str:
        return self.model.filePath(self.proxy.mapToSource(idx))

    def _activated(self, idx: QModelIndex) -> None:
        p = self._path(idx)
        if os.path.isfile(p):
            self.file_activated.emit(p)

    def _menu(self, pos) -> None:
        idx = self.tree.indexAt(pos)
        path = self._path(idx) if idx.isValid() else self.root
        folder = path if os.path.isdir(path) else os.path.dirname(path)
        m = QMenu(self)
        m.addAction("Nuovo file…", lambda: self._new(folder, False))
        m.addAction("Nuova cartella…", lambda: self._new(folder, True))
        if idx.isValid():
            m.addSeparator()
            m.addAction("Rinomina…", lambda: self._rename(path))
            m.addAction("Elimina…", lambda: self._delete(path))
            m.addAction("Copia percorso", lambda: self._copy(path))
        m.addSeparator()
        m.addAction("Mostra nel file manager", lambda: QDesktopServices.openUrl(
            __import__("PySide6.QtCore", fromlist=["QUrl"]).QUrl.fromLocalFile(folder)))
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def _copy(self, path: str) -> None:
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(path)

    def _new(self, folder: str, is_dir: bool) -> None:
        name, ok = QInputDialog.getText(self, "Nuova cartella" if is_dir else "Nuovo file", "Nome:")
        if not ok or not name.strip():
            return
        target = Path(folder) / name.strip()
        try:
            if is_dir:
                target.mkdir(parents=True, exist_ok=False)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.touch(exist_ok=False)
        except OSError as exc:
            QMessageBox.warning(self, "MiB-Pad", str(exc))
            return
        if not is_dir:
            self.file_activated.emit(str(target))

    def _rename(self, path: str) -> None:
        name, ok = QInputDialog.getText(self, "Rinomina", "Nuovo nome:", text=os.path.basename(path))
        if not ok or not name.strip() or name == os.path.basename(path):
            return
        new = str(Path(path).with_name(name.strip()))
        try:
            os.rename(path, new)
        except OSError as exc:
            QMessageBox.warning(self, "MiB-Pad", str(exc))
            return
        self.path_renamed.emit(path, new)

    def _delete(self, path: str) -> None:
        r = QMessageBox.question(self, "Elimina", f"Eliminare definitivamente «{os.path.basename(path)}»?",
                                 QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                 QMessageBox.StandardButton.No)
        if r != QMessageBox.StandardButton.Yes:
            return
        try:
            shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
        except OSError as exc:
            QMessageBox.warning(self, "MiB-Pad", str(exc))
            return
        self.path_deleted.emit(path)


# ----------------------------------------------------------------- cerca nei file


class SearchWorker(QThread):
    found = Signal(str, list)      # percorso, [(riga, colonna, testo)]
    finished_search = Signal(int, int, bool)

    MAX_MATCHES = 20000

    def __init__(self, root: str, pattern: re.Pattern, globs: list[str]):
        super().__init__()
        self.root, self.pattern, self.globs = root, pattern, globs
        self.multiline = bool(re.search(r"\\[nr]|\n|\\s|\[\^", pattern.pattern))
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def _allowed(self, name: str) -> bool:
        inc = [g for g in self.globs if not g.startswith("!")]
        exc = [g[1:] for g in self.globs if g.startswith("!")]
        if any(fnmatch.fnmatch(name, g) for g in exc):
            return False
        return not inc or any(fnmatch.fnmatch(name, g) for g in inc)

    def run(self) -> None:
        files = matches = 0
        truncated = False
        for dirpath, dirs, names in os.walk(self.root):
            dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS)
            for name in sorted(names):
                if self._stop:
                    self.finished_search.emit(files, matches, truncated)
                    return
                if Path(name).suffix.lower() in BINARY_EXT or not self._allowed(name):
                    continue
                path = os.path.join(dirpath, name)
                try:
                    if os.path.getsize(path) > 2_000_000:
                        continue
                    data = Path(path).read_bytes()
                except OSError:
                    continue
                if looks_binary(data):
                    continue
                text = data.decode("utf-8", errors="replace")
                hits = []
                if self.multiline:
                    # il pattern contiene un a capo: si cerca sul testo intero
                    for m in self.pattern.finditer(text):
                        if m.end() == m.start():
                            continue
                        start = text.rfind("\n", 0, m.start()) + 1
                        end = text.find("\n", m.start())
                        line = text[start:end if end >= 0 else len(text)]
                        hits.append((text.count("\n", 0, m.start()) + 1, m.start() - start, line.strip()[:200]))
                        if len(hits) >= 300:
                            break
                else:
                    for n, line in enumerate(text.split("\n"), 1):
                        for m in self.pattern.finditer(line):
                            hits.append((n, m.start(), line.strip()[:200]))
                            if len(hits) >= 300:
                                break
                        if len(hits) >= 300:
                            break
                if hits:
                    files += 1
                    matches += len(hits)
                    self.found.emit(path, hits)
                    if matches >= self.MAX_MATCHES:
                        self.finished_search.emit(files, matches, True)
                        return
        self.finished_search.emit(files, matches, truncated)


class FindInFiles(QWidget):
    open_at = Signal(str, int, int)
    files_changed = Signal(list)   # file modificati da «sostituisci tutto»

    def __init__(self):
        super().__init__()
        self.root = ""
        self.worker: SearchWorker | None = None
        self.query = QLineEdit(placeholderText="Cerca nei file")
        self.repl = QLineEdit(placeholderText="Sostituisci con")
        self.globs = QLineEdit(placeholderText="Filtro file, es. *.py, *.js, !*.min.js")
        self.case = QCheckBox("Maiusc/minusc")
        self.word = QCheckBox("Parola intera")
        self.regex = QCheckBox("Regex")
        self.go = QPushButton("Cerca")
        self.rep_all = QPushButton("Sostituisci tutto")
        self.info = QLabel()
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.itemActivated.connect(self._activated)
        self.tree.itemClicked.connect(self._activated)

        row1 = QHBoxLayout()
        row1.addWidget(self.query, 2)
        row1.addWidget(self.repl, 2)
        row1.addWidget(self.globs, 2)
        row2 = QHBoxLayout()
        for w in (self.case, self.word, self.regex):
            row2.addWidget(w)
        row2.addStretch(1)
        row2.addWidget(self.info)
        row2.addWidget(self.go)
        row2.addWidget(self.rep_all)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.addLayout(row1)
        lay.addLayout(row2)
        lay.addWidget(self.tree, 1)
        self.go.clicked.connect(self.search)
        self.query.returnPressed.connect(self.search)
        self.rep_all.clicked.connect(self.replace_all)

    def set_root(self, root: str) -> None:
        self.root = root

    def focus_query(self, text: str = "") -> None:
        if text:
            self.query.setText(text)
        self.query.setFocus()
        self.query.selectAll()

    def _pattern(self) -> re.Pattern | None:
        text = self.query.text()
        if not text:
            return None
        try:
            return findutil.compile_pattern(text, regex=self.regex.isChecked(), case=self.case.isChecked(),
                                            word=self.word.isChecked(), crlf=True)
        except re.error as exc:
            self.info.setText(f"regex non valida: {exc}")
            return None

    def _globs(self) -> list[str]:
        return [g for g in re.split(r"[,\s]+", self.globs.text().strip()) if g]

    def search(self) -> None:
        pat = self._pattern()
        if pat is None:
            return
        if not self.root:
            self.info.setText("apri prima una cartella")
            return
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait(1500)
        self.tree.clear()
        self.info.setText("ricerca…")
        self.worker = SearchWorker(self.root, pat, self._globs())
        self.worker.found.connect(self._on_found)
        self.worker.finished_search.connect(self._on_done)
        self.worker.start()

    def _on_found(self, path: str, hits: list) -> None:
        rel = os.path.relpath(path, self.root)
        top = QTreeWidgetItem([f"{rel}  ({len(hits)})"])
        top.setData(0, Qt.ItemDataRole.UserRole, (path, 0, 0))
        f = top.font(0)
        f.setBold(True)
        top.setFont(0, f)
        for n, col, text in hits:
            child = QTreeWidgetItem([f"{n:>5}:  {text}"])
            child.setData(0, Qt.ItemDataRole.UserRole, (path, n, col))
            top.addChild(child)
        self.tree.addTopLevelItem(top)
        top.setExpanded(len(hits) <= 8)

    def _on_done(self, files: int, matches: int, truncated: bool) -> None:
        self.info.setText(f"{matches} risultati in {files} file" + (" (troncato)" if truncated else ""))

    def _activated(self, item: QTreeWidgetItem) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data:
            self.open_at.emit(*data)

    def replace_all(self) -> None:
        pat = self._pattern()
        if pat is None or not self.root:
            return
        paths = []
        for i in range(self.tree.topLevelItemCount()):
            data = self.tree.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole)
            if data:
                paths.append(data[0])
        if not paths:
            self.info.setText("niente da sostituire: esegui prima la ricerca")
            return
        r = QMessageBox.question(
            self, "Sostituisci nei file",
            f"Sostituire «{self.query.text()}» con «{self.repl.text()}» in {len(paths)} file?\n"
            "L'operazione scrive sui file e non si può annullare.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if r != QMessageBox.StandardButton.Yes:
            return
        repl = self.repl.text()
        changed, total = [], 0
        for p in paths:
            try:
                raw = Path(p).read_bytes()
                text = raw.decode("utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            new, n = pat.subn(lambda m: findutil.expand(m, repl, regex=self.regex.isChecked(), crlf=True), text)
            if n and new != text:
                Path(p).write_bytes(new.encode("utf-8"))
                changed.append(p)
                total += n
        self.info.setText(f"{total} sostituzioni in {len(changed)} file")
        self.files_changed.emit(changed)
        self.search()
