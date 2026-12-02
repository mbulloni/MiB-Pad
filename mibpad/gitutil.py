"""Git leggero: confronto tra il buffer e HEAD (modulo puro, usa solo il comando `git`)."""
from __future__ import annotations

import difflib
import os
import subprocess
from dataclasses import dataclass

MAX_LINES = 20000


@dataclass(frozen=True)
class Hunk:
    tag: str   # replace | insert | delete (rispetto al vecchio testo)
    i1: int    # righe vecchie [i1, i2)
    i2: int
    j1: int    # righe nuove [j1, j2)
    j2: int


def _run(args: list[str], cwd: str) -> str | None:
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.decode("utf-8", errors="replace") if r.returncode == 0 else None


def repo_root(path: str) -> str | None:
    out = _run(["rev-parse", "--show-toplevel"], os.path.dirname(os.path.abspath(path)) or ".")
    return out.strip() if out else None


def head_lines(path: str) -> list[str] | None:
    """Righe del file in HEAD, o None se il file non è tracciato / non c'è un repository."""
    root = repo_root(path)
    if not root:
        return None
    rel = os.path.relpath(os.path.realpath(path), os.path.realpath(root))
    out = _run(["show", f"HEAD:{rel}"], root)
    return None if out is None else out.replace("\r\n", "\n").split("\n")


def diff_hunks(old: list[str], new: list[str]) -> list[Hunk]:
    if len(old) > MAX_LINES or len(new) > MAX_LINES:
        return []
    sm = difflib.SequenceMatcher(None, old, new, autojunk=False)
    return [Hunk(*op) for op in sm.get_opcodes() if op[0] != "equal"]


def markers(hunks: list[Hunk], n_lines: int) -> dict[int, str]:
    """Numero riga (da 0) -> add | mod | del."""
    out: dict[int, str] = {}
    for h in hunks:
        if h.tag == "insert":
            for j in range(h.j1, h.j2):
                out[j] = "add"
        elif h.tag == "replace":
            for j in range(h.j1, h.j2):
                out[j] = "mod"
        elif h.tag == "delete":
            out.setdefault(min(h.j1, max(0, n_lines - 1)), "del")
    return out


def hunk_at(hunks: list[Hunk], line: int, n_lines: int) -> Hunk | None:
    for h in hunks:
        if h.j1 <= line < h.j2 or (h.j1 == h.j2 and line == min(h.j1, max(0, n_lines - 1))):
            return h
    return None


def unified(old: list[str], new: list[str], name: str) -> str:
    return "\n".join(difflib.unified_diff(old, new, f"HEAD:{name}", f"buffer:{name}", lineterm=""))
