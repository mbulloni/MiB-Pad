"""Finestra principale: schede, menu, pannelli, palette, sessione."""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

from PySide6.QtCore import (QEvent, QFileSystemWatcher, QLibraryInfo, QRegularExpression, QSettings, Qt,
                            QThread, QTimer, QTranslator, Signal)
from PySide6.QtGui import (QAction, QActionGroup, QColor, QIcon, QKeyEvent, QKeySequence, QPalette,
                           QTextCursor, QTextDocument)
from PySide6.QtWidgets import (QApplication, QCheckBox, QDockWidget, QFileDialog, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QProgressDialog,
                               QPushButton, QSplitter, QTabWidget, QVBoxLayout, QWidget)

from . import APP_NAME, __version__
from . import indent as ind
from . import findutil, gitutil, session, sqlformat, textops, updates
from .editor import CodeEditor
from .languages import LANGUAGES
from .palette import Item, Palette
from .sidebar import FindInFiles, ProjectTree
from .sqldialog import DEFAULTS as SQL_DEFAULTS, SqlSettingsDialog
from .themes import DEFAULT_THEME, THEMES

ENCODINGS = [("UTF-8", "utf-8"), ("UTF-8 con BOM", "utf-8-sig"), ("Latin-1 (ISO-8859-1)", "latin-1"),
             ("Windows-1252", "cp1252"), ("UTF-16", "utf-16")]
DEFAULT_OPTS = {
    "smart_indent": True, "auto_pairs": True, "show_guides": True, "rainbow_guides": True,
    "active_scope": True, "sticky_scope": True, "brackets": True, "highlight_occurrences": True,
    "align_parens": True, "reindent_paste": True, "autocomplete": True, "whitespace": False, "wrap": False,
    "minimap": False,
}
NO_RECORD = {"Nuovo", "Apri…", "Apri cartella…", "Riapri scheda chiusa", "Salva", "Salva con nome…", "Salva tutto",
             "Ricarica da disco", "Chiudi scheda", "Chiudi le altre schede", "Esci", "Trova / sostituisci…",
             "Cerca nei file…", "Vai a file…", "Vai al simbolo…", "Vai alla riga…", "Palette comandi…",
             "Barra laterale", "Schermo intero", "Dividi la vista", "Impostazioni formattazione SQL…"}


class Doc:
    """Stato di un documento aperto in una scheda."""

    def __init__(self, editor: CodeEditor, path: str | None = None):
        self.editor = editor
        self.path = path
        self.encoding = "utf-8"
        self.eol = "\n"
        self.disk_hash = ""
        self.untitled = 0  # numero progressivo dei documenti senza nome


def decode_bytes(raw: bytes) -> tuple[str, str]:
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig"), "utf-8-sig"
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            pass
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return raw.decode("latin-1"), "latin-1"


class FindBar(QWidget):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.find = QLineEdit(placeholderText="Cerca")
        self.repl = QLineEdit(placeholderText="Sostituisci con")
        self.case = QCheckBox("Maiusc/minusc")
        self.word = QCheckBox("Parola intera")
        self.regex = QCheckBox("Regex")
        self.regex.setToolTip("Regex (su più righe): \\n o \\r\\n = a capo, \\t = tab; nella sostituzione "
                              "\\1 o $1 = gruppo catturato")
        self.info = QLabel()
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 4, 6, 4)
        for w in (self.find, self.repl):
            row.addWidget(w, 1)
        for text, fn in (("Prossimo", lambda: self.step(True)), ("Precedente", lambda: self.step(False)),
                         ("Sostituisci", self.replace_one), ("Sostituisci tutto", self.replace_all)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        for w in (self.case, self.word, self.regex, self.info):
            row.addWidget(w)
        close = QPushButton("✕")
        close.setFixedWidth(28)
        close.clicked.connect(self.hide)
        row.addWidget(close)
        self.find.returnPressed.connect(lambda: self.step(True))
        self.find.textChanged.connect(lambda: self.update_highlights(move=True))
        for w in (self.case, self.word, self.regex):
            w.toggled.connect(lambda: self.update_highlights(move=True))
        self.hide()

    # -- pattern -----------------------------------------------------------

    def _compiled(self):
        text = self.find.text()
        if not text:
            return None
        try:
            return findutil.compile_pattern(text, regex=self.regex.isChecked(), case=self.case.isChecked(),
                                            word=self.word.isChecked())
        except re.error as exc:
            self.info.setText(f"regex non valida: {exc}")
            return None

    def _expand(self, m) -> str:
        return findutil.expand(m, self.repl.text(), regex=self.regex.isChecked())

    @staticmethod
    def _select(ed: CodeEditor, m) -> None:
        ed.clear_extra_cursors()
        ed.select_range(m.start(), m.end() - m.start())

    def update_highlights(self, move: bool = False) -> None:
        """Evidenzia tutte le corrispondenze e mostra quante sono; con `move` salta alla prima."""
        ed = self.win.editor()
        if not ed:
            return
        rx = self._compiled()
        if rx is None:
            ed.set_search(None)
            if not self.find.text():
                self.info.setText("")
            return
        n = ed.set_search(rx)
        self.info.setText(f"{n} corrispondenze" if n else "non trovato")
        if move and n:
            text = ed.toPlainText()
            m, _ = findutil.search_forward(rx, text, ed.textCursor().selectionStart())
            if m:
                self._select(ed, m)

    def hideEvent(self, e) -> None:
        for ed in self.win._all_editors():
            ed.set_search(None)
        super().hideEvent(e)

    def open(self) -> None:
        ed = self.win.editor()
        if ed and ed.textCursor().hasSelection() and "\u2029" not in ed.textCursor().selectedText():
            self.find.setText(ed.textCursor().selectedText())
        self.show()
        self.find.setFocus()
        self.find.selectAll()
        self.update_highlights()

    # -- azioni --------------------------------------------------------------

    def step(self, forward: bool) -> bool:
        ed = self.win.editor()
        rx = self._compiled()
        if not ed or rx is None:
            return False
        text = ed.toPlainText()
        cur = ed.textCursor()
        if forward:
            m, wrapped = findutil.search_forward(rx, text, cur.selectionEnd())
        else:
            m, wrapped = findutil.search_backward(rx, text, cur.selectionStart())
        if m is None:
            self.info.setText("non trovato")
            return False
        self.info.setText("ricominciato" if wrapped else "")
        self._select(ed, m)
        return True

    def replace_one(self) -> None:
        ed = self.win.editor()
        rx = self._compiled()
        if not ed or rx is None:
            return
        cur = ed.textCursor()
        if cur.hasSelection():
            m = rx.fullmatch(ed.toPlainText(), cur.selectionStart(), cur.selectionEnd())
            if m:
                cur.insertText(self._expand(m))
                ed.setTextCursor(cur)
        self.step(True)

    def replace_all(self) -> None:
        """Sostituisce tutto (o solo nella selezione, se c'è) in un unico passo di annulla."""
        ed = self.win.editor()
        rx = self._compiled()
        if not ed or rx is None:
            return
        text = ed.toPlainText()
        sel = ed.textCursor()
        # una selezione limita l'ambito solo se l'hai fatta tu: la corrispondenza corrente (selezionata
        # dalla ricerca mentre scrivi) non conta
        scoped = sel.hasSelection() and rx.fullmatch(text, sel.selectionStart(), sel.selectionEnd()) is None
        lo, hi = (sel.selectionStart(), sel.selectionEnd()) if scoped else (0, len(text))
        found = list(rx.finditer(text, lo, hi))
        if not found:
            self.info.setText("non trovato")
            return
        cur = QTextCursor(ed.document())
        cur.beginEditBlock()
        for m in reversed(found):         # dal fondo, così le posizioni restano valide
            cur.setPosition(m.start())
            cur.setPosition(m.end(), QTextCursor.MoveMode.KeepAnchor)
            cur.insertText(self._expand(m))
        cur.endEditBlock()
        self.info.setText(f"{len(found)} sostituzioni" + (" nella selezione" if scoped else ""))


class UpdateWorker(QThread):
    """Controlla o installa gli aggiornamenti senza bloccare la finestra."""

    checked = Signal(object)
    progress = Signal(int, int)
    installed = Signal(str)
    failed = Signal(str)

    def __init__(self, info: "updates.UpdateInfo | None" = None):
        super().__init__()
        self.info = info

    def run(self) -> None:
        try:
            if self.info is None:
                self.checked.emit(updates.check())
            else:
                self.installed.emit(updates.install(self.info, progress=lambda a, b: self.progress.emit(a, b)))
        except updates.UpdateError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # rete o disco: mai far cadere l'editor per un aggiornamento
            self.failed.emit(f"Errore imprevisto: {exc}")


class SplitView(QWidget):
    """Seconda vista dello stesso documento (stesso testo, cursore e scorrimento indipendenti)."""

    closed = Signal()

    def __init__(self, source: CodeEditor):
        super().__init__()
        self.source = source
        self.editor = CodeEditor(share=source)
        self.label = QLabel()
        self.label.setContentsMargins(8, 2, 8, 2)
        close = QPushButton("✕")
        close.setFixedWidth(28)
        close.setToolTip("Chiudi la vista divisa")
        close.clicked.connect(self.closed.emit)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.addWidget(self.label, 1)
        head.addWidget(close)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addLayout(head)
        lay.addWidget(self.editor, 1)


def apply_app_theme(app: QApplication, name: str) -> None:
    t = THEMES.get(name, THEMES[DEFAULT_THEME])
    app.setStyle("Fusion")
    p = QPalette()
    c = QColor
    p.setColor(QPalette.ColorRole.Window, c(t["gutter"]))
    p.setColor(QPalette.ColorRole.WindowText, c(t["fg"]))
    p.setColor(QPalette.ColorRole.Base, c(t["bg"]))
    p.setColor(QPalette.ColorRole.AlternateBase, c(t["gutter"]))
    p.setColor(QPalette.ColorRole.Text, c(t["fg"]))
    p.setColor(QPalette.ColorRole.Button, c(t["gutter"]))
    p.setColor(QPalette.ColorRole.ButtonText, c(t["fg"]))
    p.setColor(QPalette.ColorRole.ToolTipBase, c(t["gutter"]))
    p.setColor(QPalette.ColorRole.ToolTipText, c(t["fg"]))
    p.setColor(QPalette.ColorRole.PlaceholderText, c(t["gutter_fg"]))
    p.setColor(QPalette.ColorRole.Highlight, c(t["accent"]))
    p.setColor(QPalette.ColorRole.HighlightedText, c("#ffffff"))
    p.setColor(QPalette.ColorRole.Link, c(t["accent"]))
    app.setPalette(p)


class MainWindow(QMainWindow):
    def __init__(self, files: list[str] | None = None, restore: bool = True):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1200, 760)
        self.settings = QSettings("MiB", "MiB-Pad")
        self.theme = str(self.settings.value("theme", DEFAULT_THEME))
        if self.theme not in THEMES:
            self.theme = DEFAULT_THEME
        self.opts = {k: self._bool(self.settings.value("opt_" + k, v)) for k, v in DEFAULT_OPTS.items()}
        self.hot_exit = self._bool(self.settings.value("hot_exit", True))
        self.autosave = self._bool(self.settings.value("autosave", False))
        self.auto_update = self._bool(self.settings.value("auto_update", True))
        self._update_worker: UpdateWorker | None = None
        self.recent: list[str] = list(self.settings.value("recent", []) or [])
        self.docs: dict[CodeEditor, Doc] = {}
        self.split: SplitView | None = None
        self._recording = False
        self._macro: list = []
        self._actions_by_text: dict[str, QAction] = {}
        self.sql = {k: self._coerce(self.settings.value("sql_" + k, v), v) for k, v in SQL_DEFAULTS.items()}
        self._git_timer = QTimer(self, singleShot=True, interval=500)
        self._git_timer.timeout.connect(lambda: self._ed(lambda x: x.refresh_git()))
        self._closing = False
        self._closed: list[tuple[str, int]] = []
        self._project_cache: tuple[str, float, list[str]] = ("", 0.0, [])

        self.tabs = QTabWidget(documentMode=True, tabsClosable=True, movable=True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.findbar = FindBar(self)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.tabs)
        self.splitter.setChildrenCollapsible(False)
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.splitter, 1)
        lay.addWidget(self.findbar)
        self.setCentralWidget(central)

        self.tree = ProjectTree()
        self.tree.file_activated.connect(self.open_path)
        self.tree.path_renamed.connect(self._path_renamed)
        self.tree.path_deleted.connect(self._path_deleted)
        self.side = QDockWidget("Progetto", self)
        self.side.setWidget(self.tree)
        self.side.setObjectName("side")
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.side)
        self.side.hide()

        self.fif = FindInFiles()
        self.fif.open_at.connect(lambda p, line, col: self.open_path(p, line, col))
        self.fif.files_changed.connect(self._reload_many)
        self.bottom = QDockWidget("Cerca nei file", self)
        self.bottom.setWidget(self.fif)
        self.bottom.setObjectName("bottom")
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.bottom)
        self.bottom.hide()

        self.lbl_scope = QLabel()
        self.lbl_scope.setContentsMargins(8, 0, 8, 0)
        self.statusBar().addWidget(self.lbl_scope, 1)
        self.lbl_rec = QLabel()
        self.lbl_warn = QLabel()
        self.lbl_pos = QLabel()
        self.lbl_lang = QLabel()
        self.lbl_indent = QLabel()
        self.lbl_enc = QLabel()
        for w in (self.lbl_rec, self.lbl_warn, self.lbl_indent, self.lbl_lang, self.lbl_enc, self.lbl_pos):
            w.setContentsMargins(10, 0, 10, 0)
            self.statusBar().addPermanentWidget(w)

        self.watcher = QFileSystemWatcher(self)
        self.watcher.fileChanged.connect(lambda p: QTimer.singleShot(300, lambda: self._check_disk(p)))
        app = QApplication.instance()
        if app:
            app.applicationStateChanged.connect(self._app_state)
            apply_app_theme(app, self.theme)

        self._backup = QTimer(self, interval=8000)  # backup periodico delle modifiche
        self._backup.timeout.connect(self._backup_session)
        self._backup.start()
        if app:
            app.aboutToQuit.connect(self._backup_session)

        self._build_menus()
        geo = self.settings.value("geometry")
        if geo:
            self.restoreGeometry(geo)
        folder = ""
        if restore:
            folder = self._restore_session()
        if folder and os.path.isdir(folder):
            self.open_folder(folder)
        for f in files or []:
            self.open_path(f)
        if not self.docs:
            self.new_doc()
        QTimer.singleShot(4000, self._auto_check_updates)

    @staticmethod
    def _coerce(value, default):
        if isinstance(default, bool):
            return value if isinstance(value, bool) else str(value).lower() in ("true", "1", "yes")
        if isinstance(default, int):
            try:
                return int(value)
            except (TypeError, ValueError):
                return default
        return str(value)

    @staticmethod
    def _bool(v) -> bool:
        return v if isinstance(v, bool) else str(v).lower() in ("true", "1", "yes")

    # ------------------------------------------------------------------- menu

    def _act(self, menu, text, fn, shortcut=None, checkable=False, checked=False) -> QAction:
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.setCheckable(checkable)
        if checkable:
            a.setChecked(checked)
            a.toggled.connect(fn)
        else:
            def run(*_, fn=fn, name=text) -> None:
                if self._recording and name not in NO_RECORD:
                    self._macro.append(("act", name))
                fn()
            a.triggered.connect(run)
        menu.addAction(a)
        self._actions_by_text.setdefault(text, a)
        return a

    def _ed(self, fn) -> None:
        ed = self.editor()
        if ed:
            fn(ed)

    def _opt(self, name: str):
        def setter(on: bool) -> None:
            self.opts[name] = on
            for ed in self._all_editors():
                self.apply_opts(ed)
        return setter

    def _build_menus(self) -> None:
        mb = self.menuBar()
        E = lambda f: (lambda: self._ed(f))  # noqa: E731

        f = mb.addMenu("&File")
        self._act(f, "Nuovo", self.new_doc, "Ctrl+N")
        self._act(f, "Apri…", self.open_dialog, "Ctrl+O")
        self._act(f, "Apri cartella…", self.open_folder_dialog, "Ctrl+Shift+O")
        self.recent_menu = f.addMenu("Apri recenti")
        self._act(f, "Riapri scheda chiusa", self.reopen_closed, "Ctrl+Shift+T")
        f.addSeparator()
        self._act(f, "Salva", self.save, "Ctrl+S")
        self._act(f, "Salva con nome…", self.save_as, "Ctrl+Shift+S")
        self._act(f, "Salva tutto", self.save_all, "Ctrl+Alt+S")
        self._act(f, "Ricarica da disco", self.reload_current, "Ctrl+Alt+R")
        f.addSeparator()
        self._act(f, "Chiudi scheda", lambda: self.close_tab(self.tabs.currentIndex()), "Ctrl+W")
        self._act(f, "Chiudi le altre schede", self.close_others)
        f.addSeparator()
        self._act(f, "Esci", self.close, "Ctrl+Q")
        self._refresh_recent_menu()

        e = mb.addMenu("&Modifica")
        self._act(e, "Annulla", E(lambda x: (x.clear_extra_cursors(), x.undo())), "Ctrl+Z")
        self._act(e, "Ripeti", E(lambda x: x.redo()), "Ctrl+Y")
        e.addSeparator()
        self._act(e, "Taglia", E(lambda x: x.cut_text()), "Ctrl+X")
        self._act(e, "Copia", E(lambda x: x.copy_text()), "Ctrl+C")
        self._act(e, "Incolla", E(lambda x: x.paste_text()), "Ctrl+V")
        self._act(e, "Incolla senza rientro automatico", E(lambda x: x.paste_plain()), "Ctrl+Shift+V")
        self._act(e, "Seleziona tutto", E(lambda x: x.select_all_text()), "Ctrl+A")
        e.addSeparator()

        sel = e.addMenu("Selezione multipla")
        self._act(sel, "Aggiungi prossima occorrenza", E(lambda x: x.add_next_occurrence()), "Ctrl+D")
        self._act(sel, "Seleziona tutte le occorrenze", E(lambda x: x.select_all_occurrences()), "Ctrl+Shift+L")
        self._act(sel, "Aggiungi cursore sopra", E(lambda x: x.add_cursor_vertical(-1)), "Ctrl+Alt+Up")
        self._act(sel, "Aggiungi cursore sotto", E(lambda x: x.add_cursor_vertical(1)), "Ctrl+Alt+Down")
        self._act(sel, "Dividi selezione in righe", E(lambda x: x.split_selection_into_lines()))
        self._act(sel, "Un solo cursore", E(lambda x: x.clear_extra_cursors()))

        r = e.addMenu("Righe")
        self._act(r, "Duplica riga", E(lambda x: x.duplicate_line()), "Ctrl+Shift+D")
        self._act(r, "Elimina riga", E(lambda x: x.delete_line()), "Ctrl+Shift+K")
        self._act(r, "Inserisci riga sotto", E(lambda x: x.insert_line(True)), "Ctrl+Return")
        self._act(r, "Inserisci riga sopra", E(lambda x: x.insert_line(False)), "Ctrl+Shift+Return")
        self._act(r, "Sposta su", E(lambda x: x.move_lines(-1)), "Alt+Up")
        self._act(r, "Sposta giù", E(lambda x: x.move_lines(1)), "Alt+Down")
        self._act(r, "Unisci righe", E(lambda x: x.join_lines()), "Ctrl+J")
        self._act(r, "Seleziona riga", E(lambda x: x.select_line()), "Ctrl+L")
        r.addSeparator()
        self._act(r, "Ordina crescente", E(lambda x: x.transform_lines(textops.sort_lines)))
        self._act(r, "Ordina decrescente", E(lambda x: x.transform_lines(
            lambda ls: textops.sort_lines(ls, reverse=True))))
        self._act(r, "Ordina ignorando maiuscole", E(lambda x: x.transform_lines(
            lambda ls: textops.sort_lines(ls, ignore_case=True))))
        self._act(r, "Ordina per numero", E(lambda x: x.transform_lines(
            lambda ls: textops.sort_lines(ls, numeric=True))))
        self._act(r, "Inverti ordine", E(lambda x: x.transform_lines(lambda ls: ls[::-1])))
        self._act(r, "Rimuovi duplicate", E(lambda x: x.transform_lines(textops.unique_lines)))
        self._act(r, "Rimuovi righe vuote", E(lambda x: x.transform_lines(textops.remove_blank_lines)))
        self._act(r, "Rimuovi spazi a fine riga", E(lambda x: x.transform_lines(
            lambda ls: [ln.rstrip(" \t") for ln in ls])))

        c = e.addMenu("Maiuscole e stile")
        for label, fn in textops.CASE_OPS.items():
            self._act(c, label, E(lambda x, fn=fn: x.transform_text(fn)))

        self._act(e, "Commenta/decommenta", E(lambda x: x.toggle_comment()), "Ctrl+/")
        self._act(e, "Indenta", E(lambda x: x.indent_selection(1)), "Ctrl+]")
        self._act(e, "Riduci rientro", E(lambda x: x.indent_selection(-1)), "Ctrl+[")

        s = mb.addMenu("&Cerca")
        self._act(s, "Trova / sostituisci…", self.findbar.open, "Ctrl+F")
        self._act(s, "Trova successivo", lambda: self.findbar.step(True), "F3")
        self._act(s, "Trova precedente", lambda: self.findbar.step(False), "Shift+F3")
        self._act(s, "Cerca nei file…", self.find_in_files, "Ctrl+Shift+F")
        s.addSeparator()
        self._act(s, "Vai a file…", lambda: self.open_palette(""), "Ctrl+P")
        self._act(s, "Vai al simbolo…", lambda: self.open_palette("@"), "Ctrl+R")
        self._act(s, "Vai alla riga…", lambda: self.open_palette(":"), "Ctrl+G")
        self._act(s, "Palette comandi…", lambda: self.open_palette(">"), "Ctrl+Shift+P")
        s.addSeparator()
        self._act(s, "Segnalibro on/off", E(lambda x: x.toggle_bookmark()), "Ctrl+F2")
        self._act(s, "Segnalibro successivo", E(lambda x: x.goto_bookmark(True)), "F2")
        self._act(s, "Segnalibro precedente", E(lambda x: x.goto_bookmark(False)), "Shift+F2")
        self._act(s, "Cancella segnalibri", E(lambda x: x.clear_bookmarks()))

        v = mb.addMenu("&Visualizza")
        self._act(v, "Barra laterale", self.toggle_sidebar, "Ctrl+B")
        tm = v.addMenu("Tema")
        tg = QActionGroup(self)
        self.theme_actions: dict[str, QAction] = {}
        for name in THEMES:
            a = QAction(name, self, checkable=True)
            a.setChecked(name == self.theme)
            a.triggered.connect(lambda _=False, n=name: self.set_theme(n))
            tg.addAction(a)
            tm.addAction(a)
            self.theme_actions[name] = a
        self._act(v, "Mostra spazi e tab", self._opt("whitespace"), checkable=True, checked=self.opts["whitespace"])
        self._act(v, "A capo automatico", self._opt("wrap"), checkable=True, checked=self.opts["wrap"])
        self._act(v, "Ingrandisci", lambda: self._each(lambda x: x.zoom(1)), "Ctrl++")
        self._act(v, "Riduci", lambda: self._each(lambda x: x.zoom(-1)), "Ctrl+-")
        self._act(v, "Minimappa", self._opt("minimap"), checkable=True, checked=self.opts["minimap"])
        self._act(v, "Dividi la vista", self.toggle_split, "Ctrl+Alt+2")
        self._act(v, "Vista divisa: affiancata / sovrapposta", self.flip_split)
        self._act(v, "Schermo intero", self.toggle_fullscreen, "F11")
        v.addSeparator()
        fm = v.addMenu("Piega codice")
        self._act(fm, "Piega blocco corrente", E(lambda x: x.fold_current()), "Ctrl+Shift+[")
        self._act(fm, "Espandi blocco corrente", E(lambda x: x.unfold_current()), "Ctrl+Shift+]")
        self._act(fm, "Piega tutto", E(lambda x: x.fold_all()), "Ctrl+Alt+[")
        self._act(fm, "Espandi tutto", E(lambda x: x.unfold_all()), "Ctrl+Alt+]")
        lm = v.addMenu("Leggibilità del codice")
        for key, label in (("show_guides", "Guide di rientro"), ("rainbow_guides", "Guide colorate per livello"),
                           ("active_scope", "Evidenzia lo scope attivo"),
                           ("sticky_scope", "Intestazione scope fissa in alto"),
                           ("brackets", "Parentesi colorate per profondità"),
                           ("highlight_occurrences", "Evidenzia le occorrenze della selezione")):
            self._act(lm, label, self._opt(key), checkable=True, checked=self.opts[key])

        lg = mb.addMenu("&Linguaggio")
        grp = QActionGroup(self)
        self.lang_actions: dict[str, QAction] = {}
        for name in LANGUAGES:
            a = QAction(name, self, checkable=True)
            a.triggered.connect(lambda _=False, n=name: self.set_language(n))
            grp.addAction(a)
            lg.addAction(a)
            self.lang_actions[name] = a

        im = mb.addMenu("&Rientro")
        igrp = QActionGroup(self)
        self.indent_actions: dict[tuple[bool, int], QAction] = {}
        for tabs, w, label in ((False, 2, "2 spazi"), (False, 4, "4 spazi"), (False, 8, "8 spazi"),
                               (True, 4, "Tab (larghezza 4)"), (True, 8, "Tab (larghezza 8)")):
            a = QAction(label, self, checkable=True)
            a.triggered.connect(lambda _=False, t=tabs, ww=w: self.set_indent(ind.IndentStyle(t, ww)))
            igrp.addAction(a)
            im.addAction(a)
            self.indent_actions[(tabs, w)] = a
        im.addSeparator()
        self._act(im, "Riformatta i rientri (selezione o documento)", self.reindent, "Ctrl+Shift+I")
        self._act(im, "Converti il rientro in spazi", lambda: self.convert_indent(False))
        self._act(im, "Converti il rientro in tab", lambda: self.convert_indent(True))
        im.addSeparator()
        self._act(im, "Rientro intelligente", self._opt("smart_indent"), checkable=True,
                  checked=self.opts["smart_indent"])
        self._act(im, "Allinea le parentesi aperte (stile PEP 8)", self._opt("align_parens"), checkable=True,
                  checked=self.opts["align_parens"])
        self._act(im, "Rientro automatico all'incolla", self._opt("reindent_paste"), checkable=True,
                  checked=self.opts["reindent_paste"])
        self._act(im, "Chiusura automatica coppie ()[]{}\"\"", self._opt("auto_pairs"), checkable=True,
                  checked=self.opts["auto_pairs"])
        self._act(im, "Completamento automatico", self._opt("autocomplete"), checkable=True,
                  checked=self.opts["autocomplete"])

        g = mb.addMenu("&Git")
        self._act(g, "Cambiamento successivo", E(lambda x: x.goto_change(True)), "Alt+.")
        self._act(g, "Cambiamento precedente", E(lambda x: x.goto_change(False)), "Alt+,")
        self._act(g, "Annulla la modifica in questo blocco", E(lambda x: self._revert_hunk(x)), "Ctrl+Alt+Z")
        self._act(g, "Confronta con HEAD", self.diff_with_head)
        self._act(g, "Aggiorna lo stato git", self.refresh_git_all)

        q = mb.addMenu("&SQL")
        self._act(q, "Formatta SQL (selezione o documento)", lambda: self.sql_run("format"), "Ctrl+Alt+F")
        self._act(q, "Formatta l'istruzione corrente", lambda: self.sql_run("statement"), "Ctrl+Alt+Shift+F")
        self._act(q, "Comprimi / espandi (alterna)", lambda: self.sql_run("toggle"), "Ctrl+Alt+K")
        self._act(q, "Comprimi su una riga", lambda: self.sql_run("compact"))
        self._act(q, "Espandi (annulla la compressione)", lambda: self.sql_run("format"))
        q.addSeparator()
        self._act(q, "Parole chiave MAIUSCOLE", lambda: self.sql_run("upper"))
        self._act(q, "Parole chiave minuscole", lambda: self.sql_run("lower"))
        q.addSeparator()
        self._act(q, "Impostazioni formattazione SQL…", self.sql_settings)

        mm = mb.addMenu("&Macro")
        self._act(mm, "Registra / ferma macro", self.toggle_recording, "Ctrl+Alt+M")
        self._act(mm, "Riproduci macro", lambda: self.play_macro(), "F9")
        self._act(mm, "Riproduci più volte…", self.play_macro_n)
        self._act(mm, "Salva macro corrente…", self.save_macro)
        self.macro_menu = mm.addMenu("Macro salvate")
        self._refresh_macro_menu()

        t = mb.addMenu("&Strumenti")
        em = t.addMenu("Fine riga")
        self._act(em, "Unix (LF)", lambda: self.set_eol("\n"))
        self._act(em, "Windows (CRLF)", lambda: self.set_eol("\r\n"))
        cm = t.addMenu("Codifica di salvataggio")
        for label, enc in ENCODINGS:
            self._act(cm, label, lambda enc=enc: self.set_encoding(enc))
        self._act(t, "Statistiche del testo", self.show_stats)
        t.addSeparator()
        self._act(t, "Ripristina la sessione all'avvio (senza chiedere di salvare)",
                  lambda on: setattr(self, "hot_exit", on), checkable=True, checked=self.hot_exit)
        self._act(t, "Salva automaticamente quando perdo il focus",
                  lambda on: setattr(self, "autosave", on), checkable=True, checked=self.autosave)

        self._act(t, "Controlla gli aggiornamenti all'avvio",
                  lambda on: setattr(self, "auto_update", on), checkable=True, checked=self.auto_update)

        h = mb.addMenu("&?")
        self._act(h, "Cerca aggiornamenti…", lambda: self.check_updates(manual=True))
        self._act(h, "Informazioni", lambda: QMessageBox.about(
            self, APP_NAME, f"{APP_NAME} {__version__}\nEditor di testo per sviluppatori."))

    # ------------------------------------------------------------- opzioni

    def apply_opts(self, ed: CodeEditor) -> None:
        o = self.opts
        ed.smart_indent = o["smart_indent"]
        ed.auto_pairs = o["auto_pairs"]
        ed.show_guides = o["show_guides"]
        ed.rainbow_guides = o["rainbow_guides"]
        ed.active_scope = o["active_scope"]
        ed.sticky_scope = o["sticky_scope"]
        ed.align_parens = o["align_parens"]
        ed.reindent_paste = o["reindent_paste"]
        ed.autocomplete = o["autocomplete"]
        ed.highlight_occurrences = o["highlight_occurrences"]
        ed.highlighter.set_brackets(o["brackets"])
        ed.set_show_whitespace(o["whitespace"])
        ed.set_wrap(o["wrap"])
        ed.set_minimap(o["minimap"])
        ed._update_sticky()
        ed.viewport().update()

    def _all_editors(self) -> list[CodeEditor]:
        return list(self.docs) + ([self.split.editor] if self.split else [])

    def _each(self, fn) -> None:
        for ed in self._all_editors():
            fn(ed)

    # ------------------------------------------------------------- documenti

    def editor(self) -> CodeEditor | None:
        if self.split is not None and QApplication.focusWidget() is self.split.editor:
            return self.split.editor
        w = self.tabs.currentWidget()
        return w if isinstance(w, CodeEditor) else None

    @staticmethod
    def _name(d: Doc) -> str:
        return Path(d.path).name if d.path else f"senza nome {d.untitled}"

    def _doc_for(self, ed: CodeEditor | None) -> Doc | None:
        if ed is None:
            return None
        if self.split is not None and ed is self.split.editor:
            ed = self.split.source
        return self.docs.get(ed)

    def doc(self) -> Doc | None:
        return self._doc_for(self.editor())

    def _all_words(self) -> set[str]:
        out: set[str] = set()
        for ed in self.docs:
            if ed is not self.sender() and len(out) < 40000:
                out.update(ed._model.stringList())
        return out

    def new_doc(self, path: str | None = None, text: str = "") -> Doc:
        ed = CodeEditor()
        ed.setProperty("route_std_shortcuts", True)
        ed.apply_theme(self.theme)
        ed.setPlainText(text)
        ed.document().setModified(False)
        doc = Doc(ed, path)
        doc.disk_hash = session.digest(text)
        if not path:
            used = {x.untitled for x in self.docs.values() if not x.path}
            doc.untitled = next(n for n in range(1, len(used) + 2) if n not in used)
        self.docs[ed] = doc
        ed.word_provider = self._all_words
        self.apply_opts(ed)
        ed.detect_and_set(path)
        ed.document().modificationChanged.connect(lambda *_: self._refresh_title(ed))
        ed.text_activity.connect(self._update_status)
        ed.document().contentsChanged.connect(self._git_timer.start)
        if self._recording:
            ed.recorder = self._macro
        idx = self.tabs.addTab(ed, self._name(doc))
        self.tabs.setTabToolTip(idx, path or "")
        self.tabs.setCurrentIndex(idx)
        if path and os.path.exists(path):
            self.watcher.addPath(path)
        ed._on_idle()
        ed.setFocus()
        QTimer.singleShot(0, lambda: self._git_load(doc))
        return doc

    def open_dialog(self) -> None:
        start = self.tree.root or str(Path.home())
        files, _ = QFileDialog.getOpenFileNames(self, "Apri file", start)
        for f in files:
            self.open_path(f)

    def open_path(self, path: str, line: int = 0, col: int = 0) -> None:
        path = str(Path(path).resolve())
        for ed, d in self.docs.items():
            if d.path == path:
                self.tabs.setCurrentWidget(ed)
                if line:
                    ed.go_to_line(line, col)
                ed.setFocus()
                return
        try:
            raw = Path(path).read_bytes()
        except OSError as exc:
            QMessageBox.warning(self, APP_NAME, f"Impossibile aprire {path}:\n{exc}")
            return
        if textops.looks_binary(raw):
            r = QMessageBox.question(self, APP_NAME, f"«{os.path.basename(path)}» sembra un file binario. "
                                     "Aprirlo comunque come testo?")
            if r != QMessageBox.StandardButton.Yes:
                return
        text, enc = decode_bytes(raw)
        eol = "\r\n" if "\r\n" in text else "\n"
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        # sostituisce una scheda vuota e intatta
        cur = self.doc()
        if cur and not cur.path and not cur.editor.document().isModified() and not cur.editor.toPlainText() \
                and len(self.docs) == 1:
            self.close_tab(self.tabs.currentIndex(), remember=False, keep_one=False)
        doc = self.new_doc(path, text)
        doc.encoding, doc.eol = enc, eol
        self._add_recent(path)
        if line:
            doc.editor.go_to_line(line, col)
        self._update_status()

    def save(self) -> bool:
        d = self.doc()
        if not d:
            return False
        return self._write(d) if d.path else self.save_as()

    def save_as(self) -> bool:
        d = self.doc()
        if not d:
            return False
        path, _ = QFileDialog.getSaveFileName(self, "Salva con nome", d.path or self.tree.root or "")
        if not path:
            return False
        if d.path:
            self.watcher.removePath(d.path)
        d.path = path
        d.editor.detect_and_set(path)
        self.tabs.setTabText(self.tabs.indexOf(d.editor), Path(path).name)
        self.tabs.setTabToolTip(self.tabs.indexOf(d.editor), path)
        self._add_recent(path)
        return self._write(d)

    def save_all(self) -> None:
        cur = self.tabs.currentIndex()
        for i in range(self.tabs.count()):
            ed = self.tabs.widget(i)
            d = self.docs.get(ed)
            if d and d.path and ed.document().isModified():
                self._write(d)
        self.tabs.setCurrentIndex(cur)

    def _write(self, d: Doc) -> bool:
        text = d.editor.toPlainText()
        try:
            data = text.replace("\n", d.eol).encode(d.encoding, errors="replace")
            self.watcher.removePath(d.path)
            Path(d.path).write_bytes(data)
        except OSError as exc:
            QMessageBox.warning(self, APP_NAME, f"Salvataggio fallito:\n{exc}")
            return False
        finally:
            if d.path and os.path.exists(d.path):
                self.watcher.addPath(d.path)
        d.disk_hash = session.digest(text)
        d.editor.document().setModified(False)
        self.statusBar().showMessage(f"Salvato {d.path}", 3000)
        QTimer.singleShot(0, lambda: self._git_load(d))
        return True

    def close_tab(self, index: int, remember: bool = True, keep_one: bool = True) -> bool:
        ed = self.tabs.widget(index)
        if not isinstance(ed, CodeEditor):
            return True
        d = self.docs[ed]
        if ed.document().isModified():
            self.tabs.setCurrentIndex(index)
            name = self.tabs.tabText(index).rstrip(" ●")
            r = QMessageBox.question(self, APP_NAME, f"Salvare le modifiche a «{name}»?",
                                     QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
                                     | QMessageBox.StandardButton.Cancel)
            if r == QMessageBox.StandardButton.Cancel or \
                    (r == QMessageBox.StandardButton.Save and not self.save()):
                return False
        if self.split is not None and self.split.source is ed:
            self.close_split()
        if remember and d.path:
            self._closed.append((d.path, ed.textCursor().position()))
            del self._closed[:-20]
        if d.path:
            self.watcher.removePath(d.path)
        self.tabs.removeTab(index)
        self.docs.pop(ed, None)
        ed.deleteLater()
        if keep_one and not self.docs:
            self.new_doc()
        return True

    def close_others(self) -> None:
        keep = self.tabs.currentWidget()
        for i in reversed(range(self.tabs.count())):
            if self.tabs.widget(i) is not keep and not self.close_tab(i):
                return

    def reopen_closed(self) -> None:
        while self._closed:
            path, pos = self._closed.pop()
            if os.path.exists(path):
                self.open_path(path)
                ed = self.editor()
                if ed:
                    c = ed.textCursor()
                    c.setPosition(min(pos, ed.document().characterCount() - 1))
                    ed.setTextCursor(c)
                    ed.centerCursor()
                return

    def reload_current(self) -> None:
        d = self.doc()
        if d and d.path:
            if d.editor.document().isModified():
                r = QMessageBox.question(self, APP_NAME, "Ci sono modifiche non salvate: ricaricare dal disco?")
                if r != QMessageBox.StandardButton.Yes:
                    return
            self._reload(d)

    # ---------------------------------------------------- file su disco / recenti

    def _read_disk(self, path: str) -> tuple[str, str, str] | None:
        try:
            text, enc = decode_bytes(Path(path).read_bytes())
        except OSError:
            return None
        eol = "\r\n" if "\r\n" in text else "\n"
        return text.replace("\r\n", "\n").replace("\r", "\n"), enc, eol

    def _reload(self, d: Doc) -> None:
        res = self._read_disk(d.path)
        if res is None:
            return
        text, enc, eol = res
        ed = d.editor
        pos = ed.textCursor().position()
        scroll = ed.verticalScrollBar().value()
        ed.setPlainText(text)
        c = ed.textCursor()
        c.setPosition(min(pos, len(text)))
        ed.setTextCursor(c)
        ed.verticalScrollBar().setValue(scroll)
        ed.document().setModified(False)
        d.encoding, d.eol, d.disk_hash = enc, eol, session.digest(text)
        self.statusBar().showMessage(f"Ricaricato {d.path}", 3000)

    def _reload_many(self, paths: list[str]) -> None:
        for d in list(self.docs.values()):
            if d.path in paths and not d.editor.document().isModified():
                self._reload(d)

    def _check_disk(self, path: str) -> None:
        d = next((x for x in self.docs.values() if x.path == path), None)
        if d is None:
            return
        if not os.path.exists(path):
            self.statusBar().showMessage(f"«{os.path.basename(path)}» non esiste più su disco", 6000)
            return
        if path not in self.watcher.files():
            self.watcher.addPath(path)
        res = self._read_disk(path)
        if res is None or session.digest(res[0]) == d.disk_hash:
            return
        if not d.editor.document().isModified():
            self._reload(d)
            return
        r = QMessageBox.question(self, APP_NAME, f"«{os.path.basename(path)}» è stato modificato "
                                 "da un altro programma. Ricaricarlo e perdere le tue modifiche?")
        if r == QMessageBox.StandardButton.Yes:
            self._reload(d)
        else:
            d.disk_hash = session.digest(res[0])

    def _path_renamed(self, old: str, new: str) -> None:
        for ed, d in self.docs.items():
            if d.path == old:
                self.watcher.removePath(old)
                d.path = new
                self.watcher.addPath(new)
                ed.detect_and_set(new)
                self.tabs.setTabText(self.tabs.indexOf(ed), Path(new).name)

    def _path_deleted(self, path: str) -> None:
        for ed, d in list(self.docs.items()):
            if d.path and (d.path == path or d.path.startswith(path + os.sep)):
                d.path = None
                self.watcher.removePath(path)
                ed.document().setModified(True)
                self._refresh_title(ed)

    def _add_recent(self, path: str) -> None:
        self.recent = [path] + [p for p in self.recent if p != path]
        del self.recent[15:]
        self._refresh_recent_menu()

    def _refresh_recent_menu(self) -> None:
        self.recent_menu.clear()
        for p in self.recent:
            if os.path.exists(p):
                self.recent_menu.addAction(os.path.basename(p) + "    " + os.path.dirname(p),
                                           lambda p=p: self.open_path(p))
        self.recent_menu.setEnabled(not self.recent_menu.isEmpty())

    def _app_state(self, state) -> None:
        if self.autosave and state != Qt.ApplicationState.ApplicationActive:
            self.save_all()
        if state == Qt.ApplicationState.ApplicationActive:
            QTimer.singleShot(200, self.refresh_git_all)

    # --------------------------------------------------------------- cartella

    def open_folder_dialog(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Apri cartella", self.tree.root or str(Path.home()))
        if d:
            self.open_folder(d)

    def open_folder(self, path: str) -> None:
        path = str(Path(path).resolve())
        self.tree.set_root(path)
        self.fif.set_root(path)
        self.side.show()
        self._project_cache = ("", 0.0, [])
        self.setWindowTitle(f"{Path(path).name} — {APP_NAME}")

    def toggle_sidebar(self) -> None:
        self.side.setVisible(not self.side.isVisible())

    def toggle_fullscreen(self) -> None:
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def find_in_files(self) -> None:
        if not self.tree.root:
            self.open_folder_dialog()
            if not self.tree.root:
                return
        ed = self.editor()
        sel = ""
        if ed and ed.textCursor().hasSelection() and " " not in ed.textCursor().selectedText():
            sel = ed.textCursor().selectedText()
        self.bottom.show()
        self.fif.focus_query(sel)

    def _project_files(self) -> list[str]:
        root = self.tree.root
        if not root:
            return []
        cached_root, ts, files = self._project_cache
        if cached_root == root and time.time() - ts < 30:
            return files
        out: list[str] = []
        for dirpath, dirs, names in os.walk(root):
            dirs[:] = [d for d in dirs if d not in textops.IGNORED_DIRS]
            for n in names:
                if Path(n).suffix.lower() not in textops.BINARY_EXT:
                    out.append(os.path.relpath(os.path.join(dirpath, n), root))
            if len(out) > 30000:
                break
        self._project_cache = (root, time.time(), out)
        return out

    # ----------------------------------------------------------------- palette

    def open_palette(self, prefix: str) -> None:
        p = Palette(self, self._palette_items, self.theme)
        p.open(prefix)
        self._palette = p

    def _menu_actions(self) -> list[tuple[str, QAction]]:
        out: list[tuple[str, QAction]] = []

        def walk(menu: QMenu, trail: str) -> None:
            for a in menu.actions():
                if a.menu():
                    walk(a.menu(), trail + a.text().replace("&", "") + " › ")
                elif not a.isSeparator() and a.text():
                    out.append((trail + a.text().replace("&", ""), a))

        for top in self.menuBar().actions():
            if top.menu():
                walk(top.menu(), top.text().replace("&", "") + " › ")
        return out

    def _palette_items(self, text: str) -> tuple[list[Item], str]:
        ed = self.editor()
        if text.startswith(">"):
            q = text[1:].strip()
            acts = self._menu_actions()
            names = [n for n, _ in acts]
            by_name = dict(acts)
            items = []
            for n in (textops.fuzzy_filter(q, names, 80) if q else names[:80]):
                a = by_name[n]
                items.append(Item(n, a.shortcut().toString(), a.trigger))
            return items, "Comandi"
        if text.startswith(":"):
            q = text[1:].strip()
            if q.isdigit() and ed:
                n = int(q)
                return [Item(f"Vai alla riga {n}", "", lambda: (ed.go_to_line(n), ed.setFocus()))], \
                    f"1 – {ed.blockCount()}"
            return [], "Digita il numero di riga"
        if text.startswith("@"):
            q = text[1:].strip()
            if not ed:
                return [], ""
            syms = textops.extract_symbols(ed.toPlainText(), ed.language)
            names = [f"{name}\0{n}\0{kind}" for n, kind, name in syms]
            if q:
                keep = textops.fuzzy_filter(q, [s.split("\0")[0] for s in names], 200)
                order = {nm: i for i, nm in enumerate(keep)}
                syms = sorted([s for s in syms if s[2] in order], key=lambda s: order[s[2]])
            items = [Item(name, f"{kind}  riga {n}", lambda n=n: (ed.go_to_line(n), ed.setFocus()))
                     for n, kind, name in syms[:200]]
            return items, "Simboli del file corrente" if items else "Nessun simbolo trovato"
        # file
        m = re.match(r"^(.*?)(?::(\d+))?$", text.strip())
        q, line = (m.group(1), int(m.group(2) or 0)) if m else (text, 0)
        root = self.tree.root
        cands: dict[str, str] = {}
        for d in self.docs.values():
            if d.path:
                cands[os.path.relpath(d.path, root) if root and d.path.startswith(root) else d.path] = d.path
        for rel in self._project_files():
            cands.setdefault(rel, os.path.join(root, rel))
        for rec in self.recent:
            cands.setdefault(rec, rec)
        names = list(cands)
        shown = textops.fuzzy_filter(q, names, 100) if q else names[:100]
        items = [Item(os.path.basename(n), os.path.dirname(n),
                      lambda p=cands[n]: self.open_path(p, line)) for n in shown]
        hint = "Vai a file  ·  >comandi  @simboli  :riga" + ("" if root else "  ·  apri una cartella per cercare nel progetto")
        return items, hint

    # ----------------------------------------------------------- azioni varie

    def set_theme(self, theme: str) -> None:
        self.theme = theme
        app = QApplication.instance()
        if app:
            apply_app_theme(app, theme)
        self._each(lambda x: x.apply_theme(theme))
        if theme in self.theme_actions:
            self.theme_actions[theme].setChecked(True)

    def set_language(self, name: str) -> None:
        self._ed(lambda x: x.set_language(name))
        self._sync_split()
        self._update_status()

    def set_indent(self, style: ind.IndentStyle) -> None:
        self._ed(lambda x: x.set_indent_style(style))
        self._sync_split()
        self._update_status()

    def set_eol(self, eol: str) -> None:
        d = self.doc()
        if d:
            d.eol = eol
            d.editor.document().setModified(True)
            self._update_status()

    def set_encoding(self, enc: str) -> None:
        d = self.doc()
        if d:
            d.encoding = enc
            d.editor.document().setModified(True)
            self._update_status()

    def reindent(self) -> None:
        ed = self.editor()
        if ed:
            n = ed.reindent()
            self.statusBar().showMessage(f"Rientri sistemati su {n} righe" if n else "Rientri già corretti", 4000)

    def convert_indent(self, to_tabs: bool) -> None:
        ed = self.editor()
        if ed:
            n = ed.convert_indentation(to_tabs)
            self.statusBar().showMessage(f"Rientro convertito su {n} righe", 4000)
            self._update_status()

    def show_stats(self) -> None:
        ed = self.editor()
        if not ed:
            return
        cur = ed.textCursor()
        text = cur.selectedText().replace(" ", "\n") if cur.hasSelection() else ed.toPlainText()
        st = textops.text_stats(text)
        what = "selezione" if cur.hasSelection() else "documento"
        QMessageBox.information(self, "Statistiche", f"{what.capitalize()}:\n\nRighe: {st['righe']}\n"
                                f"Parole: {st['parole']}\nCaratteri: {st['caratteri']}\n"
                                f"Caratteri senza spazi: {st['senza_spazi']}")

    # ------------------------------------------------------------ vista divisa

    def toggle_split(self) -> None:
        if self.split is not None:
            self.close_split()
            return
        src = self.tabs.currentWidget()
        if not isinstance(src, CodeEditor):
            return
        sv = SplitView(src)
        sv.closed.connect(self.close_split)
        ed = sv.editor
        ed.setProperty("route_std_shortcuts", True)
        ed.allow_fold = False
        ed.apply_theme(self.theme)
        ed.word_provider = self._all_words
        ed.text_activity.connect(self._update_status)
        self.split = sv
        self.apply_opts(ed)
        self.splitter.addWidget(sv)
        self._sync_split()
        total = self.splitter.width() if self.splitter.orientation() == Qt.Orientation.Horizontal \
            else self.splitter.height()
        self.splitter.setSizes([total // 2, total // 2])
        ed.setFocus()

    def _sync_split(self) -> None:
        sv = self.split
        if sv is None:
            return
        sv.editor.language = sv.source.language
        sv.editor.style_ = sv.source.style_
        sv.editor._apply_tab_stop()
        d = self.docs.get(sv.source)
        sv.label.setText(self._name(d) if d else "")

    def close_split(self) -> None:
        sv, self.split = self.split, None
        if sv is not None:
            sv.hide()
            sv.setParent(None)
            sv.deleteLater()

    def flip_split(self) -> None:
        o = self.splitter.orientation()
        self.splitter.setOrientation(Qt.Orientation.Vertical if o == Qt.Orientation.Horizontal
                                     else Qt.Orientation.Horizontal)

    # ------------------------------------------------------------------ git

    def _git_load(self, d: Doc) -> None:
        if d.editor not in self.docs:
            return
        d.editor.set_git_base(gitutil.head_lines(d.path) if d.path else None)

    def refresh_git_all(self) -> None:
        for d in list(self.docs.values()):
            if d.path:
                self._git_load(d)

    def _revert_hunk(self, ed: CodeEditor) -> None:
        if ed.git_old is None:
            self.statusBar().showMessage("Il file non è tracciato da git", 4000)
        elif not ed.revert_hunk():
            self.statusBar().showMessage("Nessuna modifica git su questa riga", 4000)

    def diff_with_head(self) -> None:
        ed, d = self.editor(), self.doc()
        if not ed or not d or ed.git_old is None:
            self.statusBar().showMessage("Il file non è tracciato da git", 4000)
            return
        doc = ed.document()
        new = [doc.findBlockByNumber(i).text() for i in range(doc.blockCount())]
        text = gitutil.unified(ed.git_old, new, Path(d.path).name)
        if not text:
            self.statusBar().showMessage("Nessuna differenza rispetto a HEAD", 4000)
            return
        nd = self.new_doc(None, text + "\n")
        nd.editor.set_language("diff")
        nd.editor.document().setModified(False)
        self._update_status()

    # ------------------------------------------------------------------ SQL

    def sql_settings(self) -> None:
        ed = self.editor()
        dlg = SqlSettingsDialog(self, self.sql, ed.style_.unit if ed else "    ")
        if dlg.exec():
            self.sql = dlg.values()

    def _sql_options(self, ed: CodeEditor) -> sqlformat.SqlOptions:
        return sqlformat.SqlOptions(unit=ed.style_.unit, **self.sql)

    @staticmethod
    def _sql_report(report, base: str) -> str:
        """Dice quante istruzioni sono state formattate e quali no, e perché."""
        if report is None:
            return base
        parts = [f"{base}: {report.formatted + report.inside} istruzioni"]
        if report.inside:
            parts.append(f"{report.inside} nel corpo di procedure, funzioni o trigger")
        if report.verbatim:
            parts.append(f"{report.verbatim} blocchi procedurali non riconosciuti lasciati com'erano "
                         "(es. T-SQL con IF senza THEN)")
        if report.failed:
            parts.append(f"{report.failed} non formattate per un costrutto non riconosciuto")
        return ", ".join(parts)

    def sql_run(self, kind: str) -> None:
        ed = self.editor()
        if not ed:
            return
        full = ed.toPlainText()
        cur = ed.textCursor()
        orig = cur.position()
        if kind == "statement":
            a, b = sqlformat.statement_range(full, orig)
        elif cur.hasSelection():
            a, b = cur.selectionStart(), cur.selectionEnd()
        else:
            a, b = 0, len(full)
        chunk = full[a:b]
        core = chunk.strip()
        if not core:
            return
        lead = chunk[:len(chunk) - len(chunk.lstrip())]
        trail = chunk[len(chunk.rstrip()):]
        opts = self._sql_options(ed)
        report = None
        if kind == "toggle":
            kind = "format" if sqlformat.is_compact(core) else "compact"
        if kind in ("format", "statement"):
            report = sqlformat.format_sql_ex(core, opts)
            res = report.text
        elif kind == "compact":
            res = sqlformat.compact_sql(core, opts)
        else:
            res = sqlformat.change_keyword_case(core, kind, kind)
        if kind in ("format", "statement") and (a > 0 or cur.hasSelection()):
            # SQL dentro altro codice: le righe successive alla prima mantengono il rientro della riga
            line_start = full.rfind("\n", 0, a) + 1
            base = ind.leading_whitespace(full[line_start:a + len(lead)] if lead.strip() == "" else "")
            base = base or ind.leading_whitespace(full[line_start:])
            if base:
                first, *rest = res.split("\n")
                res = "\n".join([first] + [base + x if x else x for x in rest])
        new = lead + res + trail
        if new == chunk:
            self.statusBar().showMessage(self._sql_report(report, "SQL già formattato"), 6000)
            return
        c = QTextCursor(ed.document())
        c.beginEditBlock()
        c.setPosition(a)
        c.setPosition(b, QTextCursor.MoveMode.KeepAnchor)
        c.insertText(new)
        c.endEditBlock()
        c.setPosition(min(a + len(new), ed.document().characterCount() - 1))
        ed.setTextCursor(c)
        label = "SQL compresso (Ctrl+Z per annullare)" if kind == "compact" else "SQL formattato"
        self.statusBar().showMessage(self._sql_report(report, label), 8000)

    # ---------------------------------------------------------------- macro

    def toggle_recording(self) -> None:
        if not self._recording:
            self._macro = []
            self._recording = True
            for ed in self._all_editors():
                ed.recorder = self._macro
            self.lbl_rec.setText("● REC")
            self.lbl_rec.setStyleSheet("color:#e5484d;font-weight:bold;")
            self.statusBar().showMessage("Registrazione macro avviata (Ctrl+Alt+M per fermare)", 4000)
        else:
            self._recording = False
            for ed in self._all_editors():
                ed.recorder = None
            self.lbl_rec.setText("")
            self.statusBar().showMessage(f"Macro registrata: {len(self._macro)} passi (F9 per riprodurla)", 5000)

    def play_macro(self, times: int = 1, macro: list | None = None) -> None:
        steps = macro if macro is not None else self._macro
        if self._recording:
            self.toggle_recording()
        if not steps:
            self.statusBar().showMessage("Nessuna macro registrata", 3000)
            return
        for _ in range(max(1, times)):
            for step in list(steps):
                if step[0] == "key":
                    ed = self.editor()
                    if ed:
                        ed.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, step[1],
                                                   Qt.KeyboardModifier(step[2]), step[3]))
                else:
                    act = self._actions_by_text.get(step[1])
                    if act:
                        act.trigger()

    def play_macro_n(self) -> None:
        n, ok = QInputDialog.getInt(self, "Riproduci macro", "Quante volte:", 10, 1, 100000)
        if ok:
            self.play_macro(n)

    def _macro_dir(self) -> Path:
        return session.CONFIG / "macros"

    def save_macro(self) -> None:
        if not self._macro:
            self.statusBar().showMessage("Nessuna macro da salvare", 3000)
            return
        name, ok = QInputDialog.getText(self, "Salva macro", "Nome della macro:")
        name = re.sub(r"[^\w\- ]", "", name).strip()
        if not ok or not name:
            return
        d = self._macro_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{name}.json").write_text(json.dumps(self._macro), "utf-8")
        self._refresh_macro_menu()

    def _refresh_macro_menu(self) -> None:
        self.macro_menu.clear()
        d = self._macro_dir()
        files = sorted(d.glob("*.json")) if d.is_dir() else []
        for f in files:
            self.macro_menu.addAction(f.stem, lambda f=f: self._run_saved_macro(f))
        self.macro_menu.setEnabled(bool(files))

    def _run_saved_macro(self, path: Path) -> None:
        try:
            steps = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            return
        self._macro = steps
        self.play_macro()

    # --------------------------------------------------------- aggiornamenti

    def _auto_check_updates(self) -> None:
        if os.environ.get("MIBPAD_NO_UPDATE_CHECK") or not self.auto_update or self._closing:
            return
        last = float(self.settings.value("last_update_check", 0) or 0)
        if time.time() - last < 6 * 3600:
            return
        self.check_updates(manual=False)

    def check_updates(self, manual: bool = True) -> None:
        if self._update_worker is not None and self._update_worker.isRunning():
            return
        w = UpdateWorker()
        self._update_worker = w
        w.checked.connect(lambda info: self._on_checked(info, manual))
        w.failed.connect(lambda msg: QMessageBox.warning(self, APP_NAME, msg) if manual else None)
        if manual:
            self.statusBar().showMessage("Controllo aggiornamenti…", 3000)
        w.start()

    def _on_checked(self, info: "updates.UpdateInfo", manual: bool) -> None:
        self.settings.setValue("last_update_check", time.time())
        if not info.newer:
            if manual:
                QMessageBox.information(self, APP_NAME, f"MiB-Pad è aggiornato (versione {info.current}).")
            return
        box = QMessageBox(self)
        box.setWindowTitle("Aggiornamento disponibile")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(f"È disponibile MiB-Pad {info.latest} (hai la {info.current}).")
        box.setDetailedText(info.notes.strip()[:4000] or "Nessuna nota di rilascio.")
        can_install = info.mode == "installed" and info.asset is not None and info.checksum is not None
        yes = box.addButton("Aggiorna ora" if can_install else "Apri la pagina della release",
                            QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Più tardi", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not yes:
            return
        if can_install:
            self._install_update(info)
        elif info.url:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl(info.url))

    def _install_update(self, info: "updates.UpdateInfo") -> None:
        dlg = QProgressDialog(f"Scarico MiB-Pad {info.latest}…", None, 0, 0, self)
        dlg.setWindowTitle("Aggiornamento")
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setCancelButton(None)
        w = UpdateWorker(info)
        self._update_worker = w

        def progress(done: int, total: int) -> None:
            if total:
                dlg.setMaximum(total)
                dlg.setValue(min(done, total))
                if done >= total:
                    dlg.setLabelText("Installo…")
                    dlg.setMaximum(0)

        def finished(version: str) -> None:
            dlg.close()
            r = QMessageBox.question(self, "Aggiornamento", f"MiB-Pad {version} installato. Riavviare ora?\n"
                                     "I documenti aperti, anche quelli non salvati, vengono riaperti.")
            if r == QMessageBox.StandardButton.Yes:
                self.restart()

        def failed(msg: str) -> None:
            dlg.close()
            QMessageBox.warning(self, "Aggiornamento non riuscito", msg + "\n\nLa versione installata non è stata toccata.")

        w.progress.connect(progress)
        w.installed.connect(finished)
        w.failed.connect(failed)
        w.start()
        dlg.show()

    def restart(self) -> None:
        """Salva la sessione, avvia una nuova istanza e chiude questa."""
        self._backup_session()
        cmd = updates.launcher()
        if not cmd.exists():
            QMessageBox.information(self, APP_NAME, "Riapri MiB-Pad per usare la nuova versione.")
            return
        subprocess.Popen(["sh", "-c", 'sleep 1; exec "$0"', str(cmd)], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.close()

    # ------------------------------------------------------------ sessione

    def _session_data(self) -> dict:
        session.clear_buffers()
        docs = []
        for i in range(self.tabs.count()):
            ed = self.tabs.widget(i)
            d = self.docs.get(ed)
            if d is None:
                continue
            modified = ed.document().isModified()
            entry = {"path": d.path, "untitled": d.untitled, "cursor": ed.textCursor().position(),
                     "scroll": ed.verticalScrollBar().value(), "encoding": d.encoding,
                     "eol": d.eol, "language": ed.language,
                     "style": [ed.style_.use_tabs, ed.style_.width],
                     "folds": sorted(ed._folds), "bookmarks": ed.bookmarks()}
            if modified or not d.path:
                if not modified and not ed.toPlainText():
                    continue
                entry["buffer"] = session.write_buffer(d.path or f"untitled-{i}", ed.toPlainText())
                entry["modified"] = modified
            docs.append(entry)
        return {"folder": self.tree.root, "active": self.tabs.currentIndex(), "docs": docs}

    def _backup_session(self) -> None:
        """Scrive la sessione su disco senza toccare i file veri."""
        if self.hot_exit and not self._closing:
            try:
                session.save(self._session_data())
            except OSError:
                pass

    def _restore_session(self) -> str:
        data = session.load()
        restored = False
        for e in data.get("docs", []):
            path, buf = e.get("path"), e.get("buffer")
            text = session.read_buffer(buf) if buf else None
            if text is None:
                if not path or not os.path.exists(path):
                    continue
                res = self._read_disk(path)
                if res is None:
                    continue
                text = res[0]
            doc = self.new_doc(path, text)
            ed = doc.editor
            doc.encoding = e.get("encoding", "utf-8")
            doc.eol = e.get("eol", "\n")
            if not path:
                taken = {x.untitled for x in self.docs.values() if not x.path and x is not doc}
                want = int(e.get("untitled") or doc.untitled)
                doc.untitled = want if want not in taken else doc.untitled
                self.tabs.setTabText(self.tabs.indexOf(ed), self._name(doc))
            if path and buf:
                disk = self._read_disk(path)
                doc.disk_hash = session.digest(disk[0]) if disk else ""
            if e.get("language") in LANGUAGES:
                ed.set_language(e["language"])
            st = e.get("style")
            if st:
                ed.set_indent_style(ind.IndentStyle(bool(st[0]), int(st[1])))
            c = ed.textCursor()
            c.setPosition(min(int(e.get("cursor", 0)), max(0, ed.document().characterCount() - 1)))
            ed.setTextCursor(c)
            for bm in e.get("bookmarks", []):
                ed.go_to_line(bm + 1)
                ed.toggle_bookmark()
            for fo in e.get("folds", []):
                ed.fold(fo)
            ed.setTextCursor(c)
            # un documento senza nome con testo non va mai perso in silenzio: resta «modificato»
            ed.document().setModified(bool(e.get("modified")) or not path)
            self._refresh_title(ed)
            QTimer.singleShot(0, lambda ed=ed, v=int(e.get("scroll", 0)): ed.verticalScrollBar().setValue(v))
            restored = True
        if restored:
            self.tabs.setCurrentIndex(min(int(data.get("active", 0)), self.tabs.count() - 1))
        return data.get("folder", "")

    def closeEvent(self, event) -> None:
        if self.hot_exit:
            session.save(self._session_data())
        self._closing = True
        if not self.hot_exit:
            for i in reversed(range(self.tabs.count())):
                if not self.close_tab(i, remember=False, keep_one=False):
                    self._closing = False
                    event.ignore()
                    return
            session.save({"folder": self.tree.root, "docs": []})
        self.settings.setValue("theme", self.theme)
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("recent", self.recent)
        self.settings.setValue("hot_exit", self.hot_exit)
        self.settings.setValue("autosave", self.autosave)
        self.settings.setValue("auto_update", self.auto_update)
        for k, v in self.opts.items():
            self.settings.setValue("opt_" + k, v)
        for k, v in self.sql.items():
            self.settings.setValue("sql_" + k, v)
        event.accept()

    # ------------------------------------------------------------ barra stato

    def _refresh_title(self, ed: CodeEditor) -> None:
        i = self.tabs.indexOf(ed)
        if i < 0:
            return
        d = self.docs[ed]
        self.tabs.setTabText(i, self._name(d) + (" ●" if ed.document().isModified() else ""))
        self._update_title()

    def _update_title(self) -> None:
        d = self.doc()
        if d:
            proj = f" — {Path(self.tree.root).name}" if self.tree.root else ""
            self.setWindowTitle(f"{d.path or self._name(d)}{proj} — {APP_NAME}")
        else:
            self.setWindowTitle(APP_NAME)

    def _tab_changed(self, _=None) -> None:
        self._update_status()
        self._update_title()
        if self.findbar.isVisible():
            self.findbar.update_highlights()

    def _update_status(self) -> None:
        ed = self.editor()
        if not ed:
            return
        d = self._doc_for(ed)
        if d is None:
            return
        c = ed.textCursor()
        n = len(ed._all_cursors())
        if n > 1:
            pos = f"{n} cursori"
        else:
            sel = f"  (sel {len(c.selectedText())})" if c.hasSelection() else ""
            pos = f"Ln {c.blockNumber() + 1}, Col {c.positionInBlock() + 1}{sel}"
        self.lbl_pos.setText(pos)
        self.lbl_lang.setText(ed.language)
        s = ed.style_
        self.lbl_indent.setText(f"Tab (largh. {s.width})" if s.use_tabs else f"Spazi: {s.width}")
        enc = {"utf-8": "UTF-8", "utf-8-sig": "UTF-8 BOM"}.get(d.encoding, d.encoding.upper())
        self.lbl_enc.setText(f"{enc}  {'CRLF' if d.eol == chr(13) + chr(10) else 'LF'}")
        self.lbl_warn.setText("⚠ rientro misto" if ed.mixed else "")
        self.lbl_warn.setToolTip("Righe rientrate sia con tab sia con spazi: usa Rientro › Converti")
        self.lbl_scope.setText(ed.scope_text())
        a = self.lang_actions.get(ed.language)
        if a:
            a.setChecked(True)
        ia = self.indent_actions.get((s.use_tabs, s.width))
        if ia:
            ia.setChecked(True)


def run(argv: list[str]) -> int:
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    # pulsanti e finestre standard di Qt in italiano (Salva, Annulla, Apri…)
    tr = QTranslator(app)
    if tr.load("qtbase_it", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(tr)
    app.setDesktopFileName("mib-pad")
    app.setWindowIcon(QIcon(str(Path(__file__).parent / "assets" / "icon.png")))
    files = [a for a in argv[1:] if not a.startswith("-")]
    win = MainWindow(files)
    win.show()
    return app.exec()
