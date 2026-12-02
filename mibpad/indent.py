"""Logica di indentazione intelligente.

Modulo puro (nessuna dipendenza da Qt): lavora solo su stringhe, così si
può leggere, capire e testare senza aprire l'editor.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

OPENERS = "{[("
CLOSERS = "}])"
PAIRS = {"(": ")", "[": "]", "{": "}", '"': '"', "'": "'", "`": "`"}

# Linguaggi dove un ':' finale apre un blocco
COLON_BLOCK = {"python", "yaml"}
# Parole che chiudono un blocco python: la riga dopo rientra di un livello
PY_DEDENT_AFTER = re.compile(r"^(return|pass|break|continue|raise)\b")
# Parole python che riallineano al blocco precedente (else, elif, ...)
PY_DEDENT_SELF = re.compile(r"^(else|elif|except|finally)\b")


@dataclass(frozen=True)
class IndentStyle:
    use_tabs: bool = False
    width: int = 4

    @property
    def unit(self) -> str:
        return "\t" if self.use_tabs else " " * self.width


def leading_whitespace(line: str) -> str:
    return line[: len(line) - len(line.lstrip(" \t"))]


def detect_style(text: str, default: IndentStyle = IndentStyle()) -> IndentStyle:
    """Indovina tab/spazi e larghezza guardando le prime righe indentate."""
    tabs = spaces = 0
    widths: dict[int, int] = {}
    prev = 0
    for line in text.splitlines()[:500]:
        if not line.strip():
            continue
        ws = leading_whitespace(line)
        if ws.startswith("\t"):
            tabs += 1
        elif ws:
            spaces += 1
            diff = abs(len(ws) - prev)
            if diff:
                widths[diff] = widths.get(diff, 0) + 1
        prev = len(ws) if not ws.startswith("\t") else 0
    if tabs > spaces:
        return IndentStyle(True, default.width)
    if spaces:
        common = [w for w in (2, 3, 4, 8) if w in widths]
        if common:
            return IndentStyle(False, max(common, key=lambda w: widths[w]))
    return default


def _strip_trailing_comment(code: str, language: str) -> str:
    """Toglie un commento di riga finale (approssimato, ignora le stringhe)."""
    markers = {"python": "#", "yaml": "#", "sql": "--", "php": "//"}
    marker = markers.get(language, "//")
    in_str: str | None = None
    for i, ch in enumerate(code):
        if in_str:
            if ch == in_str and code[i - 1] != "\\":
                in_str = None
        elif ch in "\"'":
            in_str = ch
        elif code.startswith(marker, i):
            return code[:i]
    return code


def opens_block(line_before: str, language: str) -> bool:
    """True se la riga (fino al cursore) apre un blocco."""
    code = _strip_trailing_comment(line_before, language).rstrip()
    if not code:
        return False
    if code[-1] in OPENERS:
        return True
    if language in COLON_BLOCK and code.endswith(":"):
        return True
    if language == "html" and re.search(r"<(?!/)(?!(?:br|hr|img|input|meta|link)\b)[a-zA-Z][^>/]*>$", code):
        return True
    return False


def newline_text(line_before: str, line_after: str, language: str, style: IndentStyle) -> tuple[str, int]:
    """Testo da inserire premendo Invio.

    Ritorna (testo, offset_cursore_dalla_fine_del_testo): l'offset serve nel
    caso `{|}` dove il cursore deve restare sulla riga centrale.
    """
    base = leading_whitespace(line_before)
    stripped = line_before.strip()
    extra = ""

    if opens_block(line_before, language):
        extra = style.unit
    elif language == "python" and PY_DEDENT_AFTER.match(stripped) and base.endswith(style.unit):
        base = base[: -len(style.unit)]

    # Cursore tra una coppia: {|} -> due righe, cursore in mezzo
    after = line_after.lstrip()
    if line_before and line_before[-1] in OPENERS and after[:1] == PAIRS[line_before[-1]]:
        middle = "\n" + base + extra
        return middle + "\n" + base, len("\n" + base)

    return "\n" + base + extra, 0


def should_dedent_on_char(line_before: str, ch: str, style: IndentStyle) -> bool:
    """True se digitando `ch` su una riga di soli spazi va tolto un livello."""
    return ch in CLOSERS and line_before.strip() == "" and line_before.endswith(style.unit)


def python_dedent_keyword(line: str, style: IndentStyle) -> bool:
    """True se la riga appena scritta (else:, elif ...:) va riallineata."""
    s = line.strip()
    return bool(PY_DEDENT_SELF.match(s)) and s.endswith(":") and line.startswith(style.unit)


def backspace_amount(line_before: str, style: IndentStyle) -> int:
    """Quanti caratteri cancellare con Backspace (1 o un livello intero)."""
    if line_before and line_before.strip() == "":
        if style.use_tabs:
            return 1
        extra = len(line_before) % style.width
        return extra or style.width
    return 1


def indent_lines(lines: list[str], style: IndentStyle) -> list[str]:
    return [style.unit + ln if ln.strip() else ln for ln in lines]


def dedent_lines(lines: list[str], style: IndentStyle) -> list[str]:
    out = []
    for ln in lines:
        if style.use_tabs and ln.startswith("\t"):
            out.append(ln[1:])
        else:
            n = 0
            while n < style.width and n < len(ln) and ln[n] == " ":
                n += 1
            out.append(ln[n:] if n else (ln[1:] if ln.startswith("\t") else ln))
    return out


def reindent_line(prev_lines: list[str], current: str, language: str, style: IndentStyle) -> str:
    """Riallinea `current` in base alla prima riga non vuota che la precede."""
    for prev in reversed(prev_lines):
        if prev.strip():
            ws = leading_whitespace(prev)
            if opens_block(prev, language):
                ws += style.unit
            elif language == "python" and PY_DEDENT_AFTER.match(prev.strip()) and ws.endswith(style.unit):
                ws = ws[: -len(style.unit)]
            if current.strip().startswith(tuple(CLOSERS)) and ws.endswith(style.unit):
                ws = ws[: -len(style.unit)]
            return ws + current.lstrip()
    return current.lstrip()
