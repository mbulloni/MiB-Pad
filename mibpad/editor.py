"""Widget editor: gutter, multi-cursore, folding, segnalibri, completamento, rientro intelligente."""
from __future__ import annotations

import re
from typing import Callable

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, QStringListModel, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QGuiApplication, QImage, QKeyEvent, QKeySequence,
                           QMouseEvent, QPainter, QPen, QTextBlock, QTextBlockUserData, QTextCursor,
                           QTextDocument, QTextFormat, QTextOption)
from PySide6.QtWidgets import QAbstractItemView, QCompleter, QLabel, QPlainTextEdit, QTextEdit, QWidget

from . import autoindent, findutil, gitutil
from . import indent as ind
from . import snippets, textops
from .highlighter import Highlighter
from .languages import LANGUAGES, detect_language, indent_language
from .themes import THEMES, guide_colors

WORD_RE = re.compile(r"[A-Za-z_À-ÿ][\w]{2,}")
MAX_CURSORS = 2000
FOLD_W = 16
STD_KEYS = (QKeySequence.StandardKey.Copy, QKeySequence.StandardKey.Cut, QKeySequence.StandardKey.Paste,
            QKeySequence.StandardKey.SelectAll, QKeySequence.StandardKey.Undo, QKeySequence.StandardKey.Redo)


class BlockData(QTextBlockUserData):
    def __init__(self):
        super().__init__()
        self.bookmark = False


class _Gutter(QWidget):
    def __init__(self, editor: "CodeEditor"):
        super().__init__(editor)
        self.editor = editor
        self.setMouseTracking(False)

    def sizeHint(self) -> QSize:
        return QSize(self.editor.gutter_width(), 0)

    def paintEvent(self, event) -> None:
        self.editor.paint_gutter(event)

    def mousePressEvent(self, e: QMouseEvent) -> None:
        self.editor.gutter_click(e.position().toPoint())


class _Minimap(QWidget):
    """Anteprima in scala ridotta dell'intero documento, con il riquadro della parte visibile."""

    WIDTH = 100

    def __init__(self, editor: "CodeEditor"):
        super().__init__(editor)
        self.editor = editor
        self._img: QImage | None = None
        self._key: tuple | None = None
        self._scale = 1.0
        self._timer = QTimer(self, singleShot=True, interval=150)
        self._timer.timeout.connect(self.update)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hide()

    def schedule(self) -> None:
        if self.isVisible():
            self._timer.start()
            self.update()

    def _render(self) -> QImage:
        ed = self.editor
        doc = ed.document()
        w, h = self.width(), max(1, self.height())
        key = (doc.revision(), w, h, ed.theme)
        if self._img is not None and (self._key == key or self._timer.isActive()):
            return self._img
        th = THEMES[ed.theme]
        n = doc.blockCount()
        scale = min(2.0, h / max(1, n))
        self._scale = scale
        img = QImage(max(1, w), h, QImage.Format.Format_ARGB32)
        img.fill(QColor(th["gutter"]))
        p = QPainter(img)
        fg = QColor(th["fg"])
        fg.setAlpha(110)
        colored = n <= 15000
        lh = 1 if scale < 2 else 1
        runs = re.compile(r"\S+")

        def draw(block: QTextBlock, y: int) -> None:
            text = block.text()
            if not text.strip():
                return
            fmts = block.layout().formats() if colored else []
            for m in runs.finditer(text[:150]):
                if m.start() > w - 6:
                    break
                col = fg
                for fr in fmts:
                    if fr.start <= m.start() < fr.start + fr.length:
                        b = fr.format.foreground()
                        if b.style() != Qt.BrushStyle.NoBrush:
                            col = QColor(b.color())
                            col.setAlpha(200)
                        break
                p.fillRect(3 + m.start(), y, min(len(m.group()), w - 6 - m.start()), lh, col)

        if scale >= 1:
            block, ln = doc.firstBlock(), 0
            while block.isValid():
                draw(block, int(ln * scale))
                block, ln = block.next(), ln + 1
        else:
            for row in range(min(h, int(n * scale) + 1)):
                b = doc.findBlockByNumber(int(row / scale))
                if b.isValid():
                    draw(b, row)
        p.end()
        self._img, self._key = img, key
        return img

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        p.drawImage(0, 0, self._render())
        ed = self.editor
        th = THEMES[ed.theme]
        first = ed.firstVisibleBlock().blockNumber()
        visible = max(1, ed.viewport().height() // max(1, ed.fontMetrics().lineSpacing()))
        y = first * self._scale
        box = QColor(th["accent"])
        box.setAlpha(55)
        p.fillRect(0, int(y), self.width(), max(8, int(visible * self._scale)), box)
        box.setAlpha(160)
        p.setPen(box)
        p.drawRect(0, int(y), self.width() - 1, max(8, int(visible * self._scale)))

    def _jump(self, y: float) -> None:
        ed = self.editor
        line = int(y / max(0.01, self._scale))
        visible = max(1, ed.viewport().height() // max(1, ed.fontMetrics().lineSpacing()))
        ed.verticalScrollBar().setValue(max(0, line - visible // 2))

    def mousePressEvent(self, e: QMouseEvent) -> None:
        self._jump(e.position().y())

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if e.buttons() & Qt.MouseButton.LeftButton:
            self._jump(e.position().y())


class _Sticky(QLabel):
    """Intestazione dello scope corrente, fissa in alto quando le righe di apertura sono scorse via."""

    def __init__(self, parent: QWidget, editor: "CodeEditor"):
        super().__init__(parent)
        self.editor = editor
        self.target = 0
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hide()

    def mousePressEvent(self, e: QMouseEvent) -> None:
        self.editor.go_to_line(self.target + 1)


class CodeEditor(QPlainTextEdit):
    text_activity = Signal()  # testo o cursore cambiati (per la barra di stato)

    def __init__(self, parent=None, share: "CodeEditor | None" = None):
        super().__init__(parent)
        if share is not None:
            self.setDocument(share.document())
        self.language = "text"
        self.style_ = ind.IndentStyle(False, 4)
        self.theme = "dark"
        self.auto_pairs = True
        self.smart_indent = True
        self.show_guides = True
        self.highlight_occurrences = True
        self.rainbow_guides = True
        self.active_scope = True
        self.sticky_scope = True
        self.align_parens = True
        self.reindent_paste = True
        self.mixed = False
        self.recorder: list | None = None
        self.allow_fold = True
        self.minimap_on = False
        self._mm_w = 0
        self._search = None
        self._diff: dict[int, str] = {}
        self.git_hunks: list[gitutil.Hunk] = []
        self.git_old: list[str] | None = None
        self._snip: list[list[QTextCursor]] = []
        self._snip_span: QTextCursor | None = None
        self._line_copy: str | None = None
        self._scope: tuple[int, int, int] | None = None
        self._scope_key: tuple | None = None
        self.word_provider: Callable[[], set[str]] | None = None

        self._extra: list[QTextCursor] = []
        self._blink_on = True
        self._column_anchor: tuple[int, int] | None = None
        self._folds: dict[int, int] = {}
        self._folding = False
        self._last_blocks = 1

        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setPointSize(11)
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.setFont(font)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setCursorWidth(2)

        self.highlighter = share.highlighter if share is not None else Highlighter(self.document(), "text", self.theme)
        self._gutter = _Gutter(self)
        self._sticky = _Sticky(self.viewport(), self)
        self._minimap = _Minimap(self)
        self.verticalScrollBar().valueChanged.connect(self._update_sticky)

        self.blockCountChanged.connect(self._update_gutter_width)
        self.updateRequest.connect(self._update_gutter)
        self.cursorPositionChanged.connect(self._on_cursor_moved)
        self.document().contentsChange.connect(self._on_contents_change)

        self._blink = QTimer(self, interval=530)
        self._blink.timeout.connect(self._toggle_blink)
        self._blink.start()

        # completamento parole
        self._model = QStringListModel(self)
        self._completer = QCompleter(self._model, self)
        self._completer.setWidget(self)
        self._completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.popup().setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._completer.activated[str].connect(self._insert_completion)
        self._words_timer = QTimer(self, singleShot=True, interval=400)
        self._words_timer.timeout.connect(self._on_idle)
        self.autocomplete = True

        self._update_gutter_width()
        self.apply_theme("dark")
        self._apply_tab_stop()

    # ------------------------------------------------------------ impostazioni

    def set_language(self, name: str) -> None:
        self.language = name if name in LANGUAGES else "text"
        self.highlighter.set_language(self.language)
        self._words_timer.start()

    def set_indent_style(self, style: ind.IndentStyle) -> None:
        self.style_ = style
        self._apply_tab_stop()
        self.viewport().update()

    def _apply_tab_stop(self) -> None:
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * self.style_.width)

    def apply_theme(self, theme: str) -> None:
        self.theme = theme if theme in THEMES else "dark"
        p = THEMES[self.theme]
        self.setStyleSheet(
            f"QPlainTextEdit{{background:{p['bg']};color:{p['fg']};"
            f"selection-background-color:{p['sel']};border:none;}}")
        pop = self._completer.popup()
        pop.setStyleSheet(f"QListView{{background:{p['gutter']};color:{p['fg']};"
                          f"border:1px solid {p['gutter_fg']};selection-background-color:{p['accent']};"
                          f"selection-color:#ffffff;}}")
        self.highlighter.set_theme(self.theme)
        self._style_sticky()
        self._update_extra_selections()
        self._gutter.update()

    def set_show_whitespace(self, on: bool) -> None:
        opt = self.document().defaultTextOption()
        flags = opt.flags()
        flags = flags | QTextOption.Flag.ShowTabsAndSpaces if on else flags & ~QTextOption.Flag.ShowTabsAndSpaces
        opt.setFlags(flags)
        self.document().setDefaultTextOption(opt)

    def set_wrap(self, on: bool) -> None:
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth if on
                             else QPlainTextEdit.LineWrapMode.NoWrap)

    def zoom(self, delta: int) -> None:
        f = self.font()
        f.setPointSize(max(6, min(40, f.pointSize() + delta)))
        self.setFont(f)
        self._apply_tab_stop()
        self._update_gutter_width()

    def wheelEvent(self, e) -> None:
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom(1 if e.angleDelta().y() > 0 else -1)
            e.accept()
            return
        super().wheelEvent(e)

    # ----------------------------------------------------------------- gutter

    def gutter_width(self) -> int:
        digits = max(3, len(str(max(1, self.blockCount()))))
        return 26 + FOLD_W + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_gutter_width(self, *_) -> None:
        self.setViewportMargins(self.gutter_width(), 0, self._mm_w, 0)

    def set_minimap(self, on: bool) -> None:
        self.minimap_on = on
        self._mm_w = _Minimap.WIDTH if on else 0
        self._minimap.setVisible(on)
        self._update_gutter_width()
        self.resizeEvent(None)

    def _place_minimap(self) -> None:
        cr = self.contentsRect()
        sb = self.verticalScrollBar()
        vw = sb.width() if sb.isVisible() else 0
        hb = self.horizontalScrollBar()
        hh = hb.height() if hb.isVisible() else 0
        self._minimap.setGeometry(cr.right() - vw - _Minimap.WIDTH + 1, cr.top(), _Minimap.WIDTH,
                                  cr.height() - hh)

    def _update_gutter(self, rect, dy) -> None:
        if dy:
            self._gutter.scroll(0, dy)
        else:
            self._gutter.update(0, rect.y(), self._gutter.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_gutter_width()

    def resizeEvent(self, e) -> None:
        if e is not None:
            super().resizeEvent(e)
        self._place_minimap()
        cr = self.contentsRect()
        self._gutter.setGeometry(QRect(cr.left(), cr.top(), self.gutter_width(), cr.height()))
        self._update_sticky()

    def paint_gutter(self, event) -> None:
        p = QPainter(self._gutter)
        pal = THEMES[self.theme]
        p.fillRect(event.rect(), QColor(pal["gutter"]))
        block = self.firstVisibleBlock()
        n = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        current = {c.blockNumber() for c in self._all_cursors()}
        w = self._gutter.width()
        fh = self.fontMetrics().height()
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                p.setPen(QColor(pal["fg"] if n in current else pal["gutter_fg"]))
                p.drawText(0, top, w - FOLD_W - 6, fh, Qt.AlignmentFlag.AlignRight, str(n + 1))
                mark = self._diff.get(n)
                if mark:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor({"add": "#4caf50", "mod": "#2d8cf0", "del": "#e5484d"}[mark]))
                    if mark == "del":
                        p.drawPolygon([QPoint(w - 7, top), QPoint(w, top), QPoint(w, top + 7)])
                    else:
                        p.drawRect(w - 3, top, 3, fh)
                data = block.userData()
                if isinstance(data, BlockData) and data.bookmark:
                    p.setBrush(QColor(pal["accent"]))
                    p.setPen(Qt.PenStyle.NoPen)
                    p.drawEllipse(QPoint(10, top + fh // 2), 5, 5)
                if self.allow_fold and (n in self._folds or self._is_foldable(block)):
                    p.setPen(QColor(pal["gutter_fg"]))
                    p.drawText(w - FOLD_W, top, FOLD_W, fh, Qt.AlignmentFlag.AlignCenter,
                               "▸" if n in self._folds else "▾")
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            n += 1

    def gutter_click(self, pos: QPoint) -> None:
        cur = self.cursorForPosition(QPoint(self.viewport().width() // 2, pos.y()))
        if pos.x() >= self._gutter.width() - FOLD_W:
            self.toggle_fold(cur.blockNumber())
        else:
            c = QTextCursor(cur.block())
            self.setTextCursor(c)
            self.toggle_bookmark()

    # ---------------------------------------------------------------- folding

    def _indent_cols(self, text: str) -> int:
        if not text.strip():
            return -1
        cols = 0
        for ch in text:
            if ch == " ":
                cols += 1
            elif ch == "\t":
                cols += self.style_.width - cols % self.style_.width
            else:
                break
        return cols

    def _is_foldable(self, block: QTextBlock) -> bool:
        base = self._indent_cols(block.text())
        if base < 0:
            return False
        nb = block.next()
        for _ in range(30):
            if not nb.isValid():
                return False
            v = self._indent_cols(nb.text())
            if v >= 0:
                return v > base
            nb = nb.next()
        return False

    def fold_region(self, block_num: int) -> tuple[int, int] | None:
        doc = self.document()
        block = doc.findBlockByNumber(block_num)
        if not block.isValid() or not self._is_foldable(block):
            return None
        base = self._indent_cols(block.text())
        last = block_num
        nb = block.next()
        while nb.isValid():
            v = self._indent_cols(nb.text())
            if v >= 0:
                if v <= base:
                    break
                last = nb.blockNumber()
            nb = nb.next()
        if last <= block_num:
            return None
        nb = doc.findBlockByNumber(last + 1)
        while nb.isValid() and self._indent_cols(nb.text()) < 0:
            nb = nb.next()
        if nb.isValid() and self._indent_cols(nb.text()) == base:
            t = nb.text().strip()
            if t[:1] in ("}", ")", "]") and len(t) <= 3:
                last = nb.blockNumber()
        return (block_num + 1, last)

    def _set_visible(self, first: int, last: int, visible: bool) -> None:
        doc = self.document()
        b = doc.findBlockByNumber(first)
        while b.isValid() and b.blockNumber() <= last:
            b.setVisible(visible)
            b = b.next()
        self._relayout(doc.findBlockByNumber(first).position())

    def _relayout(self, from_pos: int = 0) -> None:
        self._folding = True
        doc = self.document()
        doc.markContentsDirty(from_pos, max(1, doc.characterCount() - from_pos))
        self._folding = False
        self.viewport().update()
        self._gutter.update()

    def toggle_fold(self, block_num: int) -> None:
        if block_num in self._folds:
            self.unfold(block_num)
        else:
            self.fold(block_num)

    def fold(self, block_num: int) -> None:
        if not self.allow_fold:
            return
        reg = self.fold_region(block_num)
        if not reg or block_num in self._folds:
            return
        self._folds[block_num] = reg[1]
        self._set_visible(reg[0], reg[1], False)
        # il cursore non deve restare in un blocco nascosto
        if reg[0] <= self.textCursor().blockNumber() <= reg[1]:
            self.setTextCursor(QTextCursor(self.document().findBlockByNumber(block_num)))

    def unfold(self, block_num: int) -> None:
        last = self._folds.pop(block_num, None)
        if last is not None:
            self._set_visible(block_num + 1, last, True)
            # i fold interni restano chiusi
            for s, e in list(self._folds.items()):
                if block_num < s <= last:
                    self._set_visible(s + 1, e, False)

    def fold_all(self) -> None:
        doc = self.document()
        b = doc.firstBlock()
        while b.isValid():
            n = b.blockNumber()
            if n not in self._folds and b.isVisible():
                self.fold(n)
            b = b.next()

    def unfold_all(self) -> None:
        for n in sorted(self._folds):
            last = self._folds[n]
            self._set_visible(n + 1, last, True)
        self._folds.clear()

    def fold_current(self) -> None:
        n = self.textCursor().blockNumber()
        while n >= 0:
            if self.fold_region(n):
                self.fold(n)
                return
            n -= 1

    def unfold_current(self) -> None:
        n = self.textCursor().blockNumber()
        for s, e in list(self._folds.items()):
            if s <= n <= e + 1:
                self.unfold(s)

    def _on_contents_change(self, pos: int, removed: int, added: int) -> None:
        if self._folding:
            return
        if self._folds:
            bc = self.document().blockCount()
            if bc != self._last_blocks:
                self.unfold_all()
            else:
                bn = self.document().findBlock(pos).blockNumber()
                for s, e in list(self._folds.items()):
                    if s - 1 <= bn <= e:
                        self.unfold(s)
        self._last_blocks = self.document().blockCount()
        self._scope_key = None
        self._words_timer.start()
        self._update_sticky()
        self._minimap.schedule()
        self.text_activity.emit()

    # -------------------------------------------------------------- segnalibri

    def toggle_bookmark(self) -> None:
        block = self.textCursor().block()
        data = block.userData()
        if not isinstance(data, BlockData):
            data = BlockData()
            block.setUserData(data)
        data.bookmark = not data.bookmark
        self._gutter.update()

    def bookmarks(self) -> list[int]:
        out, b = [], self.document().firstBlock()
        while b.isValid():
            d = b.userData()
            if isinstance(d, BlockData) and d.bookmark:
                out.append(b.blockNumber())
            b = b.next()
        return out

    def goto_bookmark(self, forward: bool) -> None:
        marks = self.bookmarks()
        if not marks:
            return
        cur = self.textCursor().blockNumber()
        if forward:
            target = next((m for m in marks if m > cur), marks[0])
        else:
            target = next((m for m in reversed(marks) if m < cur), marks[-1])
        self.go_to_line(target + 1)

    def clear_bookmarks(self) -> None:
        b = self.document().firstBlock()
        while b.isValid():
            d = b.userData()
            if isinstance(d, BlockData):
                d.bookmark = False
            b = b.next()
        self._gutter.update()

    # ------------------------------------------------------ cursori multipli

    def _all_cursors(self) -> list[QTextCursor]:
        return [self.textCursor()] + self._extra

    def has_multi(self) -> bool:
        return bool(self._extra)

    def _set_all(self, cursors: list[QTextCursor]) -> None:
        """Imposta i cursori (il primo è il principale), unendo quelli sovrapposti."""
        kept: list[QTextCursor] = []
        spans: list[tuple[int, int]] = []
        for c in cursors[:MAX_CURSORS]:
            a, b = sorted((c.anchor(), c.position()))
            if any((a < e and b > s) or (a == b == s) or (a == s and b == e) for s, e in spans):
                continue
            kept.append(c)
            spans.append((a, b))
        self._extra = kept[1:]
        self.setTextCursor(kept[0])
        self._blink_on = True
        self._update_extra_selections()
        self.viewport().update()

    def clear_extra_cursors(self) -> None:
        if self._extra:
            self._extra = []
            self._update_extra_selections()
            self.viewport().update()

    def _multi(self, op: Callable[[QTextCursor], None]) -> None:
        cs = self._all_cursors()
        cs[0].beginEditBlock()
        for c in cs:
            op(c)
        cs[0].endEditBlock()
        self._set_all(cs)
        self.ensureCursorVisible()

    def _word_at(self, cur: QTextCursor) -> QTextCursor:
        c = QTextCursor(cur)
        c.select(QTextCursor.SelectionType.WordUnderCursor)
        return c

    def add_next_occurrence(self) -> None:
        cur = self.textCursor()
        if not cur.hasSelection():
            w = self._word_at(cur)
            if w.hasSelection():
                self.setTextCursor(w)
            return
        text = cur.selectedText()
        cs = self._all_cursors()
        start = max(max(c.anchor(), c.position()) for c in cs)
        flags = QTextDocument.FindFlag.FindCaseSensitively
        doc = self.document()
        found = doc.find(text, start, flags)
        if found.isNull():
            found = doc.find(text, 0, flags)
        if found.isNull() or any(sorted((c.anchor(), c.position())) == sorted((found.anchor(), found.position()))
                                 for c in cs):
            return
        self._set_all([found] + cs)
        self.ensureCursorVisible()

    def select_all_occurrences(self) -> None:
        cur = self.textCursor()
        if not cur.hasSelection():
            cur = self._word_at(cur)
        if not cur.hasSelection():
            return
        text = cur.selectedText()
        doc = self.document()
        found, pos = [], 0
        while len(found) < MAX_CURSORS:
            f = doc.find(text, pos, QTextDocument.FindFlag.FindCaseSensitively)
            if f.isNull():
                break
            found.append(f)
            pos = f.position()
        if found:
            self._set_all(found)

    def add_cursor_vertical(self, direction: int) -> None:
        doc = self.document()
        new = []
        for c in self._all_cursors():
            col = c.positionInBlock()
            b = c.block()
            b = b.next() if direction > 0 else b.previous()
            while b.isValid() and not b.isVisible():
                b = b.next() if direction > 0 else b.previous()
            if b.isValid():
                n = QTextCursor(doc)
                n.setPosition(b.position() + min(col, len(b.text())))
                new.append(n)
        if new:
            self._set_all(new + self._all_cursors())

    def split_selection_into_lines(self) -> None:
        cur = self.textCursor()
        if not cur.hasSelection():
            return
        doc = self.document()
        a, b = sorted((cur.anchor(), cur.position()))
        out = []
        blk = doc.findBlock(a)
        while blk.isValid() and blk.position() <= b:
            s = max(a, blk.position())
            e = min(b, blk.position() + len(blk.text()))
            c = QTextCursor(doc)
            c.setPosition(e)
            out.append(c)
            blk = blk.next()
        self._set_all(out)

    def _column_select(self, to_block: int, to_col: int) -> None:
        if not self._column_anchor:
            return
        ab, ac = self._column_anchor
        doc = self.document()
        cs = []
        step = 1 if to_block >= ab else -1
        for n in range(ab, to_block + step, step):
            b = doc.findBlockByNumber(n)
            if not b.isValid() or not b.isVisible():
                continue
            ln = len(b.text())
            c = QTextCursor(doc)
            c.setPosition(b.position() + min(ac, ln))
            c.setPosition(b.position() + min(to_col, ln), QTextCursor.MoveMode.KeepAnchor)
            cs.append(c)
        if cs:
            self._set_all(cs[::-1] if step > 0 else cs)

    # mouse --------------------------------------------------------------

    def mousePressEvent(self, e: QMouseEvent) -> None:
        mods = e.modifiers()
        btn = e.button()
        cur = self.cursorForPosition(e.position().toPoint())
        col_drag = btn == Qt.MouseButton.MiddleButton or (
            btn == Qt.MouseButton.LeftButton and mods & Qt.KeyboardModifier.AltModifier
            and mods & Qt.KeyboardModifier.ShiftModifier)
        if col_drag:
            self._column_anchor = (cur.blockNumber(), cur.positionInBlock())
            self._column_select(*self._column_anchor)
            e.accept()
            return
        if btn == Qt.MouseButton.LeftButton and mods & (Qt.KeyboardModifier.ControlModifier
                                                         | Qt.KeyboardModifier.AltModifier):
            cs = self._all_cursors()
            same = [c for c in cs if c.position() == cur.position() and not c.hasSelection()]
            if same and len(cs) > 1:
                cs.remove(same[0])
                self._set_all(cs)
            else:
                self._set_all([cur] + cs)
            e.accept()
            return
        if btn == Qt.MouseButton.LeftButton:
            self.clear_extra_cursors()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self._column_anchor is not None:
            cur = self.cursorForPosition(e.position().toPoint())
            # oltre la fine riga: colonna virtuale in base alla x
            fm = self.fontMetrics()
            x = e.position().x() - self.contentOffset().x() - self.document().documentMargin()
            col = max(0, round(x / max(1, fm.horizontalAdvance(" "))))
            self._column_select(cur.blockNumber(), col)
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:
        self._column_anchor = None
        super().mouseReleaseEvent(e)

    # appunti ------------------------------------------------------------

    def _sorted_cursors(self) -> list[QTextCursor]:
        return sorted(self._all_cursors(), key=lambda c: min(c.anchor(), c.position()))

    def copy_text(self) -> None:
        if self._extra:
            parts = [c.selectedText().replace(" ", "\n") for c in self._sorted_cursors()]
            QGuiApplication.clipboard().setText("\n".join(parts))
        elif not self.textCursor().hasSelection():
            self._line_copy = self.textCursor().block().text() + "\n"
            QGuiApplication.clipboard().setText(self._line_copy)
        else:
            self.copy()

    def cut_text(self) -> None:
        if self._extra:
            self.copy_text()
            self._multi(lambda c: c.removeSelectedText())
        elif not self.textCursor().hasSelection():
            self.copy_text()
            self.delete_line()
        else:
            self.cut()

    def paste_text(self) -> None:
        text = QGuiApplication.clipboard().text()
        if not text:
            return
        if self._extra:
            lines = text.replace("\r\n", "\n").split("\n")
            order = {id(c): i for i, c in enumerate(self._sorted_cursors())}
            if len(lines) == len(order) and len(lines) > 1:
                self._multi(lambda c: c.insertText(lines[order[id(c)]]))
            else:
                self._multi(lambda c: c.insertText(text))
        else:
            self._paste_single(text)

    def _paste_single(self, text: str) -> None:
        cur = self.textCursor()
        if text == self._line_copy and not cur.hasSelection():
            head = QTextCursor(cur.block())  # riga copiata senza selezione: incolla sopra
            head.insertText(text)
            return
        body = text.replace("\r\n", "\n")
        if (self.smart_indent and self.reindent_paste and not cur.hasSelection()
                and "\n" in body.strip("\n") and self._line_parts(cur)[0].strip() == ""):
            if self._paste_reindented(cur, body):
                return
        self.paste()

    def _paste_reindented(self, cur: QTextCursor, body: str) -> bool:
        lines = body.split("\n")
        trailing = lines[-1] == ""
        if trailing:
            lines = lines[:-1]
        nonblank = [ln for ln in lines if ln.strip()]
        if not nonblank:
            return False
        w = self.style_.width

        def cols(t: str) -> int:
            return len(ind.leading_whitespace(t).expandtabs(w))

        low = min(cols(ln) for ln in nonblank)
        prev = self._prev_lines(cur.block())
        probe = nonblank[0].strip()
        target = autoindent.compute_indents(prev + [probe], len(prev), len(prev), self.language,
                                            self.style_, False, self.align_parens)[0]
        out = []
        for ln in lines:
            if not ln.strip():
                out.append("")
                continue
            rel = cols(ln) - low
            extra = ("\t" * (rel // w) if self.style_.use_tabs else " " * (rel // w * w)) + " " * (rel % w)
            out.append(target + extra + ln.lstrip(" \t"))
        keep = self._line_parts(cur)[0]
        cur.beginEditBlock()
        cur.movePosition(QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor)
        cur.insertText("\n".join(out) + (("\n" + keep) if trailing else ""))
        cur.endEditBlock()
        self.setTextCursor(cur)
        self.ensureCursorVisible()
        return True

    def paste_plain(self) -> None:
        self.paste()

    def select_all_text(self) -> None:
        self.clear_extra_cursors()
        self.selectAll()

    def event(self, e: QEvent) -> bool:
        # le scorciatoie standard passano alle azioni del menu (cosi' valgono con più cursori)
        if e.type() == QEvent.Type.ShortcutOverride and isinstance(e, QKeyEvent):
            if any(e.matches(k) for k in STD_KEYS) and self.property("route_std_shortcuts"):
                e.ignore()
                return True
        return super().event(e)

    # ------------------------------------------------- selezioni / disegno

    def set_search(self, pattern, flags=QTextDocument.FindFlag(0)) -> int:
        """Evidenzia tutte le corrispondenze (None per spegnere). Ritorna quante sono."""
        self._search = (pattern if isinstance(pattern, re.Pattern) else (pattern, flags)) if pattern else None
        self._update_extra_selections()
        if not pattern or self.document().characterCount() >= 600_000:
            return 0
        if isinstance(pattern, re.Pattern):
            return findutil.count(pattern, self.toPlainText())
        n, pos = 0, 0
        while n < 5000:
            f = self.document().find(pattern, pos, flags)
            if f.isNull():
                break
            pos = max(f.position(), f.anchor() + 1)
            n += 1
        return n

    def _toggle_blink(self) -> None:
        if self._extra:
            self._blink_on = not self._blink_on
            self.viewport().update()

    def _on_cursor_moved(self) -> None:
        cur = self.textCursor()
        if self._folds and not cur.block().isVisible():
            for s, e in list(self._folds.items()):
                if s <= cur.blockNumber() <= e:
                    self.unfold(s)
        sp = self._snip_span
        if sp is not None and not (sp.selectionStart() <= cur.position() <= sp.selectionEnd()):
            self.end_snippet()
        self._update_extra_selections()
        self.text_activity.emit()

    def _update_extra_selections(self) -> None:
        pal = THEMES[self.theme]
        sels: list[QTextEdit.ExtraSelection] = []

        cur = QTextEdit.ExtraSelection()
        cur.format.setBackground(QColor(pal["line"]))
        cur.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        cur.cursor = self.textCursor()
        cur.cursor.clearSelection()
        sels.append(cur)

        # altre occorrenze della selezione
        c = self.textCursor()
        if (self.highlight_occurrences and c.hasSelection() and not self._extra
                and 2 <= len(c.selectedText()) <= 80 and " " not in c.selectedText()
                and self.document().characterCount() < 600_000):
            text = c.selectedText()
            doc = self.document()
            f, pos, n = None, 0, 0
            while n < 500:
                f = doc.find(text, pos, QTextDocument.FindFlag.FindCaseSensitively)
                if f.isNull():
                    break
                pos = f.position()
                n += 1
                if f.anchor() == c.selectionStart():
                    continue
                s = QTextEdit.ExtraSelection()
                s.format.setBackground(QColor(pal["match"]))
                s.cursor = f
                sels.append(s)

        if isinstance(self._search, re.Pattern) and self.document().characterCount() < 600_000:
            hl = QColor(pal["accent"])
            hl.setAlpha(95)
            doc, k = self.document(), 0
            for m in self._search.finditer(self.toPlainText()):
                if m.end() == m.start():
                    continue
                c = QTextCursor(doc)
                c.setPosition(m.start())
                c.setPosition(m.end(), QTextCursor.MoveMode.KeepAnchor)
                s = QTextEdit.ExtraSelection()
                s.format.setBackground(hl)
                s.cursor = c
                sels.append(s)
                k += 1
                if k >= 2000:
                    break
        elif self._search is not None and self.document().characterCount() < 600_000:
            pat, flags = self._search
            hl = QColor(pal["accent"])
            hl.setAlpha(95)
            f, pos, k = None, 0, 0
            while k < 2000:
                f = self.document().find(pat, pos, flags)
                if f.isNull():
                    break
                pos = max(f.position(), f.anchor() + 1)
                k += 1
                s = QTextEdit.ExtraSelection()
                s.format.setBackground(hl)
                s.cursor = f
                sels.append(s)

        for ec in self._extra:
            if ec.hasSelection():
                s = QTextEdit.ExtraSelection()
                s.format.setBackground(QColor(pal["sel"]))
                s.cursor = ec
                sels.append(s)

        pair = self._find_matching_bracket()
        if pair:
            a, b, ok = pair
            for pos in (a, b):
                s = QTextEdit.ExtraSelection()
                s.format.setBackground(QColor(pal["match"] if ok else pal["bad"]))
                cc = self.textCursor()
                cc.setPosition(pos)
                cc.setPosition(pos + 1, QTextCursor.MoveMode.KeepAnchor)
                s.cursor = cc
                sels.append(s)
        self.setExtraSelections(sels)
        self._gutter.update()

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        pal = THEMES[self.theme]
        painter = QPainter(self.viewport())
        if self.show_guides and self.style_.width > 0:
            self._paint_guides(painter, pal)
        if self._folds:
            self._paint_fold_marks(painter, pal)
        if self._extra and self._blink_on:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(pal["fg"]))
            for c in self._extra:
                r = self.cursorRect(c)
                painter.drawRect(r.x(), r.y(), 2, r.height())

    def _paint_fold_marks(self, p: QPainter, pal: dict) -> None:
        """Dopo una riga piegata disegna «⋯ }» così si vede cosa è nascosto."""
        doc = self.document()
        fm = self.fontMetrics()
        x0 = self.contentOffset().x() + doc.documentMargin()
        c = QColor(pal["gutter_fg"])
        for n, last in self._folds.items():
            b = doc.findBlockByNumber(n)
            if not b.isValid() or not b.isVisible():
                continue
            geo = self.blockBoundingGeometry(b).translated(self.contentOffset())
            if geo.bottom() < 0 or geo.top() > self.viewport().height():
                continue
            lay = b.layout()
            width = lay.lineAt(max(0, lay.lineCount() - 1)).naturalTextWidth() if lay else fm.horizontalAdvance(b.text())
            tail = doc.findBlockByNumber(last).text().strip()
            label = " ⋯ " + (tail if tail[:1] in ("}", ")", "]") and len(tail) <= 3 else "") + " "
            rect = QRect(round(x0 + width + 8), round(geo.top()) + 2, fm.horizontalAdvance(label.strip()) + 16,
                         round(geo.height()) - 4)
            p.setPen(QPen(c, 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect, 4, 4)
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, label.strip())

    def _paint_guides(self, p: QPainter, pal: dict) -> None:
        """Guide di rientro: un colore per livello, quella dello scope attivo in evidenza."""
        w = self.style_.width
        if self.rainbow_guides:
            palette = [QColor(c) for c in guide_colors(pal)]
            for c in palette:
                c.setAlpha(75)
        else:
            c = QColor(pal["gutter_fg"])
            c.setAlpha(60)
            palette = [c]
        accent = QColor(pal["accent"])
        accent.setAlpha(235)
        active = self._compute_scope() if self.active_scope else None
        cw = self.fontMetrics().horizontalAdvance(" ")
        x0 = self.contentOffset().x() + self.document().documentMargin()
        block = self.firstVisibleBlock()
        carry = 0
        limit = self.viewport().rect().bottom()
        while block.isValid():
            geo = self.blockBoundingGeometry(block).translated(self.contentOffset())
            if geo.top() > limit:
                break
            if block.isVisible():
                cols = self._indent_cols(block.text())
                if cols < 0:
                    cols = carry
                else:
                    carry = cols
                n = block.blockNumber()
                top, bottom = round(geo.top()), round(geo.bottom())
                for g in range(0, cols, w):
                    x = round(x0 + cw * g + 1)
                    if active and g == active[0] and active[1] <= n <= active[2]:
                        p.setPen(QPen(accent, 2))
                    else:
                        p.setPen(QPen(palette[(g // w) % len(palette)], 1))
                    p.drawLine(x, top, x, bottom)
            block = block.next()

    def _compute_scope(self) -> tuple[int, int, int] | None:
        """(colonna della guida, prima riga, ultima riga) dello scope attorno al cursore."""
        key = (self.textCursor().blockNumber(), self.document().revision(), self.style_.width)
        if key == self._scope_key:
            return self._scope
        self._scope_key, self._scope = key, None
        b = self.textCursor().block()
        c = self._indent_cols(b.text())
        steps = 0
        if c < 0:
            b = b.previous()
            while b.isValid() and steps < 300:
                c = self._indent_cols(b.text())
                if c >= 0:
                    break
                b = b.previous()
                steps += 1
            if not b.isValid() or c < 0:
                return None
        w = self.style_.width
        n = b.blockNumber()
        s = b.text().strip()
        level = 0

        def extent(start: QTextBlock, step: int) -> int | None:
            found, x, k = None, start, 0
            while x.isValid() and k < 4000:
                v = self._indent_cols(x.text())
                if 0 <= v <= level:
                    break
                if v >= 0:
                    found = x.blockNumber()
                x = x.next() if step > 0 else x.previous()
                k += 1
            return found

        if s and s[0] in ")]}":
            level = c
            first, last = extent(b.previous(), -1), n - 1
        elif self._is_foldable(b):
            level = c
            first, last = n + 1, extent(b.next(), 1)
        else:
            if c <= 0:
                return None
            level = ((c - 1) // w) * w
            first, last = extent(b, -1), extent(b, 1)
        if first is None or last is None or last < first:
            return None
        self._scope = (level, first, last)
        return self._scope

    # ------------------------------------------- catena degli scope / sticky

    def _scope_chain(self, block: QTextBlock, limit: int = 3000) -> list[tuple[int, str]]:
        """Le righe-intestazione che racchiudono `block`, dalla più esterna alla più interna."""
        m = self._indent_cols(block.text())
        b = block.previous()
        steps = 0
        if m < 0:
            while b.isValid() and steps < limit:
                m = self._indent_cols(b.text())
                b = b.previous()
                steps += 1
                if m >= 0:
                    break
            if m < 0:
                return []
        chain: list[tuple[int, str]] = []
        while b.isValid() and m > 0 and steps < limit:
            c = self._indent_cols(b.text())
            if 0 <= c < m:
                chain.append((b.blockNumber(), b.text().rstrip()))
                m = c
            b = b.previous()
            steps += 1
        chain.reverse()
        return chain

    def scope_text(self) -> str:
        """Percorso testuale dello scope del cursore, es. `class A › def f(x)`."""
        chain = self._scope_chain(self.textCursor().block())[-4:]
        return "  ›  ".join(t.strip()[:48] for _, t in chain)

    def _style_sticky(self) -> None:
        p = THEMES[self.theme]
        self._sticky.setStyleSheet(
            f"QLabel{{background:{p['gutter']};color:{p['fg']};border-bottom:2px solid {p['accent']};"
            f"padding:2px 6px;}}")

    def _update_sticky(self, *_) -> None:
        st = self._sticky
        if not self.sticky_scope or self.verticalScrollBar().value() == 0:
            st.hide()
            return
        chain = self._scope_chain(self.firstVisibleBlock())[-3:]
        if not chain:
            st.hide()
            return
        st.setText("\n".join(t.expandtabs(self.style_.width)[:200] for _, t in chain))
        st.target = chain[-1][0]
        st.setFont(self.font())
        st.setGeometry(0, 0, self.viewport().width(), st.sizeHint().height())
        st.show()
        st.raise_()

    def _find_matching_bracket(self):
        if self.document().characterCount() > 400_000:
            return None
        text = self.toPlainText()
        pos = self.textCursor().position()
        opens, closes = "([{", ")]}"
        for p in (pos - 1, pos):
            if 0 <= p < len(text):
                ch = text[p]
                if ch in opens:
                    return self._scan(text, p, ch, closes[opens.index(ch)], 1)
                if ch in closes:
                    return self._scan(text, p, ch, opens[closes.index(ch)], -1)
        return None

    @staticmethod
    def _scan(text: str, start: int, ch: str, target: str, step: int):
        depth, i = 0, start
        while 0 <= i < len(text):
            c = text[i]
            if c == ch:
                depth += 1
            elif c == target:
                depth -= 1
                if depth == 0:
                    return start, i, True
            i += step
        return start, start, False

    # ------------------------------------------------------- completamento

    def _on_idle(self) -> None:
        """Lavoro rimandato dopo una pausa di digitazione."""
        if self.document().characterCount() <= 2_000_000:
            self.mixed = textops.mixed_indent(self.toPlainText()[:600_000].split("\n"))
        self._rebuild_words()
        self._update_sticky()
        self.text_activity.emit()

    def _rebuild_words(self) -> None:
        if not self.autocomplete or self.document().characterCount() > 2_000_000:
            return
        words = set(WORD_RE.findall(self.toPlainText()))
        lang = LANGUAGES.get(self.language)
        if lang:
            words.update(lang.keywords)
            words.update(lang.types)
        if self.word_provider:
            words |= self.word_provider()
        self._model.setStringList(sorted(words, key=str.lower))

    def _prefix(self) -> str:
        before = self.textCursor().block().text()[: self.textCursor().positionInBlock()]
        m = re.search(r"[\wÀ-ÿ]+$", before)
        return m.group() if m else ""

    def _insert_completion(self, completion: str) -> None:
        cur = self.textCursor()
        n = len(self._completer.completionPrefix())
        cur.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, n)
        cur.insertText(completion)
        self.setTextCursor(cur)

    def _show_completion(self) -> None:
        prefix = self._prefix()
        if len(prefix) < 2 or not self.autocomplete:
            self._completer.popup().hide()
            return
        if prefix != self._completer.completionPrefix():
            self._completer.setCompletionPrefix(prefix)
            self._completer.popup().setCurrentIndex(self._completer.completionModel().index(0, 0))
        # solo la parola stessa: niente popup
        if self._completer.completionCount() == 0 or (
                self._completer.completionCount() == 1 and
                self._completer.currentCompletion().lower() == prefix.lower()):
            self._completer.popup().hide()
            return
        r = self.cursorRect()
        r.setWidth(self._completer.popup().sizeHintForColumn(0)
                   + self._completer.popup().verticalScrollBar().sizeHint().width() + 20)
        self._completer.complete(r)

    # ------------------------------------------------------------------ tasti

    def _line_parts(self, cursor: QTextCursor) -> tuple[str, str]:
        text = cursor.block().text()
        col = cursor.positionInBlock()
        return text[:col], text[col:]

    def _ind_lang(self) -> str:
        return indent_language(self.language)

    def keyPressEvent(self, e: QKeyEvent) -> None:
        key = e.key()
        mods = e.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        pop = self._completer.popup()

        if pop.isVisible():
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
                idx = pop.currentIndex()
                if not idx.isValid():
                    idx = self._completer.completionModel().index(0, 0)
                self._insert_completion(idx.data())
                pop.hide()
                return
            if key == Qt.Key.Key_Escape:
                pop.hide()
                return
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
                e.ignore()  # lo gestisce il popup
                return

        if self.recorder is not None:
            self.recorder.append(("key", int(key), int(getattr(mods, "value", mods)), e.text()))
        if self._snip and key == Qt.Key.Key_Tab and not ctrl:
            if self._snip_jump():
                return
        if key == Qt.Key.Key_Escape:
            self.end_snippet()

        if self._extra:
            if self._multi_key(e, key, mods, ctrl, alt, shift):
                return

        cur = self.textCursor()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not ctrl:
            return self._on_enter(cur)
        if key == Qt.Key.Key_Tab and not ctrl:
            return self._on_tab(cur)
        if key == Qt.Key.Key_Backtab:
            return self._on_backtab(cur)
        if key == Qt.Key.Key_Backspace and not mods & ~Qt.KeyboardModifier.ShiftModifier:
            if self._on_backspace(cur):
                return
        if key == Qt.Key.Key_Escape:
            pop.hide()

        text = e.text()
        if len(text) == 1 and text.isprintable() and not ctrl and not alt:
            if self._on_char(cur, text):
                self._show_completion()
                return
        super().keyPressEvent(e)
        if text and not ctrl and not alt:
            self._electric()
        if text and (text.isalnum() or text == "_") and not ctrl:
            self._show_completion()
        elif pop.isVisible() and not (text.isalnum() or text == "_"):
            pop.hide()

    def _set_leading_ws(self, changes: list[tuple[int, str]]) -> None:
        """Sostituisce il rientro iniziale delle righe indicate (numero riga, nuovo rientro)."""
        doc = self.document()
        c = QTextCursor(doc)
        c.beginEditBlock()
        for n, new in changes:
            b = doc.findBlockByNumber(n)
            old = ind.leading_whitespace(b.text())
            if old == new:
                continue
            c.setPosition(b.position())
            c.setPosition(b.position() + len(old), QTextCursor.MoveMode.KeepAnchor)
            c.insertText(new)
        c.endEditBlock()

    def _electric(self) -> None:
        """Dopo aver digitato `}` `)` `case:` `</div>` `fi` `else:` riallinea la riga."""
        if not self.smart_indent or self._extra:
            return
        cur = self.textCursor()
        block = cur.block()
        line = block.text()
        if not autoindent.electric_candidate(line, self.language):
            return
        new = autoindent.electric_indent(self._prev_lines(block), line, self.language, self.style_,
                                         self.align_parens)
        if new is not None:
            self._set_leading_ws([(block.blockNumber(), new)])

    # ------------------------------------------------------------------ git

    def set_git_base(self, old: list[str] | None) -> None:
        self.git_old = old
        self.refresh_git()

    def refresh_git(self) -> None:
        if self.git_old is None:
            self.git_hunks, self._diff = [], {}
        else:
            doc = self.document()
            new = [doc.findBlockByNumber(i).text() for i in range(doc.blockCount())]
            self.git_hunks = gitutil.diff_hunks(self.git_old, new)
            self._diff = gitutil.markers(self.git_hunks, len(new))
        self._gutter.update()

    def goto_change(self, forward: bool) -> None:
        lines = sorted({h.j1 for h in self.git_hunks})
        if not lines:
            return
        cur = self.textCursor().blockNumber()
        target = next((j for j in lines if j > cur), lines[0]) if forward else \
            next((j for j in reversed(lines) if j < cur), lines[-1])
        self.go_to_line(target + 1)

    def revert_hunk(self) -> bool:
        """Riporta il blocco modificato attorno al cursore com'è in HEAD."""
        if self.git_old is None:
            return False
        h = gitutil.hunk_at(self.git_hunks, self.textCursor().blockNumber(), self.document().blockCount())
        if h is None:
            return False
        old = self.git_old[h.i1:h.i2]
        doc = self.document()
        c = QTextCursor(doc)
        c.beginEditBlock()
        if h.tag == "delete":
            blk = doc.findBlockByNumber(min(h.j1, doc.blockCount() - 1))
            if h.j1 >= doc.blockCount():
                c.setPosition(blk.position() + len(blk.text()))
                c.insertText("\n" + "\n".join(old))
            else:
                c.setPosition(blk.position())
                c.insertText("\n".join(old) + "\n")
        elif h.tag == "insert":
            first = doc.findBlockByNumber(h.j1)
            last = doc.findBlockByNumber(h.j2 - 1)
            a = first.position()
            b = last.position() + last.length()
            if b > doc.characterCount() - 1:
                a, b = max(0, a - 1), doc.characterCount() - 1
            c.setPosition(a)
            c.setPosition(b, QTextCursor.MoveMode.KeepAnchor)
            c.removeSelectedText()
        else:
            self._replace_lines(h.j1, h.j2 - 1, old)
        c.endEditBlock()
        self.refresh_git()
        return True

    def reindent(self) -> int:
        """Riformatta i rientri della selezione (o di tutto il documento). Ritorna le righe cambiate."""
        doc = self.document()
        cur = self.textCursor()
        if cur.hasSelection():
            first, last = self._selected_block_range(cur)
        else:
            first, last = 0, doc.blockCount() - 1
        start = max(0, first - 400)
        window = [doc.findBlockByNumber(i).text() for i in range(start, last + 1)]
        new = autoindent.reindent_range(window, first - start, last - start, self.language, self.style_,
                                        self.align_parens)
        changes = [(first + k, ind.leading_whitespace(t)) for k, t in enumerate(new)
                   if t != window[first - start + k]]
        self._set_leading_ws(changes)
        return len(changes)

    def convert_indentation(self, to_tabs: bool) -> int:
        doc = self.document()
        w = self.style_.width
        changes = []
        for i in range(doc.blockCount()):
            t = doc.findBlockByNumber(i).text()
            new = textops.convert_indent(t, to_tabs, w)
            if new != t:
                changes.append((i, ind.leading_whitespace(new)))
        self._set_leading_ws(changes)
        self.set_indent_style(ind.IndentStyle(to_tabs, w))
        self._on_idle()
        return len(changes)

    # tasti con più cursori -------------------------------------------------

    def _multi_key(self, e: QKeyEvent, key, mods, ctrl, alt, shift) -> bool:
        keep = QTextCursor.MoveMode.KeepAnchor if shift else QTextCursor.MoveMode.MoveAnchor
        Op = QTextCursor.MoveOperation
        moves = {Qt.Key.Key_Left: Op.WordLeft if ctrl else Op.Left,
                 Qt.Key.Key_Right: Op.WordRight if ctrl else Op.Right,
                 Qt.Key.Key_Up: Op.Up, Qt.Key.Key_Down: Op.Down,
                 Qt.Key.Key_Home: Op.StartOfBlock, Qt.Key.Key_End: Op.EndOfBlock}
        if key == Qt.Key.Key_Escape:
            self.clear_extra_cursors()
            return True
        if key in moves and not alt:
            self._multi(lambda c: c.movePosition(moves[key], keep))
            return True
        if ctrl or alt:
            return False
        if key == Qt.Key.Key_Backspace:
            def bs(c: QTextCursor) -> None:
                if c.hasSelection():
                    c.removeSelectedText()
                else:
                    before, _ = self._line_parts(c)
                    n = ind.backspace_amount(before, self.style_) if self.smart_indent else 1
                    for _ in range(n if c.positionInBlock() else 1):
                        c.deletePreviousChar()
            self._multi(bs)
            return True
        if key == Qt.Key.Key_Delete:
            self._multi(lambda c: c.removeSelectedText() if c.hasSelection() else c.deleteChar())
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            def nl(c: QTextCursor) -> None:
                if self.smart_indent:
                    self._enter_at(c)
                else:
                    c.removeSelectedText()
                    c.insertText("\n" + ind.leading_whitespace(self._line_parts(c)[0]))
            self._multi(nl)
            return True
        if key == Qt.Key.Key_Tab:
            def tab(c: QTextCursor) -> None:
                if self.style_.use_tabs:
                    c.insertText("\t")
                else:
                    c.insertText(" " * (self.style_.width - c.positionInBlock() % self.style_.width))
            self._multi(tab)
            return True
        text = e.text()
        if len(text) == 1 and text.isprintable():
            self._multi(lambda c: c.insertText(text))
            return True
        return False

    # Invio ------------------------------------------------------------------

    def _prev_lines(self, block: QTextBlock, limit: int = 400) -> list[str]:
        """Le righe che precedono `block` (al massimo `limit`), per il motore di rientro."""
        out: list[str] = []
        b = block.previous()
        while b.isValid() and len(out) < limit:
            out.append(b.text())
            b = b.previous()
        out.reverse()
        return out

    def _enter_at(self, cur: QTextCursor) -> None:
        """Inserisce un ritorno a capo con il rientro giusto (senza gestire l'undo)."""
        cur.removeSelectedText()
        before, after = self._line_parts(cur)
        nl = autoindent.new_line(self._prev_lines(cur.block()), before, after, self.language,
                                 self.style_, self.align_parens)
        if nl.strip_before:
            cur.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, nl.strip_before)
            cur.removeSelectedText()
        elif before and before.strip() == "":
            cur.movePosition(QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor)
            cur.removeSelectedText()
        self._delete_after(cur, len(after) - len(after.lstrip()))
        cur.insertText(nl.text)
        if nl.back:
            cur.setPosition(cur.position() - nl.back)

    def _on_enter(self, cur: QTextCursor) -> None:
        if not self.smart_indent:
            return super().keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Return,
                                                    Qt.KeyboardModifier.NoModifier, "\n"))
        cur.beginEditBlock()
        self._enter_at(cur)
        cur.endEditBlock()
        self.setTextCursor(cur)
        self.ensureCursorVisible()

    @staticmethod
    def _delete_after(cur: QTextCursor, n: int) -> None:
        if n:
            cur.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, n)
            cur.removeSelectedText()

    # Tab / Shift+Tab ----------------------------------------------------------

    def _selected_block_range(self, cur: QTextCursor) -> tuple[int, int]:
        doc = self.document()
        a, b = sorted((cur.anchor(), cur.position()))
        first = doc.findBlock(a).blockNumber()
        last_block = doc.findBlock(b)
        last = last_block.blockNumber()
        if b > a and b == last_block.position():
            last -= 1
        return first, max(first, last)

    def _replace_lines(self, first: int, last: int, new_lines: list[str]) -> None:
        doc = self.document()
        cur = QTextCursor(doc.findBlockByNumber(first))
        end = doc.findBlockByNumber(last)
        cur.setPosition(end.position() + end.length() - 1, QTextCursor.MoveMode.KeepAnchor)
        cur.insertText("\n".join(new_lines))

    def _select_lines(self, first: int, last: int) -> None:
        doc = self.document()
        sel = QTextCursor(doc.findBlockByNumber(first))
        end = doc.findBlockByNumber(last)
        sel.setPosition(end.position() + end.length() - 1, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(sel)

    def _try_snippet(self, cur: QTextCursor) -> bool:
        if cur.hasSelection():
            return False
        before, _ = self._line_parts(cur)
        m = re.search(r"[A-Za-z_]\w*$", before)
        if not m or (m.start() > 0 and before[m.start() - 1] in ".$>:"):
            return False
        body = snippets.find_snippet(self.language, m.group())
        if body is None:
            return False
        text, stops = snippets.expand(body, ind.leading_whitespace(before), self.style_.unit)
        doc = self.document()
        cur.beginEditBlock()
        cur.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, len(m.group()))
        start = cur.selectionStart()
        cur.insertText(text)
        cur.endEditBlock()
        self.setTextCursor(cur)
        self._snip, self._snip_span = [], None
        if stops:
            order = sorted(k for k in stops if k != 0) + ([0] if 0 in stops else [])
            for k in order:
                group = []
                for a, b in stops[k]:
                    c = QTextCursor(doc)
                    c.setPosition(start + a)
                    c.setPosition(start + b, QTextCursor.MoveMode.KeepAnchor)
                    group.append(c)
                self._snip.append(group)
            span = QTextCursor(doc)
            span.setPosition(start)
            span.setPosition(start + len(text), QTextCursor.MoveMode.KeepAnchor)
            self._snip_span = span
            self._snip_jump()
        return True

    def _snip_jump(self) -> bool:
        """Passa alla tappa successiva dello snippet (le tappe con lo stesso indice sono multi-cursore)."""
        if not self._snip:
            return False
        group = self._snip.pop(0)
        self._set_all(group)
        if not self._snip:
            self._snip_span = None
        return True

    def end_snippet(self) -> None:
        self._snip, self._snip_span = [], None

    def _on_tab(self, cur: QTextCursor) -> None:
        if self._try_snippet(cur):
            return
        if cur.hasSelection():
            first, last = self._selected_block_range(cur)
            if first != last or cur.selectedText().count(" ") or \
                    cur.selectionStart() == cur.block().position():
                return self._shift_lines(first, last, +1)
        if self.style_.use_tabs:
            cur.insertText("\t")
        else:
            col = cur.positionInBlock()
            cur.insertText(" " * (self.style_.width - col % self.style_.width))
        self.setTextCursor(cur)

    def _on_backtab(self, cur: QTextCursor) -> None:
        first, last = self._selected_block_range(cur)
        self._shift_lines(first, last, -1)

    def _shift_lines(self, first: int, last: int, direction: int) -> None:
        doc = self.document()
        lines = [doc.findBlockByNumber(i).text() for i in range(first, last + 1)]
        new = (ind.indent_lines if direction > 0 else ind.dedent_lines)(lines, self.style_)
        cur = self.textCursor()
        cur.beginEditBlock()
        self._replace_lines(first, last, new)
        cur.endEditBlock()
        self._select_lines(first, last)

    def indent_selection(self, direction: int) -> None:
        first, last = self._selected_block_range(self.textCursor())
        self._shift_lines(first, last, direction)

    # Backspace ----------------------------------------------------------------

    def _on_backspace(self, cur: QTextCursor) -> bool:
        if cur.hasSelection() or cur.positionInBlock() == 0:
            return False
        before, after = self._line_parts(cur)
        if self.auto_pairs and before and after and before[-1] in ind.PAIRS \
                and after[0] == ind.PAIRS[before[-1]]:
            cur.beginEditBlock()
            cur.deletePreviousChar()
            cur.deleteChar()
            cur.endEditBlock()
            self.setTextCursor(cur)
            return True
        n = ind.backspace_amount(before, self.style_) if self.smart_indent else 1
        if n > 1:
            cur.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, n)
            cur.removeSelectedText()
            self.setTextCursor(cur)
            return True
        return False

    # Caratteri ----------------------------------------------------------------

    def _on_char(self, cur: QTextCursor, ch: str) -> bool:
        before, after = self._line_parts(cur)

        if self.auto_pairs and not cur.hasSelection() and after[:1] == ch and ch in ind.CLOSERS + "\"'`":
            cur.movePosition(QTextCursor.MoveOperation.Right)
            self.setTextCursor(cur)
            return True

        if self.auto_pairs and cur.hasSelection() and ch in ind.PAIRS:
            sel = cur.selectedText()
            cur.insertText(ch + sel + ind.PAIRS[ch])
            cur.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.MoveAnchor, 1)
            self.setTextCursor(cur)
            return True

        if self.auto_pairs and self.language == "html" and not cur.hasSelection():
            if ch == ">":
                tm = re.search(r"<([A-Za-z][\w:.-]*)(?:\s(?:\"[^\"]*\"|'[^']*'|[^<>\"'])*)?$", before)
                if tm and not before.endswith("/") and tm.group(1).lower() not in autoindent.VOID:
                    name = tm.group(1)
                    cur.beginEditBlock()
                    cur.insertText("></" + name + ">")
                    cur.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.MoveAnchor,
                                     len(name) + 3)
                    cur.endEditBlock()
                    self.setTextCursor(cur)
                    return True
            elif ch == "/" and before.endswith("<"):
                name = self._unclosed_tag(cur.position() - 1)
                if name:
                    cur.insertText("/" + name + ">")
                    self.setTextCursor(cur)
                    self._electric()
                    return True

        if self.auto_pairs and ch in ind.PAIRS and not cur.hasSelection():
            if ch in "\"'`":
                prev = before[-1:] if before else ""
                nxt = after[:1]
                if prev.isalnum() or prev == "\\" or nxt.isalnum():
                    return False
            elif after[:1] and not after[0].isspace() and after[0] not in ind.CLOSERS + ",;":
                return False
            cur.beginEditBlock()
            cur.insertText(ch + ind.PAIRS[ch])
            cur.movePosition(QTextCursor.MoveOperation.Left)
            cur.endEditBlock()
            self.setTextCursor(cur)
            return True

        return False

    def _unclosed_tag(self, pos: int) -> str | None:
        """Nome dell'ultimo tag HTML ancora aperto prima di `pos`."""
        text = self.toPlainText()[max(0, pos - 200_000):pos]
        stack: list[str] = []
        for m in autoindent.TAG_RE.finditer(text):
            name = m.group(2)
            low = name.lower()
            if m.group(1):
                for j in range(len(stack) - 1, -1, -1):
                    if stack[j].lower() == low:
                        del stack[j:]
                        break
            elif m.group(4) != "/" and low not in autoindent.VOID:
                stack.append(name)
        return stack[-1] if stack else None

    # -------------------------------------------------------- azioni sulle righe

    def duplicate_line(self) -> None:
        cur = self.textCursor()
        first, last = self._selected_block_range(cur)
        doc = self.document()
        lines = [doc.findBlockByNumber(i).text() for i in range(first, last + 1)]
        end = doc.findBlockByNumber(last)
        cur.beginEditBlock()
        cur.setPosition(end.position() + end.length() - 1)
        cur.insertText("\n" + "\n".join(lines))
        cur.endEditBlock()
        self.setTextCursor(cur)

    def delete_line(self) -> None:
        cur = self.textCursor()
        first, last = self._selected_block_range(cur)
        doc = self.document()
        a = doc.findBlockByNumber(first).position()
        endb = doc.findBlockByNumber(last)
        b = endb.position() + endb.length()
        c = QTextCursor(doc)
        c.beginEditBlock()
        if b > doc.characterCount() - 1:
            a = max(0, a - 1)
            b = doc.characterCount() - 1
        c.setPosition(a)
        c.setPosition(b, QTextCursor.MoveMode.KeepAnchor)
        c.removeSelectedText()
        c.endEditBlock()
        self.setTextCursor(c)

    def insert_line(self, below: bool) -> None:
        cur = self.textCursor()
        block = cur.block()
        ws = ind.leading_whitespace(block.text())
        cur.beginEditBlock()
        if below:
            cur.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            if ind.opens_block(block.text(), self._ind_lang()):
                ws += self.style_.unit
            cur.insertText("\n" + ws)
        else:
            cur.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            cur.insertText(ws + "\n")
            cur.movePosition(QTextCursor.MoveOperation.Left)
        cur.endEditBlock()
        self.setTextCursor(cur)
        self.ensureCursorVisible()

    def join_lines(self) -> None:
        cur = self.textCursor()
        first, last = self._selected_block_range(cur)
        doc = self.document()
        if first == last:
            last = min(first + 1, doc.blockCount() - 1)
        if last == first:
            return
        lines = [doc.findBlockByNumber(i).text() for i in range(first, last + 1)]
        cur.beginEditBlock()
        self._replace_lines(first, last, [textops.join_lines(lines)])
        cur.endEditBlock()

    def select_line(self) -> None:
        first, last = self._selected_block_range(self.textCursor())
        doc = self.document()
        c = QTextCursor(doc.findBlockByNumber(first))
        endb = doc.findBlockByNumber(min(last + 1, doc.blockCount() - 1))
        c.setPosition(endb.position() if last + 1 < doc.blockCount()
                      else doc.characterCount() - 1, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(c)

    def move_lines(self, direction: int) -> None:
        cur = self.textCursor()
        first, last = self._selected_block_range(cur)
        doc = self.document()
        other = first - 1 if direction < 0 else last + 1
        if other < 0 or other >= doc.blockCount():
            return
        lines = [doc.findBlockByNumber(i).text() for i in range(first, last + 1)]
        neighbour = doc.findBlockByNumber(other).text()
        lo, hi = (other, last) if direction < 0 else (first, other)
        new = lines + [neighbour] if direction < 0 else [neighbour] + lines
        cur.beginEditBlock()
        self._replace_lines(lo, hi, new)
        cur.endEditBlock()
        self._select_lines(first + direction, last + direction)

    def transform_lines(self, fn: Callable[[list[str]], list[str]], whole_if_empty: bool = True) -> None:
        cur = self.textCursor()
        if cur.hasSelection():
            first, last = self._selected_block_range(cur)
        elif whole_if_empty:
            first, last = 0, self.document().blockCount() - 1
        else:
            first = last = cur.blockNumber()
        doc = self.document()
        lines = [doc.findBlockByNumber(i).text() for i in range(first, last + 1)]
        cur.beginEditBlock()
        self._replace_lines(first, last, fn(lines))
        cur.endEditBlock()

    def transform_text(self, fn: Callable[[str], str]) -> None:
        """Applica fn alla selezione (o alla parola sotto il cursore), per ogni cursore."""
        def op(c: QTextCursor) -> None:
            if not c.hasSelection():
                w = self._word_at(c)
                if not w.hasSelection():
                    return
                c.setPosition(w.anchor())
                c.setPosition(w.position(), QTextCursor.MoveMode.KeepAnchor)
            c.insertText(fn(c.selectedText().replace(" ", "\n")))
        self._multi(op)

    def toggle_comment(self) -> None:
        lang = LANGUAGES.get(self.language)
        if not lang or not (lang.line_comment or lang.block_comment):
            return
        marker = lang.line_comment
        cur = self.textCursor()
        first, last = self._selected_block_range(cur)
        doc = self.document()
        lines = [doc.findBlockByNumber(i).text() for i in range(first, last + 1)]
        if marker:
            body = [ln for ln in lines if ln.strip()]
            uncomment = bool(body) and all(ln.lstrip().startswith(marker) for ln in body)
            if uncomment:
                new = [self._strip_marker(ln, marker) for ln in lines]
            else:
                col = min((len(ind.leading_whitespace(ln)) for ln in body), default=0)
                new = [ln[:col] + marker + " " + ln[col:] if ln.strip() else ln for ln in lines]
        else:
            a, b = lang.block_comment
            joined = "\n".join(lines)
            new = joined.replace(a + " ", "", 1).replace(" " + b, "", 1).split("\n") \
                if joined.lstrip().startswith(a) else (a + " " + joined + " " + b).split("\n")
        cur.beginEditBlock()
        self._replace_lines(first, last, new)
        cur.endEditBlock()
        self._select_lines(first, last + len(new) - len(lines))

    @staticmethod
    def _strip_marker(line: str, marker: str) -> str:
        ws = ind.leading_whitespace(line)
        rest = line[len(ws):][len(marker):]
        return ws + (rest[1:] if rest.startswith(" ") else rest)

    def go_to_line(self, number: int, col: int = 0) -> None:
        block = self.document().findBlockByNumber(max(0, number - 1))
        if block.isValid():
            n = block.blockNumber()
            for s, e in list(self._folds.items()):
                if s <= n <= e:
                    self.unfold(s)
            cur = self.textCursor()
            cur.setPosition(block.position() + min(col, len(block.text())))
            self.setTextCursor(cur)
            self.centerCursor()

    def select_range(self, start: int, length: int) -> None:
        c = QTextCursor(self.document())
        c.setPosition(start)
        c.setPosition(start + length, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(c)
        self.centerCursor()

    def detect_and_set(self, path: str | None) -> None:
        text = self.toPlainText()
        self.set_language(detect_language(path, text.split("\n", 1)[0]))
        self.set_indent_style(ind.detect_style(text, self.style_))
