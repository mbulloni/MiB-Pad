"""Cerca e sostituisci sul testo intero (modulo puro, senza Qt).

Il documento usa `\\n` come fine riga (il tipo di fine riga si applica al salvataggio), quindi:
  - nel pattern `\\r\\n` vale come «a capo» e `\\r` da solo non combacia mai;
  - nella sostituzione `\\r\\n` diventa un a capo e `\\r` da solo sparisce;
  - `\\n`, `\\t`, `\\\\` e i gruppi `\\1`, `\\g<nome>`, `$1`, `${1}` funzionano nella modalità regex.
"""
from __future__ import annotations

import re

_ESC = re.compile(r"\\\\|\\r\\n|\\r")
_NAMED = re.compile(r"\(\?<(?![=!])([A-Za-z_]\w*)>")
_TEMPLATE = re.compile(r"\\\\|\\r\\n|\\r|\$\{(\d+)\}|\$(\d)")


def _pattern_text(text: str, crlf: bool = False) -> str:
    if crlf:                    # file su disco: \r\n è davvero CR LF, si cambiano solo i gruppi con nome
        return _NAMED.sub(r"(?P<\1>", text)

    def sub(m: re.Match) -> str:
        t = m.group()
        if t == "\\\\":
            return t
        return "\\n" if t == "\\r\\n" else "\\x00"      # un \r isolato non può esistere nel documento
    return _NAMED.sub(r"(?P<\1>", _ESC.sub(sub, text))


def compile_pattern(text: str, *, regex: bool, case: bool, word: bool, crlf: bool = False) -> re.Pattern:
    """Pattern Python; `re.error` se la regex non è valida. `crlf`: testo di un file (CR LF reali)."""
    body = _pattern_text(text, crlf) if regex else re.escape(text)
    if word:
        body = rf"\b(?:{body})\b"
    return re.compile(body, re.MULTILINE | (0 if case else re.IGNORECASE))


def _template(text: str, crlf: bool = False) -> str:
    def sub(m: re.Match) -> str:
        t = m.group()
        if t in ("\\\\", "\\r\\n", "\\r") and crlf:
            return t
        if t == "\\\\":
            return t
        if t == "\\r\\n":
            return "\\n"
        if t == "\\r":
            return ""
        return "\\g<" + (m.group(1) or m.group(2)) + ">"
    return _TEMPLATE.sub(sub, text)


def expand(m: re.Match, template: str, *, regex: bool, crlf: bool = False) -> str:
    """Testo che sostituisce la corrispondenza `m`."""
    if not regex:
        return template
    try:
        return m.expand(_template(template, crlf))
    except (re.error, IndexError):
        return template


def search_forward(rx: re.Pattern, text: str, pos: int) -> tuple[re.Match | None, bool]:
    """Prima corrispondenza non vuota da `pos`; ripartendo dall'inizio se serve. (match, ricominciato)"""
    for m in rx.finditer(text, pos):
        if m.end() > m.start():
            return m, False
    for m in rx.finditer(text, 0, max(pos, 0)):
        if m.end() > m.start():
            return m, True
    return None, False


def search_backward(rx: re.Pattern, text: str, pos: int) -> tuple[re.Match | None, bool]:
    """Ultima corrispondenza non vuota che finisce prima di `pos`; altrimenti l'ultima del testo."""
    last = None
    for m in rx.finditer(text, 0, pos):
        if m.end() > m.start():
            last = m
    if last is not None:
        return last, False
    for m in rx.finditer(text, pos):
        if m.end() > m.start():
            last = m
    return last, last is not None


def count(rx: re.Pattern, text: str, limit: int = 5000) -> int:
    n = 0
    for m in rx.finditer(text):
        if m.end() > m.start():
            n += 1
            if n >= limit:
                break
    return n
