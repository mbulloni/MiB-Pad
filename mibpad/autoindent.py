"""Motore di rientro consapevole del contesto (modulo puro, senza Qt).

Legge più righe, non solo l'ultima: tiene una pila delle parentesi aperte, riconosce le
istruzioni spezzate su più righe, i corpi senza graffe (`if (x)` + riga sotto), `switch/case`,
le catene `.metodo()`, i blocchi Python, i tag HTML annidati e i blocchi shell (`then/fi`).

Funzioni pubbliche:
    compute_indents(...)   rientro corretto per un intervallo di righe
    new_line(...)          cosa inserire premendo Invio
    electric_indent(...)   rientro di una riga dopo aver digitato `}` `)` `]` `>` ...
    reindent_range(...)    riformatta i rientri di un intervallo
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .indent import IndentStyle, leading_whitespace as ws
from .languages import LANGUAGES

OPEN = "([{"
CLOSE = ")]}"
MATCH = {")": "(", "]": "[", "}": "{"}
BR_RE = re.compile(r"[()\[\]{}]")

FAMILIES = {"python": "python", "yaml": "yaml", "html": "html", "shell": "shell", "sql": "sql",
            "markdown": "text", "text": "text"}
NO_CONT = {"css", "json", "sql"}  # niente istruzioni su più righe a livello blocco

CONT_END = re.compile(r"(?:(?<![+\-])[+\-]|[*/%=&|^?]|&&|\|\||=>|->|\?\?|\.\.\.)\s*$")
CONT_START = re.compile(r"^(?:\.(?!\.)|->|\?(?!\?)|:(?!:)|&&|\|\||\+(?!\+)|-(?![-\d>])|\*(?!/)|==|\?\?|<<|>>)")
CONTROL = re.compile(r"^(?:\}\s*)?(?:else\s+if|elseif|if|for|foreach|while|else)\b")
CASE_LABEL = re.compile(r"^(?:case\b[^;{]*:|default\s*:)")
SHELL_LABEL = re.compile(r"^[\w*?\"'$.\-|]+\)")
PY_DEDENT_AFTER = re.compile(r"^(return|pass|break|continue|raise)\b")
PY_DEDENT_SELF = re.compile(r"^(else|elif|except|finally)\b")
PY_HEADER = re.compile(r"^(if|elif|try|except|for|while|with|else)\b")

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source",
        "track", "wbr"}
TAG_RE = re.compile(r'<(/?)([A-Za-z][\w:.-]*)((?:"[^"]*"|\'[^\']*\'|[^>"\'])*?)(/?)>')
OPEN_UNTERM = re.compile(r'<([A-Za-z][\w:.-]*)(?:"[^"]*"|\'[^\']*\'|[^>"\'])*$')


def family(language: str) -> str:
    return FAMILIES.get(language, "brace")


# --------------------------------------------------------------------- maschera


def mask_lines(lines: list[str], language: str) -> tuple[list[str], list[str], list[str]]:
    """Sostituisce con spazi stringhe e commenti. Ritorna (codice, stato_inizio, stato_fine)."""
    lang = LANGUAGES.get(language)
    fam = family(language)
    if fam in ("text", "yaml") or lang is None:
        if fam == "yaml":
            out = [re.sub(r"\s#.*$", "", ln) if "#" in ln else ln for ln in lines]
            return out, [""] * len(lines), [""] * len(lines)
        return list(lines), [""] * len(lines), [""] * len(lines)

    lc = lang.line_comment
    lcs = (lc, "#") if language == "php" else ((lc,) if lc else ())
    bc = lang.block_comment
    quotes = "" if fam == "html" else "".join(lang.strings)
    python = language == "python"
    state: tuple[str, str] | None = None
    out, starts, ends = [], [], []
    for line in lines:
        starts.append(state[0] if state else "")
        res: list[str] = []
        i, n = 0, len(line)
        while i < n:
            if state is not None:
                kind, end = state
                if kind == "comment":
                    j = line.find(end, i)
                    if j < 0:
                        res.append(" " * (n - i))
                        i = n
                    else:
                        res.append(" " * (j + len(end) - i))
                        i = j + len(end)
                        state = None
                else:
                    k = i
                    while k < n and not line.startswith(end, k):
                        k += 2 if line[k] == "\\" else 1
                    if k >= n:
                        res.append(" " * (n - i))
                        i = n
                    else:
                        res.append(" " * (k + len(end) - i))
                        i = k + len(end)
                        state = None
                continue
            if fam != "html" and any(line.startswith(m, i) for m in lcs):
                res.append(" " * (n - i))
                break
            if bc and line.startswith(bc[0], i):
                state = ("comment", bc[1])
                res.append(" " * len(bc[0]))
                i += len(bc[0])
                continue
            if python and (line.startswith('"""', i) or line.startswith("'''", i)):
                state = ("string", line[i:i + 3])
                res.append("   ")
                i += 3
                continue
            c = line[i]
            if c in quotes:
                k = i + 1
                while k < n and line[k] != c:
                    k += 2 if line[k] == "\\" else 1
                if k >= n:
                    if c == "`":
                        state = ("string", "`")
                    res.append(" " * (n - i))
                    i = n
                else:
                    res.append(" " * (k + 1 - i))
                    i = k + 1
                continue
            res.append(c)
            i += 1
        out.append("".join(res))
        ends.append(state[0] if state else "")
    return out, starts, ends


# ----------------------------------------------------------------------- motore


@dataclass
class _Open:
    ch: str            # ( [ { oppure 'k' (parola chiave shell)
    base: str          # rientro dell'istruzione che contiene l'apertura
    line_indent: str   # rientro della riga fisica dell'apertura
    ccol: int          # colonna dell'apertura rispetto all'inizio del contenuto
    has_after: bool    # c'è codice dopo l'apertura sulla stessa riga
    case_open: bool = False


def compute_indents(lines: list[str], first: int, last: int, language: str, style: IndentStyle,
                    force_last: bool = False, align: bool = True) -> list[str]:
    """Rientro per lines[first..last]; le righe prima di `first` sono prese come sono.

    force_last: l'ultima riga è quella appena creata (anche se vuota) e va calcolata comunque.
    """
    last = min(last, len(lines) - 1)
    if last < first:
        return []
    fam = family(language)
    if fam == "text":
        return [ws(lines[i]) for i in range(first, last + 1)]
    if fam == "yaml":
        return _yaml_indents(lines, first, last, style, force_last)
    if fam == "html":
        return _html_indents(lines, first, last, style, force_last)

    masked, starts, ends = mask_lines(lines[: last + 1], language)
    unit = style.unit
    paren_like = "([{" if fam in ("python", "sql") else "(["
    cont_enabled = language not in NO_CONT and fam == "brace"
    indents = [""] * (last + 1)

    stack: list[_Open] = []
    stmt_indent = ""
    last_stmt_indent = ""
    stmt_text = ""
    in_stmt = False
    pending: str | None = None
    ctrl_candidate = False
    prev_last = ""
    py_colon = False
    py_dedent = False
    comment_ws = ""
    seen_code = False
    body_owner: str | None = None  # rientro dell'istruzione di controllo che possiede il corpo corrente

    def aligned(top: _Open) -> str:
        if align and top.ch in "([" and top.has_after:
            return top.line_indent + " " * (top.ccol + 1)
        return top.base + unit

    for i in range(last + 1):
        raw, code = lines[i], masked[i]
        s = code.strip()
        actual = ws(raw)
        forced = force_last and i == last
        computing = i >= first
        top = stack[-1] if stack else None
        in_paren = top is not None and top.ch in paren_like
        if in_paren:
            kind = "bracket"
        elif in_stmt:
            kind = "cont"
        elif pending is not None:
            kind = "body"
        else:
            kind = "start"
            # catena `.metodo()` / operatore a inizio riga: prosegue l'istruzione precedente
            if (cont_enabled and seen_code and s and prev_last not in "{;" and CONT_START.match(s)
                    and (prev_last != "}" or re.match(r"\.(?!\.)|->", s))):
                kind = "cont"

        if starts[i] == "string":
            ind = actual
        elif starts[i] == "comment":
            ind = comment_ws + " " if (computing and s.startswith("*")) else actual
        elif not s and not forced:
            indents[i] = "" if computing else actual
            continue
        elif not computing:
            ind = actual
        elif language == "c" and s.startswith("#"):
            indents[i] = ""
            continue
        else:
            ind = _decide(fam, s, kind, top, stack, actual, forced, unit, aligned, stmt_indent,
                          last_stmt_indent, pending, prev_last, in_stmt, py_colon, py_dedent,
                          cont_enabled, seen_code)
        indents[i] = ind

        # --- aggiorna lo stato con la riga appena sistemata -------------------------------
        if starts[i] != "comment" and ends[i] == "comment":
            comment_ws = ind
        cur_base = ind if (stack or kind == "start" or kind == "body") else stmt_indent
        if kind in ("start", "body"):
            stmt_indent = ind
            stmt_text = s
        if kind == "body" and body_owner is None:
            body_owner = pending
        lead = len(actual)

        if fam == "shell":
            cur_base = _shell_line(s, code, ind, stack, cur_base, lead)
        for m in BR_RE.finditer(code):
            ch = m.group()
            if ch in OPEN:
                stack.append(_Open(ch, cur_base, ind, m.start() - lead, bool(code[m.end():].strip())))
            else:
                for j in range(len(stack) - 1, -1, -1):
                    if stack[j].ch == MATCH[ch]:
                        cur_base = stack[j].base
                        del stack[j:]
                        break
        if CASE_LABEL.match(s) or (fam == "shell" and SHELL_LABEL.match(s) and stack and stack[-1].ch == "k"):
            if stack:
                stack[-1].case_open = True

        top_after = stack[-1] if stack else None
        if s:
            seen_code = True
            if top_after is None or top_after.ch not in paren_like:
                lastc = s[-1]
                if fam == "python":
                    in_stmt = s.endswith("\\")
                    py_colon = s.endswith(":")
                    py_dedent = bool(PY_DEDENT_AFTER.match(stmt_text))
                else:
                    ends_stmt = True
                    if lastc in ";{}":
                        ends_stmt = True
                    elif cont_enabled and (CONT_END.search(s) and not s.endswith(("++", "--"))):
                        ends_stmt = False
                    elif cont_enabled and lastc == "," and top_after is None:
                        ends_stmt = False
                    in_stmt = not ends_stmt
                    if kind in ("start", "body") and CONTROL.match(s):
                        ctrl_candidate = True
                    pending = None
                    if ctrl_candidate:
                        if lastc in ";{}":
                            ctrl_candidate = False
                        elif ends_stmt and (lastc == ")" or re.search(r"\b(else|do)$", s)):
                            pending = stmt_indent
                            ctrl_candidate = False
                if top_after is None:
                    stmt_indent = cur_base  # tornati al livello file: l'istruzione è quella che ha aperto
                    last_stmt_indent = body_owner if body_owner is not None else stmt_indent
                    if not in_stmt and pending is None:
                        body_owner = None
            prev_last = s[-1]
    return indents[first:last + 1]


def _shell_line(s: str, code: str, ind: str, stack: list[_Open], cur_base: str, lead: int) -> str:
    """Parole chiave shell: then/do/case..in aprono, fi/done/esac chiudono, else/elif riaprono."""
    def pop_k() -> str | None:
        for j in range(len(stack) - 1, -1, -1):
            if stack[j].ch == "k":
                base = stack[j].base
                del stack[j:]
                return base
        return None

    rest = s
    m = re.match(r"(fi|done|esac|else|elif)\b", s)
    if m:
        base = pop_k()
        if base is not None:
            cur_base = base
        rest = s[m.end():]
        if m.group(1) == "else":
            stack.append(_Open("k", cur_base, ind, 0, False))
    net = len(re.findall(r"\b(?:then|do)\b", rest)) - len(re.findall(r"\b(?:fi|done|esac)\b", rest))
    if re.match(r"case\b.*\bin\s*$", s):
        net += 1
    for _ in range(max(net, 0)):
        stack.append(_Open("k", cur_base, ind, 0, False))
    for _ in range(max(-net, 0)):
        pop_k()
    return cur_base


def _decide(fam, s, kind, top, stack, actual, forced, unit, aligned, stmt_indent, last_stmt_indent,
            pending, prev_last, in_stmt, py_colon, py_dedent, cont_enabled, seen_code) -> str:
    first = s[:1]
    # 1) chiusura a inizio riga: allineata all'istruzione che ha aperto
    if first and first in CLOSE:
        for j in range(len(stack) - 1, -1, -1):
            if stack[j].ch == MATCH[first]:
                return stack[j].base
        return last_stmt_indent if forced else actual
    if fam == "shell":
        if re.match(r"(fi|done|esac|else|elif)\b", s):
            for j in range(len(stack) - 1, -1, -1):
                if stack[j].ch == "k":
                    return stack[j].base
        if s.startswith(";;") and top is not None:
            return top.base + unit + unit
    if kind == "bracket":
        return aligned(top)

    # 2) livello blocco (dentro { } / parola chiave) o livello file
    if fam == "python":
        if kind == "cont":
            return stmt_indent + unit
        if not forced:
            return actual  # in Python non si può dedurre il blocco: si rispetta quello scritto
        if py_colon:
            return last_stmt_indent + unit
        if py_dedent and last_stmt_indent.endswith(unit):
            return last_stmt_indent[: -len(unit)]
        return last_stmt_indent

    block = (top.base + unit) if top is not None else last_stmt_indent
    is_label = bool(CASE_LABEL.match(s)) or (fam == "shell" and bool(SHELL_LABEL.match(s)))
    if is_label and top is not None:
        return block
    if top is not None and top.case_open:
        block = block + unit
    if first == "{" and seen_code:
        if kind == "body" and pending is not None:
            return pending
        if kind == "cont" and prev_last not in "=,(+-*/&|?:":
            return stmt_indent
    if kind == "body" and pending is not None:
        return pending + unit
    if kind == "cont":
        return stmt_indent + unit
    return block


# ----------------------------------------------------------------------- YAML


def _yaml_next(prev: str, style: IndentStyle) -> str:
    base = ws(prev)
    s = re.sub(r"\s#.*$", "", prev).strip()
    if s.endswith(":") or s in ("-", "|", ">") or re.search(r":\s*[|>][+-]?$", s):
        return base + style.unit
    if s.startswith("- ") and ":" in s[2:]:
        return base + "  "
    return base


def _yaml_indents(lines, first, last, style, force_last) -> list[str]:
    out = []
    for i in range(first, last + 1):
        if force_last and i == last:
            prev = next((lines[j] for j in range(i - 1, -1, -1) if lines[j].strip()), "")
            out.append(_yaml_next(prev, style))
        else:
            out.append(ws(lines[i]) if lines[i].strip() else "")
    return out


# ----------------------------------------------------------------------- HTML


def _html_indents(lines, first, last, style, force_last) -> list[str]:
    masked, starts, _ = mask_lines(lines[: last + 1], "html")
    unit = style.unit
    stack: list[tuple[str, str]] = []
    in_tag: tuple[str, str] | None = None
    raw_depth = 0  # dentro <pre>/<textarea>: rientri intoccabili
    out = [""] * (last + 1)
    trust_indent = ""
    for i in range(last + 1):
        code = masked[i]
        s = code.strip()
        actual = ws(lines[i])
        forced = force_last and i == last
        computing = i >= first
        if starts[i] == "comment" or raw_depth > 0:
            ind = actual
        elif not s and not forced:
            out[i] = "" if computing else actual
            continue
        elif not computing:
            ind = actual
        elif in_tag is not None:
            ind = in_tag[1] if s.startswith((">", "/>")) else in_tag[1] + unit
        elif s.startswith("</"):
            m = re.match(r"</([\w:.-]+)", s)
            ind = None
            if m:
                for name, base in reversed(stack):
                    if name == m.group(1).lower():
                        ind = base
                        break
            if ind is None:
                ind = (stack[-1][1] + unit) if stack else (trust_indent if forced else "")
        else:
            ind = (stack[-1][1] + unit) if stack else (trust_indent if forced else "")
        out[i] = ind
        if s:
            trust_indent = ind

        p0 = 0
        if in_tag is not None:
            j = code.find(">")
            if j < 0:
                continue
            name, base = in_tag
            if not code[:j].rstrip().endswith("/") and name not in VOID:
                stack.append((name, base))
            in_tag = None
            p0 = j + 1
        last_end = p0
        for m in TAG_RE.finditer(code, p0):
            last_end = m.end()
            name = m.group(2).lower()
            if m.group(1):
                for j in range(len(stack) - 1, -1, -1):
                    if stack[j][0] == name:
                        del stack[j:]
                        break
                if name in ("pre", "textarea"):
                    raw_depth = max(0, raw_depth - 1)
            elif m.group(4) != "/" and name not in VOID:
                stack.append((name, ind))
                if name in ("pre", "textarea"):
                    raw_depth += 1
        mm = OPEN_UNTERM.search(code, last_end)
        if mm:
            in_tag = (mm.group(1).lower(), ind)
    return out[first:last + 1]


# ---------------------------------------------------------------- API di alto livello

MD_BULLET = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(\[[ xX]\]\s+)?")


@dataclass
class NewLine:
    text: str            # da inserire al posto del ritorno a capo
    back: int = 0        # di quanti caratteri tornare indietro con il cursore
    strip_before: int = 0  # caratteri prima del cursore da cancellare (es. elenco puntato vuoto)


def _pair_between(masked_before: str, before: str, after: str, language: str) -> bool:
    a = after.lstrip()
    b = masked_before.rstrip()
    if family(language) == "html":
        m = re.search(r"<([A-Za-z][\w:.-]*)(?:\"[^\"]*\"|'[^']*'|[^>\"'])*(?<!/)>$", b)
        return bool(m and m.group(1).lower() not in VOID and a.startswith("</"))
    if not b or b[-1] not in OPEN or not a:
        return False
    return a[0] == CLOSE[OPEN.index(b[-1])]


def new_line(prev_lines: list[str], before: str, after: str, language: str, style: IndentStyle,
             align: bool = True) -> NewLine:
    """Testo da inserire premendo Invio con il cursore tra `before` e `after`."""
    fam = family(language)
    after_text = after.lstrip()

    if fam == "text":
        m = MD_BULLET.match(before) if language == "markdown" else None
        if m:
            if not before[m.end():].strip():
                return NewLine("", 0, len(before))
            marker = m.group(2)
            if marker[0].isdigit():
                marker = str(int(marker[:-1]) + 1) + marker[-1]
            box = "[ ] " if m.group(3) else ""
            return NewLine("\n" + m.group(1) + marker + " " + box)
        return NewLine("\n" + ws(before))

    lines = prev_lines + [before]
    masked, _, ends = mask_lines(lines, language)
    lang = LANGUAGES.get(language)

    # dentro un commento a blocchi: continua con " * "
    if lang and lang.block_comment and fam in ("brace",) and ends[-1] == "comment":
        stripped = before.strip()
        w = ws(before)
        if after_text.startswith("*/"):
            return NewLine("\n" + (w if stripped.startswith("*") else w + " "))
        if stripped.startswith("/*"):
            return NewLine("\n" + w + " * ")
        if stripped.startswith("*"):
            return NewLine("\n" + w + "* ")

    if _pair_between(masked[-1], before, after, language):
        inner = compute_indents(lines + [""], len(lines), len(lines), language, style, True, align)[0]
        closer = compute_indents(lines + [after_text], len(lines), len(lines), language, style, True, align)[0]
        return NewLine("\n" + inner + "\n" + closer, len("\n" + closer))

    ind = compute_indents(lines + [after_text], len(lines), len(lines), language, style, True, align)[0]
    return NewLine("\n" + ind)


def electric_candidate(line: str, language: str) -> bool:
    """Controllo veloce: la riga appena digitata merita un riallineamento?"""
    s = line.strip()
    fam = family(language)
    if not s or fam in ("text", "yaml"):
        return False
    if s[0] in CLOSE:
        return True
    if fam == "python":
        return bool(PY_DEDENT_SELF.match(s) and s.endswith(":"))
    if fam == "html":
        return s.startswith("</")
    if fam == "shell":
        return bool(re.fullmatch(r"fi|done|esac|else|elif\b.*then", s))
    return bool(CASE_LABEL.match(s))


def electric_indent(prev_lines: list[str], line: str, language: str, style: IndentStyle,
                    align: bool = True) -> str | None:
    """Nuovo rientro per `line` (che contiene già il carattere appena digitato) o None."""
    if not electric_candidate(line, language):
        return None
    s = line.strip()
    if family(language) == "python" and PY_DEDENT_SELF.match(s):
        return python_dedent_target(prev_lines, line)
    idx = len(prev_lines)
    new = compute_indents(prev_lines + [line], idx, idx, language, style, False, align)
    return new[0] if new and new[0] != ws(line) else None


def python_dedent_target(prev_lines: list[str], line: str) -> str | None:
    """`else:`/`elif:`/`except:`/`finally:` tornano al livello dell'if/try che li apre."""
    cur = len(ws(line).expandtabs(4))
    for p in reversed(prev_lines):
        if not p.strip():
            continue
        if len(ws(p).expandtabs(4)) < cur and PY_HEADER.match(p.strip()):
            target = ws(p)
            return target if target != ws(line) else None
        if len(ws(p).expandtabs(4)) < cur - 0 and not PY_HEADER.match(p.strip()):
            continue
    return None


def reindent_range(lines: list[str], first: int, last: int, language: str, style: IndentStyle,
                   align: bool = True) -> list[str]:
    """Righe riformattate in [first, last]."""
    new = compute_indents(lines, first, last, language, style, False, align)
    out = []
    for i, ind in zip(range(first, last + 1), new):
        text = lines[i]
        out.append(ind + text.lstrip(" \t") if text.strip() else "")
    return out
