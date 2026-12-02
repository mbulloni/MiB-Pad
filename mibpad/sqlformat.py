"""Formattatore SQL (modulo puro, senza Qt).

Tre impaginazioni:
  block    SELECT a riga propria, elenco rientrato sotto; WHERE/ON con AND/OR rientrati
  aligned  il primo elemento resta sulla riga della parola chiave, gli altri si allineano sotto
  river    tutte le parole chiave allineate a destra su un'unica colonna

Gestisce SELECT/INSERT/UPDATE/DELETE, JOIN con ON, sottoquery, CTE (WITH), UNION, CASE, funzioni
con argomenti lunghi, CREATE TABLE con colonne allineate, commenti `--` e `/* */`, stringhe e
identificatori tra apici. Le istruzioni che contengono blocchi procedurali (CREATE PROCEDURE,
BEGIN…END, DECLARE) vengono lasciate com'erano.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# ------------------------------------------------------------------- opzioni


@dataclass
class SqlOptions:
    style: str = "block"          # block | aligned | river
    keyword_case: str = "upper"   # upper | lower | capitalize | keep
    function_case: str = "upper"
    comma: str = "after"          # after | before
    unit: str = "    "
    max_width: int = 100
    blank_lines: int = 1
    align_columns: bool = True


KEYWORDS = frozenset("""
ADD ALL ALTER AND ANY AS ASC BEGIN BETWEEN BY CASCADE CASE CHECK COLUMN COMMIT CONSTRAINT CREATE CROSS
DATABASE DEFAULT DELETE DESC DISTINCT DROP ELSE END ESCAPE EXCEPT EXISTS FALSE FETCH FIRST FOR FOREIGN FROM
FULL GROUP HAVING IF IN INDEX INNER INSERT INTERSECT INTO IS JOIN KEY LAST LEFT LIKE ILIKE LIMIT NATURAL NOT
NULL NULLS OFFSET ON OR ORDER OUTER OVER PARTITION PRIMARY REFERENCES RIGHT ROLLBACK ROWS SELECT SET SOME
TABLE THEN TOP TRUE UNION UNIQUE UPDATE USING VALUES VIEW WHEN WHERE WITH RECURSIVE RETURNING WINDOW
TEMPORARY TEMP UNLOGGED REPLACE IGNORE DUPLICATE ONLY NEXT PERCENT TIES AUTO_INCREMENT UNSIGNED SIGNED
ENGINE CHARSET COLLATE COMMENT TRUNCATE GRANT REVOKE EXPLAIN ANALYZE LOCK SHARE MODE STRAIGHT_JOIN APPLY
RANGE UNBOUNDED PRECEDING FOLLOWING CURRENT ROW WITHIN QUALIFY ROLLUP CUBE GROUPING SETS LATERAL
USE START TRANSACTION WORK SAVEPOINT DESCRIBE SHOW CALL EXEC EXECUTE DECLARE PRINT RENAME TO COLUMN
DO WHILE LOOP REPEAT UNTIL ELSEIF LEAVE ITERATE HANDLER CURSOR CONTINUE EXIT SQLEXCEPTION SQLWARNING
SIGNAL RESIGNAL OPEN FETCH CLOSE PROCEDURE FUNCTION TRIGGER DEFINER DETERMINISTIC FOUND
INT INTEGER BIGINT SMALLINT TINYINT MEDIUMINT DECIMAL NUMERIC FLOAT DOUBLE REAL BOOLEAN BOOL CHAR VARCHAR
TEXT LONGTEXT MEDIUMTEXT TINYTEXT BLOB LONGBLOB DATE DATETIME TIMESTAMP TIME YEAR JSON JSONB UUID SERIAL
BIGSERIAL NVARCHAR NCHAR MONEY BIT VARBINARY BINARY CLOB NUMBER VARCHAR2 NVARCHAR2 INTERVAL ZONE
""".split())

FUNCTIONS = frozenset("""
COUNT SUM AVG MIN MAX COALESCE IFNULL NVL NVL2 NULLIF CAST CONVERT CONCAT CONCAT_WS SUBSTRING SUBSTR LENGTH
LEN CHAR_LENGTH UPPER LOWER TRIM LTRIM RTRIM REPLACE LEFT RIGHT ROUND FLOOR CEIL CEILING ABS MOD POWER SQRT
NOW CURRENT_DATE CURRENT_TIME CURRENT_TIMESTAMP GETDATE SYSDATE DATE_ADD DATE_SUB DATEDIFF DATEADD DATE_FORMAT
EXTRACT YEAR MONTH DAY HOUR MINUTE SECOND ROW_NUMBER RANK DENSE_RANK NTILE LAG LEAD FIRST_VALUE LAST_VALUE
GROUP_CONCAT STRING_AGG LISTAGG ARRAY_AGG JSON_EXTRACT JSON_OBJECT IF IIF ISNULL GREATEST LEAST RAND RANDOM
UUID TO_CHAR TO_DATE TO_NUMBER STR_TO_DATE FORMAT POSITION LOCATE INSTR LPAD RPAD REVERSE REPEAT
""".split())

# frasi che aprono una clausola (le più lunghe prima)
PHRASES = [
    "ON DUPLICATE KEY UPDATE", "INSERT IGNORE INTO", "WITH RECURSIVE", "UNION DISTINCT", "UNION ALL",
    "INTERSECT ALL", "EXCEPT ALL", "FETCH FIRST", "FETCH NEXT", "INSERT INTO", "REPLACE INTO", "DELETE FROM",
    "GROUP BY", "ORDER BY", "FOR UPDATE", "ON CONFLICT", "CROSS APPLY", "OUTER APPLY",
    "SELECT", "FROM", "WHERE", "HAVING", "LIMIT", "OFFSET", "UNION", "INTERSECT", "EXCEPT", "MINUS",
    "VALUES", "UPDATE", "SET", "RETURNING", "WINDOW", "QUALIFY", "WITH", "INSERT", "DELETE", "STRAIGHT_JOIN",
]
JOIN_RE = re.compile(r"^(NATURAL )?((INNER|CROSS|LEFT|RIGHT|FULL)( OUTER)? )?JOIN$")
SETOPS = {"UNION", "UNION ALL", "UNION DISTINCT", "INTERSECT", "INTERSECT ALL", "EXCEPT", "EXCEPT ALL", "MINUS"}
COND_CLAUSES = {"WHERE", "HAVING", "ON", "QUALIFY"}
LIST_CLAUSES = {"SELECT", "FROM", "GROUP BY", "ORDER BY", "SET", "VALUES", "WITH", "WITH RECURSIVE",
                "RETURNING", "WINDOW", "ON DUPLICATE KEY UPDATE"}
VERBATIM_START = {"PROCEDURE", "FUNCTION", "TRIGGER", "PACKAGE", "BEGIN", "DECLARE", "DELIMITER", "EVENT"}
SPACE_BEFORE_PAREN = {"IN", "AND", "OR", "NOT", "AS", "ON", "WHERE", "EXISTS", "ANY", "ALL", "SOME", "VALUES",
                      "USING", "OVER", "SELECT", "FROM", "JOIN", "BETWEEN", "LIKE", "IS", "WHEN", "THEN", "ELSE",
                      "CASE", "UNION", "HAVING", "SET", "WITH", "BY", "DISTINCT", "INTO", "TABLE", "UPDATE",
                      "RETURNING", "PARTITION", "LATERAL", "APPLY", "ESCAPE", "ILIKE"}
UNARY_AFTER = {"SELECT", "WHEN", "THEN", "ELSE", "AND", "OR", "NOT", "IN", "BETWEEN", "WHERE", "ON", "SET",
               "RETURN", "DISTINCT", "HAVING", "BY", "LIMIT", "OFFSET"}

# ------------------------------------------------------------------ tokenizer


@dataclass
class Tok:
    kind: str     # word number string qident op ( ) , ; . lcomment bcomment
    text: str
    start: int = 0
    end: int = 0
    nl: bool = False  # a capo prima di questo token


TOKEN_RE = re.compile(r"""
    (?P<ws>\s+)
  | (?P<lcomment>--[^\n]*|\#(?=\s|$)[^\n]*)
  | (?P<bcomment>/\*.*?\*/)
  | (?P<dstring>\$(?P<dq>\w*)\$.*?\$(?P=dq)\$)
  | (?P<string>[NnEeXxBb]?'(?:[^'\\]|\\.|'')*')
  | (?P<qident>"(?:[^"]|"")*"|`[^`]*`|\[[^\]\n]*\])
  | (?P<number>0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
  | (?P<word>(?::(?!:))?[^\W\d]\w*|[@$#]+\w+|\$\d+|\?)
  | (?P<op><=>|->>|->|=>|<=|>=|<>|!=|\|\||::|:=|<<|>>|&&|\*\*|[=<>+\-*/%&|^~!])
  | (?P<punct>[(),;.])
""", re.X | re.S)


def tokenize(text: str, delim: str = ";") -> list[Tok]:
    """Token del testo. Con un delimitatore diverso da `;` (DELIMITER $$) questo diventa un token «delim»."""
    out: list[Tok] = []
    pos, nl = 0, False
    n = len(text)
    while pos < n:
        if delim != ";" and text.startswith(delim, pos):
            out.append(Tok("delim", delim, pos, pos + len(delim), nl))
            pos, nl = pos + len(delim), False
            continue
        m = TOKEN_RE.match(text, pos)
        if not m:
            out.append(Tok("op", text[pos], pos, pos + 1, nl))   # carattere sconosciuto: lo si lascia stare
            pos, nl = pos + 1, False
            continue
        kind = m.lastgroup
        if kind in ("dq", "dstring"):
            kind = "string"
        raw = m.group()
        if kind == "ws":
            nl = nl or "\n" in raw
        else:
            if kind == "punct":
                kind = raw
            out.append(Tok(kind, raw, m.start(), m.end(), nl))
            nl = False
        pos = m.end()
    return out


# ------------------------------------------------------------------ utilità


def _match(toks: list[Tok], i: int) -> int:
    """Indice della `)` che chiude la `(` in i (o l'ultimo token se manca)."""
    depth = 0
    for j in range(i, len(toks)):
        if toks[j].kind == "(":
            depth += 1
        elif toks[j].kind == ")":
            depth -= 1
            if depth == 0:
                return j
    return len(toks) - 1


def _up(t: Tok) -> str:
    return t.text.upper() if t.kind == "word" else ""


def _is_subquery(inner: list[Tok]) -> bool:
    for t in inner:
        if t.kind in ("lcomment", "bcomment"):
            continue
        return _up(t) in ("SELECT", "WITH", "VALUES") or (t.kind == "(" and _is_subquery(inner[inner.index(t) + 1:]))
    return False


def _split_commas(toks: list[Tok]) -> list[list[Tok]]:
    parts: list[list[Tok]] = [[]]
    depth = 0
    case_depth = 0
    after_comma = False
    for t in toks:
        if after_comma and t.kind in ("lcomment", "bcomment") and not t.nl and len(parts) > 1:
            parts[-2].append(t)
            continue
        after_comma = False
        if t.kind == "(":
            depth += 1
        elif t.kind == ")":
            depth -= 1
        elif t.kind == "word":
            u = t.text.upper()
            case_depth += (u == "CASE") - (u == "END" and case_depth > 0)
        if t.kind == "," and depth == 0 and case_depth == 0:
            parts.append([])
            after_comma = True
        else:
            parts[-1].append(t)
    return [p for p in parts if p] or [[]]


def _has_top_commas(toks: list[Tok]) -> bool:
    depth = 0
    for t in toks:
        depth += (t.kind == "(") - (t.kind == ")")
        if t.kind == "," and depth == 0:
            return True
    return False


def _suffix(lines: list[str], suffix: str) -> list[str]:
    """Aggiunge `suffix` all'ultima riga di codice, prima di un eventuale commento (segnato da \\x00)."""
    lines = list(lines)
    for i in range(len(lines) - 1, -1, -1):
        ln = lines[i]
        if not ln.strip() or ln.lstrip().startswith("\x00"):
            continue
        if "\x00" in ln:
            k = ln.index("\x00")
            ln = ln[:k].rstrip() + suffix + "  " + ln[k:]
        else:
            ln += suffix
        lines[i] = ln
        return lines
    return lines + [suffix]


def _case(word: str, mode: str) -> str:
    if mode == "upper":
        return word.upper()
    if mode == "lower":
        return word.lower()
    if mode == "capitalize":
        return word.capitalize()
    return word


# ------------------------------------------------------------------ rendering


class _Formatter:
    def __init__(self, o: SqlOptions):
        self.o = o
        self.unit = o.unit

    # -- testo dei token ------------------------------------------------

    def text(self, t: Tok, nxt: Tok | None) -> str:
        if t.kind != "word":
            return t.text
        u = t.text.upper()
        if u in FUNCTIONS and nxt is not None and nxt.kind == "(":
            return _case(t.text, self.o.function_case)
        if u in KEYWORDS:
            return _case(t.text, self.o.keyword_case)
        return t.text

    def need_space(self, prev: Tok | None, cur: Tok, nxt: Tok | None, prev2: Tok | None) -> bool:
        if prev is None:
            return False
        pk, ck = prev.kind, cur.kind
        if ck in (",", ";", ")", ".") or pk in ("(", "."):
            return False
        if ck == "(":
            if pk == "word":
                return prev.text.upper() in SPACE_BEFORE_PAREN
            return pk in ("op", ",", "number", "string", ")")
        if (pk == "op" and prev.text == "::") or (ck == "op" and cur.text == "::"):
            return False
        if ck == "op" and cur.text == "*" and self._star(prev, nxt):
            return pk in ("word", ",")
        if pk == "op" and prev.text in ("+", "-") and self._unary(prev, prev2):
            return False
        return True

    @staticmethod
    def _star(prev: Tok | None, nxt: Tok | None) -> bool:
        if prev is None or prev.kind in ("(", ",", "."):
            return True
        if prev.kind == "word" and prev.text.upper() in ("SELECT", "DISTINCT", "ALL"):
            return True
        return nxt is not None and nxt.kind in (")", ",")

    @staticmethod
    def _unary(op: Tok, before: Tok | None) -> bool:
        if before is None or before.kind in ("(", ",", "op"):
            return True
        return before.kind == "word" and before.text.upper() in UNARY_AFTER

    # -- un'espressione/elenco -------------------------------------------

    def render(self, toks: list[Tok], logic: bool = False, paren_space: bool = False,
               plain_case: bool = False) -> list[str]:
        """Righe di testo; la prima senza rientro, le altre relative all'inizio della prima."""
        lines = [""]
        prev: Tok | None = None
        prev2: Tok | None = None
        between = 0
        i, n = 0, len(toks)

        def put(text: str, space: bool) -> None:
            cur = lines[-1]
            lines[-1] = cur + (" " if cur and space else "") + text

        while i < n:
            t = toks[i]
            nxt = toks[i + 1] if i + 1 < n else None
            if t.kind == "lcomment":
                if t.nl and lines[-1].strip():
                    lines.append("")
                lines[-1] = (lines[-1] + "  " if lines[-1] else "") + "\x00" + t.text.rstrip()
                lines.append("")
                prev = prev2 = None
                i += 1
                continue
            if t.kind == "(":
                j = _match(toks, i)
                inner = toks[i + 1:j]
                space = self.need_space(prev, t, nxt, prev2) or (paren_space and prev is not None
                                                                  and prev.kind in ("word", "qident"))
                if _is_subquery(inner):
                    put("(", space)
                    for ln in self.query(inner):
                        lines.append(self.unit + ln if ln else "")
                    lines.append(")")
                else:
                    inl = self.render(inner)
                    if len(inl) == 1:
                        body = inl[0]
                        if len(lines[-1]) + len(body) + 3 > self.o.max_width and _has_top_commas(inner):
                            put("(", space)
                            parts = _split_commas(inner)
                            rendered = [self.render(part) for part in parts]
                            if all(len(r) == 1 for r in rendered):
                                packed, cur = [], ""
                                for k, r in enumerate(rendered):
                                    piece = r[0] + ("," if k < len(rendered) - 1 else "")
                                    if cur and len(self.unit) + len(cur) + 1 + len(piece) > self.o.max_width:
                                        packed.append(cur)
                                        cur = piece
                                    else:
                                        cur = (cur + " " if cur else "") + piece
                                packed.append(cur)
                                lines.extend(self.unit + x for x in packed)
                            else:
                                for k, al in enumerate(rendered):
                                    if k < len(rendered) - 1:
                                        al = _suffix(al, ",")
                                    lines.extend(self.unit + x for x in al)
                            lines.append(")")
                        else:
                            put("(" + body + ")", space)
                    else:
                        put("(", space)
                        lines.extend(self.unit + x if x else "" for x in inl)
                        lines.append(")")
                prev, prev2 = toks[j], prev
                i = j + 1
                continue
            if t.kind == "word" and t.text.upper() == "CASE" and not plain_case:
                j = self._case_end(toks, i)
                cl = self.render_case(toks[i:j + 1])
                put(cl[0], self.need_space(prev, t, nxt, prev2))
                lines.extend(cl[1:])
                prev, prev2 = toks[j], prev
                i = j + 1
                continue
            up = _up(t)
            if logic and up in ("AND", "OR") and not (up == "AND" and between > 0):
                lines.append("")
                put(self.text(t, nxt), False)
                prev, prev2 = t, prev
                i += 1
                continue
            if up == "AND" and between > 0:
                between -= 1
            if up == "BETWEEN":
                between += 1
            put(self.text(t, nxt), self.need_space(prev, t, nxt, prev2))
            prev, prev2 = t, prev
            i += 1
        while len(lines) > 1 and not lines[-1].strip():
            lines.pop()
        return lines

    @staticmethod
    def _case_end(toks: list[Tok], i: int) -> int:
        depth = 0
        for j in range(i, len(toks)):
            u = _up(toks[j])
            if u == "CASE":
                depth += 1
            elif u == "END":
                depth -= 1
                if depth == 0:
                    return j
        return len(toks) - 1

    def render_case(self, toks: list[Tok]) -> list[str]:
        """CASE … END su una riga se corto, altrimenti un WHEN per riga."""
        kw = lambda w: _case(w, self.o.keyword_case)  # noqa: E731
        inner = toks[1:-1] if _up(toks[-1]) == "END" else toks[1:]
        segs: list[tuple[str, list[Tok]]] = [("", [])]
        depth = cdepth = 0
        for t in inner:
            u = _up(t)
            if t.kind == "(":
                depth += 1
            elif t.kind == ")":
                depth -= 1
            if u == "CASE":
                cdepth += 1
            elif u == "END":
                cdepth -= 1
            if depth == 0 and cdepth == 0 and u in ("WHEN", "THEN", "ELSE"):
                segs.append((u, []))
            else:
                segs[-1][1].append(t)
        operand = self.render(segs[0][1])
        parts: list[tuple[str, list[str]]] = [(k, self.render(v)) for k, v in segs[1:]]
        simple = len(operand) == 1 and all(len(v) == 1 for _, v in parts)
        flat = " ".join([kw("CASE")] + ([operand[0]] if operand[0] else []) +
                        [f"{kw(k)} {v[0]}" for k, v in parts] + [kw("END")])
        if simple and len(flat) <= 70 and sum(1 for k, _ in parts if k == "WHEN") <= 1:
            return [flat]
        lines = [kw("CASE") + (" " + operand[0] if operand and operand[0] else "")]
        lines.extend(self.unit + x for x in operand[1:])
        k = 0
        while k < len(parts):
            key, val = parts[k]
            if key == "WHEN" and k + 1 < len(parts) and parts[k + 1][0] == "THEN":
                then = parts[k + 1][1]
                if len(val) == 1 and len(then) == 1:
                    lines.append(f"{self.unit}{kw('WHEN')} {val[0]} {kw('THEN')} {then[0]}")
                else:
                    lines.append(f"{self.unit}{kw('WHEN')} {val[0]}")
                    lines.extend(self.unit * 2 + x for x in val[1:])
                    lines.append(f"{self.unit * 2}{kw('THEN')} {then[0]}")
                    lines.extend(self.unit * 3 + x for x in then[1:])
                k += 2
            else:
                lines.append(f"{self.unit}{kw(key)} {val[0]}")
                lines.extend(self.unit * 2 + x for x in val[1:])
                k += 1
        lines.append(kw("END"))
        return lines

    # -- clausole ---------------------------------------------------------

    def split_clauses(self, toks: list[Tok]) -> tuple[list[Tok], list[tuple[str, list[Tok], str]]]:
        head: list[Tok] = []
        clauses: list[tuple[str, list[Tok], str]] = []
        depth = 0
        i, n = 0, len(toks)
        while i < n:
            t = toks[i]
            if t.kind == "(":
                depth += 1
            elif t.kind == ")":
                depth -= 1
            hit = self._clause_at(toks, i, clauses) if depth == 0 and t.kind == "word" else None
            if hit:
                name, count = hit
                clauses.append((name, [], " ".join(x.text for x in toks[i:i + count])))
                i += count
                continue
            (clauses[-1][1] if clauses else head).append(t)
            i += 1
        return head, clauses

    @staticmethod
    def _clause_at(toks: list[Tok], i: int, clauses: list) -> tuple[str, int] | None:
        words: list[str] = []
        j = i
        while j < len(toks) and toks[j].kind == "word" and len(words) < 5:
            words.append(toks[j].text.upper())
            j += 1
        prev_kind = clauses[-1][0] if clauses else ""
        for k in range(min(len(words), 4), 0, -1):
            phrase = " ".join(words[:k])
            if JOIN_RE.match(phrase) or phrase in ("CROSS APPLY", "OUTER APPLY", "STRAIGHT_JOIN"):
                return phrase, k
        if words and words[0] == "ON" and (prev_kind.endswith("JOIN") or prev_kind.endswith("APPLY")):
            if len(words) >= 3 and words[:3] == ["ON", "DUPLICATE", "KEY"]:
                pass
            else:
                return "ON", 1
        for ph in PHRASES:
            n = ph.count(" ") + 1
            if words[:n] == ph.split():
                if ph in ("WITH", "WITH RECURSIVE") and clauses and prev_kind not in SETOPS and \
                        not prev_kind.startswith("INSERT"):
                    continue
                if ph == "UPDATE" and clauses and prev_kind not in ("FOR UPDATE", "ON DUPLICATE KEY UPDATE") \
                        and prev_kind not in SETOPS:
                    continue
                if ph == "ON CONFLICT" and not clauses:
                    continue
                return ph, n
        return None

    def query(self, toks: list[Tok]) -> list[str]:
        head, clauses = self.split_clauses(toks)
        lines: list[str] = []
        if head and not clauses:
            return self.render(head, paren_space=self._ddl(head))
        if head:
            lines.extend(self.render(head, paren_space=self._ddl(head)))
        disp = [self._kw_text(name, orig) for name, _, orig in clauses]
        width = max((len(d) for d in disp), default=0)
        for (name, ctoks, _), kw in zip(clauses, disp):
            lines.extend(self._emit(name, kw, ctoks, width))
        return lines

    @staticmethod
    def _ddl(head: list[Tok]) -> bool:
        """CREATE/ALTER vogliono lo spazio prima della parentesi (`ON t (a)`); DECLARE, CALL, SET no."""
        first = next((t for t in head if t.kind == "word"), None)
        return first is not None and first.text.upper() in ("CREATE", "ALTER")

    def _kw_text(self, name: str, orig: str) -> str:
        if self.o.keyword_case == "keep":
            return orig
        return " ".join(_case(w, self.o.keyword_case) for w in name.split())

    def _emit(self, name: str, kw: str, ctoks: list[Tok], width: int) -> list[str]:
        is_join = bool(JOIN_RE.match(name)) or name in ("CROSS APPLY", "OUTER APPLY", "STRAIGHT_JOIN")
        # modificatori di SELECT (DISTINCT, ALL, TOP n) accanto alla parola chiave, tranne in river
        if name == "SELECT" and self.o.style != "river":
            k = 0
            while k < len(ctoks):
                u = _up(ctoks[k])
                if u in ("DISTINCT", "ALL", "DISTINCTROW"):
                    k += 1
                elif u == "TOP":
                    k += 1
                    if k < len(ctoks) and ctoks[k].kind == "(":
                        k = _match(ctoks, k) + 1
                    else:
                        k += 1
                    if k < len(ctoks) and _up(ctoks[k]) == "PERCENT":
                        k += 1
                else:
                    break
            if k:
                kw = kw + " " + self.render(ctoks[:k])[0]
                ctoks = ctoks[k:]
        if name in SETOPS or (not ctoks and name != "SELECT"):
            pad = " " * max(0, width - len(kw)) if self.o.style == "river" else ""
            return [pad + kw]
        if name in COND_CLAUSES:
            return self._place(kw, [self.render(ctoks, logic=True)], "cond", width, name)
        if name in LIST_CLAUSES:
            return self._place(kw, [self.render(p) for p in _split_commas(ctoks)], "list", width, name)
        paren_space = name.startswith("INSERT") or name.startswith("REPLACE")
        return self._place(kw, [self.render(ctoks, paren_space=paren_space)], "single", width, name)

    def _place(self, kw: str, items: list[list[str]], kind: str, width: int, name: str) -> list[str]:
        o, unit, style = self.o, self.unit, self.o.style

        def logic(line: str) -> str | None:
            m = re.match(r"(AND|OR)\b", line, re.I)
            return m.group(1) if m else None

        if name == "ON" and style in ("block", "aligned"):
            base, pad_kw = unit, ""
        elif style == "river":
            base, pad_kw = "", " " * max(0, width - len(kw))
        else:
            base, pad_kw = "", ""
        col = (width if style == "river" else len(kw)) + 1
        out: list[str] = []

        if kind == "cond":
            lines = items[0]
            out.append(base + pad_kw + kw + (" " + lines[0] if lines and lines[0] else ""))
            cur_pre = base + " " * col if style != "block" else base + unit
            for ln in lines[1:]:
                op = logic(ln)
                if op:
                    if style == "block":
                        cur_pre = base if name == "ON" else base + unit
                    else:
                        cur_pre = base + " " * max(0, (width if style == "river" else len(kw)) - len(op))
                out.append(cur_pre + ln if ln else "")
            return out

        n = len(items)
        before = o.comma == "before"
        if not before:
            items = [_suffix(it, ",") if k < n - 1 else it for k, it in enumerate(items)]
        if style == "block" and n > 1:
            out.append(base + kw)
            for k, it in enumerate(items):
                for m, ln in enumerate(it):
                    lead = (", " if (k > 0 and m == 0) else "  ") if before else ""
                    out.append(base + unit + lead + ln if ln else "")
            return out

        cont = (base + " " * col) if style != "block" else base
        for k, it in enumerate(items):
            for m, ln in enumerate(it):
                text = ln
                if k == 0 and m == 0:
                    out.append(base + pad_kw + kw + (" " + text if text else ""))
                elif m == 0 and before and len(cont) >= 2:
                    out.append(cont[:-2] + ", " + text)
                else:
                    out.append(cont + text if text else "")
        return out

    def alter_table(self, toks: list[Tok]) -> list[str] | None:
        """ALTER TABLE nome  →  una modifica per riga."""
        words = [_up(t) for t in toks[:3]]
        if words[:2] != ["ALTER", "TABLE"]:
            return None
        actions = {"ADD", "DROP", "MODIFY", "CHANGE", "ALTER", "RENAME", "ENGINE", "CONVERT", "ALGORITHM", "LOCK",
                   "AUTO_INCREMENT", "COMMENT", "CHARSET", "COLLATE", "DISABLE", "ENABLE", "ATTACH", "DETACH",
                   "OWNER", "SET", "WITH", "ADD"}
        depth = 0
        start = None
        for k in range(2, len(toks)):
            t = toks[k]
            depth += (t.kind == "(") - (t.kind == ")")
            if depth == 0 and t.kind == "word" and _up(t) in actions and k > 2:
                start = k
                break
        if start is None:
            return None
        parts = _split_commas(toks[start:])
        if len(parts) < 2 and len(self.render(toks)[0]) <= self.o.max_width:
            return None
        head = self.render(toks[:start])
        lines = [head[0]]
        index_words = {"KEY", "INDEX", "CONSTRAINT", "FOREIGN", "REFERENCES", "UNIQUE", "PRIMARY", "CHECK"}
        for k, part in enumerate(parts):
            al = self.render(part, paren_space=any(_up(t) in index_words for t in part[:8]))
            if k < len(parts) - 1:
                al = _suffix(al, ",")
            lines.extend(self.unit + x for x in al)
        return lines

    # -- CREATE TABLE -----------------------------------------------------

    def create_table(self, toks: list[Tok]) -> list[str] | None:
        words = []
        p = -1
        for i, t in enumerate(toks):
            if t.kind == "(":
                p = i
                break
            if t.kind == "word":
                words.append(t.text.upper())
        if p < 0 or "TABLE" not in words or words[0] != "CREATE" or "AS" in words:
            return None
        q = _match(toks, p)
        header = self.render(toks[:p], paren_space=True)
        if len(header) != 1:
            return None
        raw_cols = _split_commas(toks[p + 1:q])
        tail = self.render(toks[q + 1:]) if q + 1 < len(toks) else []
        tail = [re.sub(r"\b(ENGINE|CHARSET|AUTO_INCREMENT|ROW_FORMAT|COLLATE)\s*=\s*", r"\1=", x, flags=re.I)
                for x in tail]
        pad = 0
        names: list[str | None] = []
        cols: list[list[str]] = []
        skip = {"PRIMARY", "FOREIGN", "UNIQUE", "CONSTRAINT", "KEY", "INDEX", "CHECK", "FULLTEXT", "SPATIAL",
                "EXCLUDE", "LIKE"}
        for parts in raw_cols:
            first = parts[0] if parts else None
            is_col = first is not None and first.kind in ("word", "qident") and _up(first) not in skip
            c = self.render(parts, paren_space=not is_col)
            cols.append(c)
            if is_col and len(c) == 1:
                names.append(first.text)
                pad = max(pad, len(first.text))
            else:
                names.append(None)
        lines = [header[0] + " ("]
        before = self.o.comma == "before"
        for k, (c, nm) in enumerate(zip(cols, names)):
            text = c[0]
            if self.o.align_columns and nm is not None and text.startswith(nm):
                text = nm.ljust(pad) + text[len(nm):]
            last = k == len(cols) - 1
            if before:
                lines.append(self.unit + (", " if k > 0 else "  ") + text)
            else:
                lines.append(self.unit + text + ("," if not last else ""))
            lines.extend(self.unit + extra for extra in c[1:])
        lines.append(")" + (" " + tail[0] if tail else ""))
        lines.extend(tail[1:])
        return lines


# --------------------------------------------------------------- istruzioni

PROC_KINDS = {"PROCEDURE", "FUNCTION", "TRIGGER", "PACKAGE", "EVENT"}
NOT_PROC = {"TABLE", "VIEW", "INDEX", "DATABASE", "SCHEMA", "SEQUENCE", "TYPE", "USER", "ROLE"}
TRANSACTION_WORDS = {"TRANSACTION", "TRAN", "WORK", "DEFERRED", "IMMEDIATE", "EXCLUSIVE", "ISOLATION"}


PROC_KINDS = {"PROCEDURE", "FUNCTION", "TRIGGER", "PACKAGE", "EVENT"}
NOT_PROC = {"TABLE", "VIEW", "INDEX", "DATABASE", "SCHEMA", "SEQUENCE", "TYPE", "USER", "ROLE"}
TRANSACTION_WORDS = {"TRANSACTION", "TRAN", "WORK", "DEFERRED", "IMMEDIATE", "EXCLUSIVE", "ISOLATION"}


def _starts_block(toks: list[Tok], k: int) -> bool:
    """Il primo token di codice (indice k) apre un blocco procedurale?"""
    words = [_up(t) for t in toks[k:k + 12] if t.kind == "word"]
    if not words:
        return False
    if words[0] == "CREATE":
        for w in words[1:8]:
            if w in NOT_PROC:
                return False
            if w in PROC_KINDS:
                return True
        return False
    if words[0] == "BEGIN":
        nxt = toks[k + 1] if k + 1 < len(toks) else None
        return nxt is not None and nxt.kind != ";" and _up(nxt) not in TRANSACTION_WORDS
    return False


@dataclass
class _Stmt:
    toks: list[Tok]
    semi: Tok | None = None       # il terminatore (`;` o il DELIMITER personalizzato)
    verbatim: bool = False        # blocco procedurale
    go: bool = False              # separatore di batch T-SQL (riga con solo GO)


# parole che aprono una nuova istruzione quando stanno all'inizio di una riga
BOUNDARY = {"SELECT", "INSERT", "UPDATE", "DELETE", "DROP", "TRUNCATE", "ALTER", "CREATE", "USE", "GRANT",
            "REVOKE", "EXEC", "EXECUTE", "COMMIT", "ROLLBACK", "DECLARE", "SET", "WITH", "MERGE", "REPLACE",
            "CALL", "START", "SAVEPOINT", "RENAME", "SHOW", "DESCRIBE", "EXPLAIN", "PRINT", "BEGIN"}
# se la parola precedente è una di queste l'istruzione non può essere finita
DANGLING = {"UNION", "ALL", "INTERSECT", "EXCEPT", "MINUS", "AS", "INTO", "AND", "OR", "NOT", "IN", "EXISTS",
            "ANY", "SOME", "ON", "USING", "WHERE", "HAVING", "BY", "THEN", "ELSE", "WHEN", "FROM", "JOIN",
            "SELECT", "DISTINCT", "SET", "VALUES", "LIKE", "BETWEEN", "IS", "CASE", "FOR", "OVER", "WITH",
            "TABLE", "VIEW", "INDEX", "IF", "LEFT", "RIGHT", "INNER", "OUTER", "CROSS", "FULL", "NATURAL", "TOP",
            "LIMIT", "OFFSET", "ORDER", "GROUP", "DEFAULT", "KEY", "REFERENCES", "CONSTRAINT", "ADD", "COLUMN",
            "TO", "RETURNS", "RETURN", "BEGIN", "DO", "WHILE", "LOOP", "REPEAT", "UPDATE", "DELETE", "INSERT",
            "REPLACE", "EXEC", "EXECUTE", "EXPLAIN", "ANALYZE", "DECLARE", "DESC", "ASC", "TEMPORARY", "TEMP"}
COMMENTS = ("lcomment", "bcomment")


def _complete_before(prev: Tok | None) -> bool:
    """La riga precedente può aver chiuso un'istruzione?"""
    if prev is None:
        return False
    if prev.kind in ("(", ",", "op", "."):
        return False
    if prev.kind == "word":
        return prev.text.upper() not in DANGLING
    return True


def _split_statements(toks: list[Tok], custom: bool = False) -> list[_Stmt]:
    """Divide in istruzioni al terminatore e, con `;`, anche a inizio riga di una nuova istruzione.

    Non spezza i corpi di procedure/funzioni/trigger e riconosce il separatore `GO` di T-SQL.
    `custom`: il terminatore è un DELIMITER personalizzato, i `;` fanno parte del corpo.
    """
    out: list[_Stmt] = []
    cur: list[Tok] = []
    depth = block = 0
    proc = proc_done = seen_block = False
    verb = ""
    seen_main = False
    prev: Tok | None = None
    i, n = 0, len(toks)

    def flush(semi: Tok | None = None) -> None:
        nonlocal cur, proc, proc_done, seen_block, depth, block, verb, seen_main, prev
        if cur or semi is not None:
            out.append(_Stmt(cur, semi, verbatim=proc))
        cur, proc, proc_done, seen_block, depth, block, verb, seen_main, prev = [], False, False, False, 0, 0, "", False, None

    while i < n:
        t = toks[i]
        nxt = toks[i + 1] if i + 1 < n else None
        code_started = any(x.kind not in COMMENTS for x in cur)
        up = _up(t)

        if t.kind == "delim":
            flush(t)
            i += 1
            continue

        # separatore di batch T-SQL: una riga con solo GO
        if up == "GO" and t.nl and (nxt is None or nxt.nl) and depth <= 0 and block <= 0:
            flush()
            out.append(_Stmt([t], verbatim=True, go=True))
            i += 1
            continue

        # inizio di una nuova istruzione senza `;` davanti
        if not custom and code_started and t.kind == "word" and t.nl and depth <= 0 and up in BOUNDARY:
            ends_here = False
            if proc:
                ends_here = proc_done and block <= 0 and up != "BEGIN"
            elif _complete_before(prev):
                ends_here = True
                if verb == "WITH" and not seen_main and up in ("SELECT", "INSERT", "UPDATE", "DELETE", "MERGE"):
                    ends_here = False
                    seen_main = True
                elif verb in ("INSERT", "REPLACE") and not seen_main and up in ("SELECT", "WITH", "VALUES"):
                    ends_here = False
                    seen_main = True
                elif up == "SET" and verb in ("UPDATE", "INSERT", "REPLACE"):
                    ends_here = False
                elif up == "WITH" and nxt is not None and nxt.kind == "(":
                    ends_here = False
            if ends_here:
                flush()
                code_started = False

        if not code_started and t.kind == "word":
            proc = _starts_block(toks, i)
            verb = up
            seen_main = False
            depth = block = 0
            proc_done = seen_block = False

        if t.kind == "(":
            depth += 1
        elif t.kind == ")":
            depth -= 1
        elif proc and t.kind == "word":
            nxt_up = _up(toks[i + 1]) if i + 1 < n else ""
            if up in ("BEGIN", "CASE"):
                block += 1
                seen_block = seen_block or up == "BEGIN"
            elif up == "END":
                if nxt_up in ("IF", "LOOP", "WHILE", "REPEAT", "FOR"):
                    pass
                elif nxt_up == "CASE":
                    block -= 1
                    cur.append(t)
                    cur.append(toks[i + 1])
                    prev = toks[i + 1]
                    i += 2
                    proc_done = seen_block and block <= 0
                    continue
                else:
                    block -= 1
                    proc_done = seen_block and block <= 0
        if t.kind == ";" and depth <= 0 and block <= 0 and not custom:
            flush(t)
        else:
            cur.append(t)
            if t.kind not in COMMENTS:
                prev = t
        i += 1
    if cur:
        out.append(_Stmt(cur, None, verbatim=proc))
    return out


# ----------------------------------------------- corpo di procedure, funzioni, trigger


@dataclass
class _Item:
    kind: str                 # stmt | open | mid | arm | close | comment | raw
    toks: list[Tok] = field(default_factory=list)
    term: str = ""            # `;` che chiude la riga
    prefix: str = ""          # etichetta (`ciclo:`)
    trailing: list[Tok] = field(default_factory=list)
    raw: list[str] = field(default_factory=list)
    start: int = 0
    end: int = 0


def _find_kw(toks: list[Tok], i: int, word: str) -> int:
    """Indice della parola `word` al livello principale (fuori da parentesi e CASE), o -1."""
    depth = case = 0
    for j in range(i, len(toks)):
        t = toks[j]
        if t.kind == "(":
            depth += 1
        elif t.kind == ")":
            depth -= 1
        elif t.kind == "word" and depth == 0:
            u = t.text.upper()
            if u == "CASE":
                case += 1
            elif u == "END" and case > 0:
                case -= 1
            elif u == word and case == 0:
                return j
    return -1


def _collect_statement(toks: list[Tok], i: int) -> tuple[int, bool]:
    """Fine (esclusa) dell'istruzione che inizia in i, e se ha trovato il `;` (non incluso)."""
    depth = case = 0
    declare = _up(toks[i]) == "DECLARE"
    for j in range(i, len(toks)):
        t = toks[j]
        if t.kind == "(":
            depth += 1
        elif t.kind == ")":
            depth -= 1
        elif t.kind == ";" and depth <= 0 and case <= 0:
            return j, True
        elif t.kind == "word" and depth <= 0:
            u = t.text.upper()
            if u == "CASE":
                case += 1
            elif u == "END":
                if case > 0:
                    case -= 1
                else:
                    return j, False       # ultima istruzione senza `;`
            elif u == "BEGIN" and declare and case == 0:
                return j + 1, False       # DECLARE … HANDLER FOR … BEGIN
    return len(toks), False


def _parse_body(toks: list[Tok]) -> list[_Item] | None:
    """Spezza `BEGIN … END` in righe logiche. None se la struttura non è quella attesa."""
    items: list[_Item] = []
    stack: list[str] = []
    label = ""
    i, n = 0, len(toks)

    def add(kind: str, seg: list[Tok], **kw) -> _Item:
        it = _Item(kind, seg, start=seg[0].start, end=seg[-1].end, **kw)
        items.append(it)
        return it

    while i < n:
        t = toks[i]
        if t.kind in COMMENTS:
            if not t.nl and items and items[-1].kind != "comment":
                items[-1].trailing.append(t)
                items[-1].end = t.end
            else:
                add("comment", [t])
            i += 1
            continue
        if t.kind == ";":
            if items and not items[-1].term:
                items[-1].term = ";"
                items[-1].end = t.end
            i += 1
            continue
        if t.kind != "word":
            j, semi = _collect_statement(toks, i)
            seg = toks[i:j]
            if not seg:
                return None
            add("stmt", seg, term=";" if semi else "")
            i = j + 1 if semi else j
            continue
        u = t.text.upper()
        nxt = toks[i + 1] if i + 1 < n else None
        if nxt is not None and nxt.kind == "op" and nxt.text == ":" and u not in BOUNDARY and \
                i + 2 < n and _up(toks[i + 2]) in ("BEGIN", "WHILE", "LOOP", "REPEAT"):
            label = t.text + ":"
            i += 2
            continue
        if u == "IF":
            j = _find_kw(toks, i, "THEN")
            if j < 0:
                return None
            add("open", toks[i:j + 1], prefix=label)
            stack.append("if")
            i = j + 1
        elif u == "ELSEIF":
            j = _find_kw(toks, i, "THEN")
            if j < 0 or not stack or stack[-1] != "if":
                return None
            add("mid", toks[i:j + 1])
            i = j + 1
        elif u == "ELSE":
            if not stack:
                return None
            add("arm" if stack[-1] == "case" else "mid", [t])
            i += 1
        elif u == "WHEN" and stack and stack[-1] == "case":
            j = _find_kw(toks, i, "THEN")
            if j < 0:
                return None
            add("arm", toks[i:j + 1])
            i = j + 1
        elif u == "WHILE":
            j = _find_kw(toks, i, "DO")
            if j < 0:
                return None
            add("open", toks[i:j + 1], prefix=label)
            stack.append("while")
            i = j + 1
        elif u in ("LOOP", "REPEAT"):
            add("open", [t], prefix=label)
            stack.append(u.lower())
            i += 1
        elif u == "UNTIL":
            j = _find_kw(toks, i, "END")
            if j < 0 or not stack or stack[-1] != "repeat":
                return None
            add("mid", toks[i:j])
            i = j
        elif u == "BEGIN":
            add("open", [t], prefix=label)
            stack.append("begin")
            i += 1
        elif u == "CASE":
            j = _find_kw(toks, i + 1, "WHEN")
            if j < 0:
                return None
            add("open", toks[i:j], prefix=label)
            stack.append("case")
            i = j
        elif u == "END":
            what = _up(nxt) if nxt is not None else ""
            kind = {"IF": "if", "WHILE": "while", "LOOP": "loop", "REPEAT": "repeat", "CASE": "case"}.get(what)
            if kind is None:
                kind, seg = "begin", [t]
                i += 1
            else:
                seg = [t, nxt]
                i += 2
            if i < n and toks[i].kind == "word" and _up(toks[i]) not in BOUNDARY and kind != "begin" \
                    and not toks[i].nl:
                seg.append(toks[i])        # END WHILE etichetta
                i += 1
            if not stack or stack.pop() != kind:
                return None
            add("close", seg)
            if not stack:
                if i < n and toks[i].kind == ";":
                    items[-1].term = ";"
                    items[-1].end = toks[i].end
                    i += 1
                break
        else:
            j, semi = _collect_statement(toks, i)
            seg = toks[i:j]
            if not seg:
                return None
            if _up(seg[0]) == "DECLARE" and _up(seg[-1]) == "BEGIN" and not semi:
                add("open", seg)
                stack.append("begin")
                i = j
                continue
            add("stmt", seg, term=";" if semi else "")
            i = j + 1 if semi else j
        label = ""
        if i > 0 and toks[i - 1].kind == ";":
            pass
    if stack:
        return None
    return items


def _shift_comment(text: str, indent: str, orig_col: int) -> list[str]:
    """Righe di un commento spostato: la prima va a `indent`, le altre seguono lo stesso scarto."""
    delta = len(indent) - orig_col
    lines = text.split("\n")
    out = [indent + lines[0]]
    for ln in lines[1:]:
        if delta > 0:
            out.append(" " * delta + ln if ln.strip() else ln)
        else:
            k = 0
            while k < -delta and k < len(ln) and ln[k] in " \t":
                k += 1
            out.append(ln[k:])
    return out


def format_proc(st: _Stmt, src: str, f: "_Formatter", report: "FormatResult") -> list[str] | None:
    """Corpo di una procedura/funzione/trigger: ogni istruzione formattata, blocchi rientrati."""
    toks = st.toks
    k = 0
    while k < len(toks) and toks[k].kind in COMMENTS:
        k += 1
    if k >= len(toks):
        return None
    depth = 0
    h = None
    for j in range(k, len(toks)):
        t = toks[j]
        depth += (t.kind == "(") - (t.kind == ")")
        if depth == 0 and t.kind == "word" and t.text.upper() == "BEGIN":
            h = j
            break
    if h is None or h == k:
        return None
    body = _parse_body(toks[h:])
    if body is None:
        return None
    head = _Item("raw", toks[:h], start=toks[0].start, end=toks[h - 1].end)
    header = src[toks[k].start:toks[h - 1].end]
    if f.o.keyword_case != "keep":
        header = change_keyword_case(header, f.o.keyword_case, f.o.function_case)
    head.raw = [ln.rstrip() for ln in header.split("\n")]
    pre = [_Item("comment", [t], start=t.start, end=t.end) for t in toks[:k]]
    items = pre + [head] + body

    unit = f.unit
    lines: list[str] = []
    depth = 0
    arms: list[bool] = []   # per ogni CASE aperto: un ramo WHEN/ELSE è aperto?
    prev_end: int | None = None
    for it in items:
        if prev_end is not None and src.count("\n", prev_end, it.start) >= 2 and lines and lines[-1] != "":
            lines.append("")
        prev_end = it.end
        if it.kind == "open" and it.toks and _up(it.toks[0]) == "CASE":
            ind = unit * depth
            first = it
        if it.kind == "close":
            if it.toks and len(it.toks) > 1 and _up(it.toks[1]) == "CASE":
                if arms and arms.pop():
                    depth -= 1
            depth = max(0, depth - 1)
            level = depth
        elif it.kind == "mid":
            level = max(0, depth - 1)
        elif it.kind == "arm":
            if arms and arms[-1]:
                depth -= 1
            level = depth
        else:
            level = depth
        ind = unit * level

        if it.kind == "raw":
            lines.extend(it.raw)
            continue
        if it.kind == "comment":
            t = it.toks[0]
            col = t.start - (src.rfind("\n", 0, t.start) + 1)
            lines.extend(_shift_comment(t.text.rstrip(), ind, col))
            continue
        if it.kind == "stmt":
            made = f.create_table(it.toks) or f.alter_table(it.toks) or f.query(it.toks)
            report.inside += 1
            if _up(it.toks[0]) == "DECLARE" and len(made) > 1:
                made = [made[0]] + [unit + x if x else x for x in made[1:]]   # cursore: la SELECT sotto
        else:
            # CASE / END CASE come istruzioni non sono espressioni: niente impaginazione di CASE…END
            made = f.render(it.toks, plain_case=it.kind in ("open", "close", "arm") and
                            _up(it.toks[0]) in ("CASE", "END"))
            if it.prefix:
                made[0] = it.prefix + " " + made[0]
        if it.term:
            made = _suffix(made, it.term)
        made = [x.replace("\x00", "") for x in made]
        if it.trailing:
            made[-1] += "".join("  " + c.text.rstrip() if c.kind == "lcomment" else " " + c.text for c in it.trailing)
        lines.extend(ind + x if x else x for x in made)
        if it.kind == "open":
            depth += 1
            if _up(it.toks[0]) == "CASE":
                arms.append(False)
        elif it.kind == "arm":
            depth += 1
            if arms:
                arms[-1] = True
    return lines


@dataclass
class FormatResult:
    text: str
    formatted: int = 0   # istruzioni formattate (le procedure contano una volta, più quelle del corpo in `inside`)
    inside: int = 0      # istruzioni formattate dentro corpi di procedure/funzioni/trigger
    verbatim: int = 0    # blocchi lasciati com'erano (struttura non riconosciuta)
    failed: int = 0      # istruzioni lasciate com'erano per un errore del formattatore


def _delim_re(delim: str) -> re.Pattern:
    """Direttiva `DELIMITER x`: a inizio riga oppure subito dopo il terminatore corrente (`END$$ DELIMITER ;`)."""
    return re.compile(rf"(?:^|(?<={re.escape(delim)}))[ \t]*DELIMITER(?:[ \t]+|(?=[^\w\s]))(\S+)[ \t]*$",
                      re.I | re.M)


def _segments(text: str) -> list[tuple[str, str, str]]:
    """Divide il testo alle direttive `DELIMITER x`: [(tipo, testo, delimitatore)]."""
    segs: list[tuple[str, str, str]] = []
    pos, delim = 0, ";"
    while True:
        m = _delim_re(delim).search(text, pos)
        if not m:
            break
        if m.start() > pos:
            segs.append(("code", text[pos:m.start()], delim))
        delim = m.group(1)
        segs.append(("directive", f"DELIMITER {delim}", delim))
        pos = m.end()
    if pos < len(text):
        segs.append(("code", text[pos:], delim))
    return segs


def _format_segment(seg: str, delim: str, f: "_Formatter", res: FormatResult) -> list[str]:
    custom = delim != ";"
    toks = tokenize(seg, delim)
    chunks: list[str] = []
    for st in _split_statements(toks, custom):
        if not st.toks and st.semi is None:
            continue
        if st.go:
            if chunks:
                chunks[-1] += "\n" + st.toks[0].text
            else:
                chunks.append(st.toks[0].text)
            continue
        last = st.toks[-1].end if st.toks else 0
        end = st.semi.end if st.semi else last
        term = ""
        if st.semi is not None:
            term = st.semi.text
            if custom and st.semi.start != last:
                term = " " + term
        start = st.toks[0].start if st.toks else st.semi.start
        try:
            if st.verbatim:
                lines = format_proc(st, seg, f, res)
                if lines is None:
                    chunks.append(seg[start:end])
                    res.verbatim += 1
                    continue
                lines[-1] += term
                chunks.append("\n".join(lines))
                res.formatted += 1
                continue
            lead: list[str] = []
            body = list(st.toks)
            while body and body[0].kind in COMMENTS:
                lead.append(body[0].text.rstrip())
                body.pop(0)
            lines = list(lead)
            if body:
                lines.extend(f.create_table(body) or f.alter_table(body) or f.query(body))
            if term and lines:
                lines = _suffix(lines, term)
            chunks.append("\n".join(lines).replace("\x00", ""))
            res.formatted += 1 if body else 0
        except Exception:  # un costrutto imprevisto: l'istruzione resta com'era
            chunks.append(seg[start:end])
            res.failed += 1
    return chunks


def format_sql_ex(text: str, opts: SqlOptions | None = None) -> FormatResult:
    """Formatta uno o più comandi SQL; un'istruzione che dà errore non blocca le altre."""
    o = opts or SqlOptions()
    f = _Formatter(o)
    res = FormatResult(text)
    if not text.strip():
        return res
    parts: list[tuple[str, bool]] = []
    for kind, seg, delim in _segments(text):
        if kind == "directive":
            parts.append((seg, True))
        else:
            parts.extend((c, False) for c in _format_segment(seg, delim, f, res))
    sep = "\n" * (o.blank_lines + 1)
    out = ""
    for k, (chunk, directive) in enumerate(parts):
        if k:
            out += "\n" if (directive or parts[k - 1][1]) else sep
        out += chunk
    res.text = out + ("\n" if text.endswith("\n") and not out.endswith("\n") else "")
    return res


def format_sql(text: str, opts: SqlOptions | None = None) -> str:
    """Formatta uno o più comandi SQL separati da `;` (o da inizio riga)."""
    return format_sql_ex(text, opts).text


def _compact_stmt(st: _Stmt, f: "_Formatter", delim: str) -> str:
    """Un'istruzione su una sola riga; i commenti `--` diventano `/* */` (altrimenti coprirebbero il resto)."""
    parts: list[str] = []
    prev = prev2 = None
    toks = st.toks
    for i, t in enumerate(toks):
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        txt = f.text(t, nxt)
        if t.kind == "lcomment":
            txt = "/* " + t.text.lstrip("-# ").rstrip().replace("*/", "* /") + " */"
        elif t.kind == "bcomment":
            txt = re.sub(r"\s+", " ", t.text)
        if parts and (f.need_space(prev, t, nxt, prev2) or t.kind in COMMENTS):
            parts.append(" ")
        elif parts and t.kind == "(" and prev is not None and prev.kind == "word" and \
                prev.text.upper() in SPACE_BEFORE_PAREN:
            parts.append(" ")
        parts.append(txt)
        prev, prev2 = t, prev
    if st.semi is not None:
        parts.append(st.semi.text)
    return "".join(parts)


def compact_sql(text: str, opts: SqlOptions | None = None) -> str:
    """Ogni istruzione su una riga sola (una riga per istruzione)."""
    o = opts or SqlOptions()
    f = _Formatter(o)
    out: list[str] = []
    for kind, seg, delim in _segments(text):
        if kind == "directive":
            out.append(seg)
            continue
        for st in _split_statements(tokenize(seg, delim), delim != ";"):
            if st.go:
                out.append(st.toks[0].text)
            elif st.toks or st.semi is not None:
                out.append(_compact_stmt(st, f, delim))
    res = "\n".join(out)
    return res + ("\n" if text.endswith("\n") and not res.endswith("\n") else "")


def is_compact(text: str) -> bool:
    """Ogni istruzione sta già su una sola riga?"""
    seen = False
    for kind, seg, delim in _segments(text):
        if kind != "code":
            continue
        for st in _split_statements(tokenize(seg, delim), delim != ";"):
            if not st.toks:
                continue
            seen = True
            end = st.semi.end if st.semi else st.toks[-1].end
            if "\n" in seg[st.toks[0].start:end]:
                return False
    return seen


def change_keyword_case(text: str, mode: str, function_mode: str | None = None) -> str:
    """Cambia solo maiuscole/minuscole di parole chiave e funzioni, senza toccare l'impaginazione."""
    toks = tokenize(text)
    out: list[str] = []
    pos = 0
    for i, t in enumerate(toks):
        out.append(text[pos:t.start])
        pos = t.end
        if t.kind != "word":
            out.append(t.text)
            continue
        u = t.text.upper()
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        if u in FUNCTIONS and nxt is not None and nxt.kind == "(":
            out.append(_case(t.text, function_mode or mode))
        elif u in KEYWORDS:
            out.append(_case(t.text, mode))
        else:
            out.append(t.text)
    out.append(text[pos:])
    return "".join(out)


def statement_range(text: str, offset: int) -> tuple[int, int]:
    """Intervallo (inizio, fine) dell'istruzione che contiene `offset` (terminatore compreso)."""
    base = 0
    for kind, seg, delim in _segments(text):
        # i segmenti sono sottostringhe consecutive tranne le direttive DELIMITER, che si saltano
        idx = text.find(seg, base)
        if idx < 0:
            continue
        end_seg = idx + len(seg)
        if kind == "code" and idx <= offset <= end_seg:
            custom = delim != ";"
            stmts = _split_statements(tokenize(seg, delim), custom)
            start = 0
            for st in stmts:
                last = st.semi.end if st.semi else (st.toks[-1].end if st.toks else start)
                if offset - idx < last or st is stmts[-1]:
                    return idx + start, idx + (len(seg) if st.semi is None else last)
                start = last
            return idx, end_seg
        base = end_seg
    return 0, len(text)
