"""Evidenziazione della sintassi basata su espressioni regolari."""
from __future__ import annotations

import re

from PySide6.QtCore import QRegularExpression, Qt
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat

from .languages import LANGUAGES
from .themes import THEMES, bracket_colors

BRACKET_RE = re.compile(r"[()\[\]{}]")
NO_BRACKETS = {"text", "markdown"}


def _fmt(color: str, bold: bool = False, italic: bool = False) -> QTextCharFormat:
    f = QTextCharFormat()
    f.setForeground(QColor(color))
    if bold:
        f.setFontWeight(QFont.Weight.Bold)
    f.setFontItalic(italic)
    return f


class Highlighter(QSyntaxHighlighter):
    def __init__(self, document, language: str = "text", theme: str = "dark"):
        super().__init__(document)
        self._language = language
        self._theme = theme
        self._rules: list[tuple[QRegularExpression, QTextCharFormat]] = []
        self._block: tuple[QRegularExpression, QRegularExpression] | None = None
        self._block_fmt = QTextCharFormat()
        self.colorize_brackets = True
        self._skip_names: set[str] = set()
        self._bracket_cols: list[QColor] = []
        self._build()

    def set_brackets(self, on: bool) -> None:
        self.colorize_brackets = on
        self.rehighlight()

    def set_language(self, language: str) -> None:
        self._language = language
        self._build()
        self.rehighlight()

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        self._build()
        self.rehighlight()

    def _build(self) -> None:
        lang = LANGUAGES.get(self._language, LANGUAGES["text"])
        c = THEMES[self._theme]
        self._skip_names = {QColor(c["string"]).name(), QColor(c["comment"]).name()}
        self._bracket_cols = [QColor(x) for x in bracket_colors(c)]
        opt = QRegularExpression.PatternOption.CaseInsensitiveOption if lang.case_insensitive else \
            QRegularExpression.PatternOption.NoPatternOption
        rules: list[tuple[str, QTextCharFormat]] = []

        # L'ordine conta: le regole successive sovrascrivono le precedenti
        rules.append((r"\b\d+(\.\d+)?([eE][+-]?\d+)?\b|\b0x[0-9a-fA-F]+\b", _fmt(c["number"])))
        if lang.types:
            rules.append((r"\b(" + "|".join(lang.types) + r")\b", _fmt(c["type"])))
        if lang.keywords:
            rules.append((r"\b(" + "|".join(re.escape(k) for k in lang.keywords) + r")\b",
                          _fmt(c["keyword"], bold=True)))
        if "variable" in lang.extra:
            rules.append((lang.extra["variable"], _fmt(c["variable"])))
        if self._language == "python":
            rules.append((r"\b(def|class)\s+(\w+)", _fmt(c["type"], bold=True)))
            rules.append((r"@\w+(\.\w+)*", _fmt(c["variable"])))
        if self._language in ("html",):
            rules.append((r"</?[A-Za-z][\w:-]*|/?>", _fmt(c["tag"])))
            rules.append((r"\b[\w:-]+(?==)", _fmt(c["attr"])))
        if self._language == "css":
            rules.append((r"[.#][A-Za-z_][\w-]*", _fmt(c["type"])))
            rules.append((r"\b[a-z-]+(?=\s*:)", _fmt(c["variable"])))
        if self._language == "json":
            rules.append((r'"(?:[^"\\]|\\.)*"(?=\s*:)', _fmt(c["variable"])))
        if self._language == "diff":
            rules.append((r"^@@.*$", _fmt(c["tag"], bold=True)))
            rules.append((r"^\+(?!\+\+).*$", _fmt("#4caf50")))
            rules.append((r"^-(?!--).*$", _fmt("#e5484d")))
            rules.append((r"^(\+\+\+|---|diff |index ).*$", _fmt(c["keyword"], bold=True)))
        if self._language == "markdown":
            rules.append((r"^#{1,6}\s.*$", _fmt(c["keyword"], bold=True)))
            rules.append((r"`[^`]+`", _fmt(c["string"])))
            rules.append((r"\*\*[^*]+\*\*", _fmt(c["type"], bold=True)))
        for q in lang.strings:
            rules.append((rf"{re.escape(q)}(?:[^{re.escape(q)}\\]|\\.)*{re.escape(q)}?", _fmt(c["string"])))
        if lang.line_comment:
            rules.append((re.escape(lang.line_comment) + r".*$", _fmt(c["comment"], italic=True)))

        self._rules = [(QRegularExpression(p, opt), f) for p, f in rules]

        if lang.block_comment:
            a, b = lang.block_comment
            self._block = (QRegularExpression(re.escape(a)), QRegularExpression(re.escape(b)))
            self._block_fmt = _fmt(c["comment"], italic=True)
        else:
            self._block = None

    def highlightBlock(self, text: str) -> None:
        for rx, fmt in self._rules:
            it = rx.globalMatch(text)
            while it.hasNext():
                m = it.next()
                self.setFormat(m.capturedStart(), m.capturedLength(), fmt)

        prev = max(0, self.previousBlockState())
        depth = prev >> 1
        comment_state = 0
        if self._block:
            start_rx, end_rx = self._block
            open_len = len(start_rx.pattern().replace("\\", ""))
            continuing = bool(prev & 1)
            start = 0 if continuing else start_rx.match(text).capturedStart()
            while start >= 0:
                end = end_rx.match(text, start + (0 if continuing else open_len))
                continuing = False
                if end.hasMatch():
                    length = end.capturedEnd() - start
                    self.setFormat(start, length, self._block_fmt)
                    start = start_rx.match(text, end.capturedEnd()).capturedStart()
                else:
                    comment_state = 1
                    self.setFormat(start, len(text) - start, self._block_fmt)
                    break
        if self.colorize_brackets and self._language not in NO_BRACKETS:
            depth = self._color_brackets(text, depth)
        self.setCurrentBlockState((min(depth, 60) << 1) | comment_state)

    def _color_brackets(self, text: str, depth: int) -> int:
        """Colora ogni parentesi in base alla profondità; le chiusure orfane diventano rosse."""
        cols = self._bracket_cols
        for m in BRACKET_RE.finditer(text):
            i = m.start()
            base = self.format(i)
            brush = base.foreground()
            if brush.style() != Qt.BrushStyle.NoBrush and brush.color().name() in self._skip_names:
                continue
            ch = m.group()
            if ch in "([{":
                color = cols[depth % len(cols)]
                depth += 1
            elif depth > 0:
                depth -= 1
                color = cols[depth % len(cols)]
            else:
                color = QColor("#ff4444")
            f = QTextCharFormat(base)
            f.setForeground(color)
            self.setFormat(i, 1, f)
        return depth
