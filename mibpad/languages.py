"""Definizione dei linguaggi: estensioni, token per l'evidenziazione, commenti."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Language:
    name: str
    extensions: tuple[str, ...]
    keywords: tuple[str, ...] = ()
    line_comment: str | None = None
    block_comment: tuple[str, str] | None = None
    strings: tuple[str, ...] = ('"', "'")
    types: tuple[str, ...] = ()
    case_insensitive: bool = False
    extra: dict = field(default_factory=dict)


_C_KW = ("if else for while do switch case break continue return goto default sizeof typedef struct "
         "union enum static const extern volatile new delete class public private protected virtual "
         "namespace using template try catch throw this nullptr true false").split()
_C_TYPES = "int long short char float double void bool unsigned signed size_t auto string".split()

LANGUAGES: dict[str, Language] = {
    "text": Language("text", (".txt", ".log")),
    "python": Language(
        "python", (".py", ".pyw"),
        keywords=tuple("and as assert async await break class continue def del elif else except finally for "
                       "from global if import in is lambda nonlocal not or pass raise return try while with "
                       "yield None True False self".split()),
        line_comment="#", types=("int", "str", "float", "list", "dict", "set", "tuple", "bool", "bytes"),
    ),
    "javascript": Language(
        "javascript", (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx"),
        keywords=tuple("async await break case catch class const continue debugger default delete do else "
                       "export extends finally for function if import in instanceof let new of return super "
                       "switch this throw try typeof var void while with yield null undefined true false "
                       "interface type enum implements".split()),
        line_comment="//", block_comment=("/*", "*/"), strings=('"', "'", "`"),
    ),
    "c": Language("c", (".c", ".h", ".cpp", ".hpp", ".cc", ".cs", ".java", ".go", ".rs"),
                  keywords=tuple(_C_KW), line_comment="//", block_comment=("/*", "*/"), types=tuple(_C_TYPES)),
    "php": Language(
        "php", (".php", ".phtml"),
        keywords=tuple("abstract and array as break case catch class clone const continue declare default do "
                       "echo else elseif empty extends final finally fn for foreach function global if "
                       "implements include include_once instanceof interface isset list namespace new or "
                       "print private protected public require require_once return static switch throw trait "
                       "try unset use var while yield null true false".split()),
        line_comment="//", block_comment=("/*", "*/"),
        extra={"variable": r"\$[A-Za-z_]\w*"},
    ),
    "sql": Language(
        "sql", (".sql",),
        keywords=tuple("select from where and or not in is null insert into values update set delete create "
                       "alter drop table index view join left right inner outer on group by order having "
                       "limit offset as distinct union all case when then else end primary key foreign "
                       "references default begin commit rollback procedure function trigger like between "
                       "exists asc desc count sum avg min max".split()),
        line_comment="--", block_comment=("/*", "*/"), case_insensitive=True,
    ),
    "html": Language("html", (".html", ".htm", ".xml", ".svg", ".vue"), block_comment=("<!--", "-->")),
    "css": Language("css", (".css", ".scss", ".less"), block_comment=("/*", "*/")),
    "json": Language("json", (".json", ".jsonc"), keywords=("true", "false", "null")),
    "yaml": Language("yaml", (".yml", ".yaml", ".toml", ".ini"), keywords=("true", "false", "null"),
                     line_comment="#"),
    "shell": Language("shell", (".sh", ".bash", ".zsh"),
                      keywords=tuple("if then else elif fi for while do done case esac function in return "
                                     "export local echo exit".split()), line_comment="#"),
    "markdown": Language("markdown", (".md", ".markdown")),
    "diff": Language("diff", (".diff", ".patch")),
}

# Linguaggi senza regole proprie di indentazione usano la logica generica a graffe
INDENT_ALIAS = {"css": "c", "json": "javascript", "shell": "shell", "markdown": "text", "text": "text"}


def detect_language(path: str | None, first_line: str = "") -> str:
    if path:
        ext = Path(path).suffix.lower()
        for name, lang in LANGUAGES.items():
            if ext in lang.extensions:
                return name
    if first_line.startswith("#!"):
        for key, name in (("python", "python"), ("node", "javascript"), ("sh", "shell"), ("php", "php")):
            if key in first_line:
                return name
    if first_line.startswith("<?php"):
        return "php"
    return "text"


def indent_language(name: str) -> str:
    return INDENT_ALIAS.get(name, name)
