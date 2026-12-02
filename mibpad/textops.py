"""Trasformazioni di testo pure: righe, maiuscole, ricerca fuzzy, simboli."""
from __future__ import annotations

import re

# ------------------------------------------------------------------ righe


def sort_lines(lines: list[str], reverse: bool = False, ignore_case: bool = False,
               numeric: bool = False) -> list[str]:
    def key(s: str):
        if numeric:
            m = re.search(r"-?\d+(?:\.\d+)?", s)
            return (0, float(m.group())) if m else (1, s.lower() if ignore_case else s)
        return s.lower() if ignore_case else s
    return sorted(lines, key=key, reverse=reverse)


def unique_lines(lines: list[str]) -> list[str]:
    seen: set[str] = set()
    out = []
    for ln in lines:
        if ln not in seen:
            seen.add(ln)
            out.append(ln)
    return out


def join_lines(lines: list[str]) -> str:
    parts = [lines[0].rstrip()] + [x for x in (ln.strip() for ln in lines[1:]) if x] if lines else []
    return " ".join(parts)


def remove_blank_lines(lines: list[str]) -> list[str]:
    return [ln for ln in lines if ln.strip()]


# ---------------------------------------------------------------- maiuscole


def _words(s: str) -> list[str]:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s)
    return [w for w in re.split(r"[\s_\-]+", s) if w]


def to_snake(s: str) -> str:
    return "_".join(w.lower() for w in _words(s))


def to_camel(s: str) -> str:
    w = _words(s)
    return (w[0].lower() + "".join(x.capitalize() for x in w[1:])) if w else s


def to_pascal(s: str) -> str:
    return "".join(x.capitalize() for x in _words(s))


def to_kebab(s: str) -> str:
    return "-".join(w.lower() for w in _words(s))


CASE_OPS = {
    "MAIUSCOLO": str.upper,
    "minuscolo": str.lower,
    "Iniziali Maiuscole": str.title,
    "snake_case": to_snake,
    "camelCase": to_camel,
    "PascalCase": to_pascal,
    "kebab-case": to_kebab,
    "Inverti": str.swapcase,
}

# ------------------------------------------------------------------ fuzzy


def fuzzy_score(query: str, text: str) -> int | None:
    """Punteggio di una ricerca per sottosequenza (None se non combacia).

    Premia: caratteri consecutivi, inizio parola, corrispondenza nel nome file.
    """
    if not query:
        return 0
    q, t = query.lower(), text.lower()
    score = 0
    pos = -1
    prev = -2
    for ch in q:
        i = t.find(ch, pos + 1)
        if i < 0:
            return None
        score += 1
        if i == prev + 1:
            score += 5
        if i == 0 or t[i - 1] in "/\\ _-.:":
            score += 8
        pos = prev = i
    base = t.rsplit("/", 1)[-1]
    if q in base:
        score += 25
    if base.startswith(q):
        score += 15
    return score - len(text) // 20


def fuzzy_filter(query: str, items: list[str], limit: int = 100) -> list[str]:
    scored = []
    for it in items:
        s = fuzzy_score(query, it)
        if s is not None:
            scored.append((-s, len(it), it))
    scored.sort()
    return [it for _, _, it in scored[:limit]]


# ---------------------------------------------------------------- simboli

_SYMBOL_RULES: dict[str, list[tuple[str, re.Pattern]]] = {
    "python": [("class", re.compile(r"^\s*class\s+(\w+)")),
               ("def", re.compile(r"^\s*(?:async\s+)?def\s+(\w+)"))],
    "javascript": [("class", re.compile(r"^\s*(?:export\s+)?(?:default\s+)?class\s+(\w+)")),
                   ("function", re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s*\*?\s*(\w+)")),
                   ("const", re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>")),
                   ("method", re.compile(r"^\s{2,}(?:async\s+)?(\w+)\s*\([^)]*\)\s*\{"))],
    "php": [("class", re.compile(r"^\s*(?:abstract\s+|final\s+)?(?:class|interface|trait)\s+(\w+)")),
            ("function", re.compile(r"^\s*(?:(?:public|private|protected|static|final|abstract)\s+)*function\s+&?(\w+)"))],
    "c": [("class", re.compile(r"^\s*(?:class|struct|enum|interface|namespace)\s+(\w+)")),
          ("function", re.compile(r"^[\w:\<\>\*&\s]+?\b(\w+)\s*\([^;]*\)\s*(?:const\s*)?\{?\s*$"))],
    "sql": [("create", re.compile(r"^\s*create\s+(?:or\s+replace\s+)?(?:table|view|procedure|function|trigger|index)\s+(?:if\s+not\s+exists\s+)?[`\[]?([\w.]+)", re.I))],
    "markdown": [("h", re.compile(r"^(#{1,6})\s+(.*)"))],
    "shell": [("function", re.compile(r"^\s*(?:function\s+)?(\w+)\s*\(\)\s*\{?"))],
    "css": [("rule", re.compile(r"^([.#@]?[\w\-.#:\s>,+~*\[\]=\"']+?)\s*\{"))],
}
_C_KEYWORDS = {"if", "for", "while", "switch", "catch", "return", "else", "sizeof"}


def extract_symbols(text: str, language: str) -> list[tuple[int, str, str]]:
    """Ritorna [(numero_riga_da_1, tipo, nome)]."""
    rules = _SYMBOL_RULES.get(language)
    if not rules:
        return []
    out = []
    for n, line in enumerate(text.split("\n"), 1):
        if len(line) > 300:
            continue
        for kind, rx in rules:
            m = rx.match(line)
            if not m:
                continue
            if language == "markdown":
                out.append((n, f"h{len(m.group(1))}", m.group(2).strip()))
            else:
                name = m.group(1).strip()
                if name in _C_KEYWORDS:
                    continue
                out.append((n, kind, name))
            break
    return out


# --------------------------------------------------------------- statistiche

def text_stats(text: str) -> dict[str, int]:
    return {
        "righe": text.count("\n") + 1,
        "parole": len(re.findall(r"\S+", text)),
        "caratteri": len(text),
        "senza_spazi": len(re.sub(r"\s", "", text)),
    }


# ------------------------------------------------------------------ tipi di file

BINARY_EXT = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".gz", ".xz", ".7z", ".tar", ".so",
              ".exe", ".dll", ".o", ".a", ".class", ".pyc", ".woff", ".woff2", ".ttf", ".otf", ".mp3",
              ".mp4", ".mkv", ".webp", ".sqlite", ".db", ".deb", ".AppImage", ".jar"}
IGNORED_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".idea", ".mypy_cache",
                ".pytest_cache", "dist", "build", ".svn", ".hg", ".cache"}


def looks_binary(data: bytes) -> bool:
    return b"\x00" in data[:4096]


# ------------------------------------------------------------------- rientri


def mixed_indent(lines: list[str]) -> bool:
    """True se ci sono righe rientrate solo con tab e altre solo con spazi (≥2)."""
    tabs = spaces = 0
    for ln in lines[:20000]:
        if not ln or ln[0] not in " \t":
            continue
        if ln[0] == "\t":
            tabs += 1
        elif ln.startswith("  ") and ln.strip():
            spaces += 1
        if tabs and spaces:
            return True
    return False


def convert_indent(line: str, to_tabs: bool, width: int) -> str:
    """Converte il rientro iniziale di una riga tra tab e spazi."""
    body = line.lstrip(" \t")
    lead = line[: len(line) - len(body)]
    if not body:
        return ""
    cols = len(lead.expandtabs(width))
    return ("\t" * (cols // width) + " " * (cols % width) if to_tabs else " " * cols) + body
