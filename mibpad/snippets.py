"""Snippet espandibili con Tab. `$0` = posizione finale del cursore, `\\t` = un livello di rientro."""
from __future__ import annotations

import re

SNIPPETS: dict[str, dict[str, str]] = {
    "python": {
        "def": "def ${1:nome}($2):\n\t${0:pass}",
        "class": "class ${1:Nome}:\n\tdef __init__(self$2):\n\t\t${0:pass}",
        "if": "if ${1:condizione}:\n\t${0:pass}",
        "ife": "if ${1:condizione}:\n\t$2\nelse:\n\t${0:pass}",
        "for": "for ${1:x} in ${2:iterabile}:\n\t${0:pass}",
        "while": "while ${1:condizione}:\n\t${0:pass}",
        "try": "try:\n\t$1\nexcept ${2:Exception} as e:\n\t${0:raise}",
        "with": "with ${1:open(path)} as ${2:f}:\n\t${0:pass}",
        "main": "if __name__ == \"__main__\":\n\t$0",
        "lc": "[${1:x} for ${2:x} in ${3:iterabile}]$0",
    },
    "javascript": {
        "fn": "function ${1:nome}($2) {\n\t$0\n}",
        "af": "const ${1:nome} = ($2) => {\n\t$0\n};",
        "if": "if (${1:condizione}) {\n\t$0\n}",
        "ife": "if (${1:condizione}) {\n\t$2\n} else {\n\t$0\n}",
        "for": "for (let ${1:i} = 0; $1 < ${2:n}; $1++) {\n\t$0\n}",
        "forof": "for (const ${1:x} of ${2:lista}) {\n\t$0\n}",
        "try": "try {\n\t$1\n} catch (${2:e}) {\n\t${0:console.error($2);}\n}",
        "cl": "console.log($0);",
        "class": "class ${1:Nome} {\n\tconstructor($2) {\n\t\t$0\n\t}\n}",
    },
    "c": {
        "if": "if (${1:condizione}) {\n\t$0\n}",
        "for": "for (int ${1:i} = 0; $1 < ${2:n}; $1++) {\n\t$0\n}",
        "while": "while (${1:condizione}) {\n\t$0\n}",
        "main": "int main(int argc, char **argv) {\n\t$0\n\treturn 0;\n}",
        "inc": "#include <${0:stdio.h}>",
        "sw": "switch (${1:x}) {\n\tcase ${2:0}:\n\t\t$0\n\t\tbreak;\n\tdefault:\n\t\tbreak;\n}",
    },
    "php": {
        "php": "<?php\n$0\n?>",
        "fn": "function ${1:nome}($2) {\n\t$0\n}",
        "if": "if (${1:condizione}) {\n\t$0\n}",
        "foreach": "foreach (${1:$lista} as ${2:$k} => ${3:$v}) {\n\t$0\n}",
        "class": "class ${1:Nome} {\n\tpublic function __construct($2) {\n\t\t$0\n\t}\n}",
        "echo": "echo $0;",
        "try": "try {\n\t$1\n} catch (${2:Exception} $e) {\n\t$0\n}",
    },
    "html": {
        "html5": "<!DOCTYPE html>\n<html lang=\"it\">\n<head>\n\t<meta charset=\"utf-8\">\n\t<title>${1:Titolo}</title>\n</head>\n<body>\n\t$0\n</body>\n</html>",
        "div": "<div${1: class=\"\"}>$0</div>",
        "a": "<a href=\"${1:#}\">$0</a>",
        "ul": "<ul>\n\t<li>$0</li>\n</ul>",
        "script": "<script>\n\t$0\n</script>",
        "link": "<link rel=\"stylesheet\" href=\"${0:style.css}\">",
    },
    "sql": {
        "sel": "SELECT ${1:*}\nFROM ${2:tabella}\nWHERE ${0:1 = 1};",
        "ins": "INSERT INTO ${1:tabella} (${2:colonne}) VALUES (${0:valori});",
        "upd": "UPDATE ${1:tabella}\nSET ${2:colonna} = ${3:valore}\nWHERE ${0:condizione};",
        "ct": "CREATE TABLE ${1:nome} (\n\tid INT PRIMARY KEY AUTO_INCREMENT$0\n);",
    },
    "shell": {
        "if": "if [ ${1:condizione} ]; then\n\t$0\nfi",
        "for": "for ${1:i} in ${2:lista}; do\n\t$0\ndone",
        "fn": "${1:nome}() {\n\t$0\n}",
        "sh": "#!/usr/bin/env bash\nset -euo pipefail\n$0",
    },
    "markdown": {
        "link": "[${1:testo}](${0:url})",
        "code": "```${1:}\n$0\n```",
        "img": "![${1:alt}](${0:url})",
    },
}


def find_snippet(language: str, trigger: str) -> str | None:
    return SNIPPETS.get(language, {}).get(trigger)


STOP_RE = re.compile(r"\$\{(\d+)(?::([^}]*))?\}|\$(\d+)")


def expand(body: str, base_indent: str, unit: str) -> tuple[str, dict[int, list[tuple[int, int]]]]:
    """Espande un snippet.

    Ritorna (testo, segnaposto) dove segnaposto = {indice: [(inizio, fine), ...]}. `$1`, `${1:nome}`
    sono tappe da raggiungere con Tab (stesso indice = stesso testo, modificato insieme); `$0` è la
    posizione finale. Il testo predefinito di `${1:nome}` viene copiato su ogni `$1`.
    """
    body = body.replace("\t", unit).replace("\n", "\n" + base_indent)
    defaults: dict[int, str] = {}
    for m in STOP_RE.finditer(body):
        if m.group(1) is not None and m.group(2) is not None:
            defaults.setdefault(int(m.group(1)), m.group(2))
    out: list[str] = []
    stops: dict[int, list[tuple[int, int]]] = {}
    pos = last = 0
    for m in STOP_RE.finditer(body):
        out.append(body[last:m.start()])
        pos += m.start() - last
        idx = int(m.group(1) if m.group(1) is not None else m.group(3))
        text = defaults.get(idx, "")
        out.append(text)
        stops.setdefault(idx, []).append((pos, pos + len(text)))
        pos += len(text)
        last = m.end()
    out.append(body[last:])
    return "".join(out), stops
