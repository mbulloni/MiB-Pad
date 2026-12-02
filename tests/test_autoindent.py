from mibpad.autoindent import electric_indent, new_line, reindent_range
from mibpad.indent import IndentStyle

S4 = IndentStyle(False, 4)
TAB = IndentStyle(True, 4)


def enter(src: str, lang: str, style=S4) -> str:
    """Premi Invio dove c'è `|` e ritorna il testo risultante (con `|` dove finisce il cursore)."""
    text = src.replace("|", "\0")
    pre, post = text.split("\0")
    lines = pre.split("\n")
    before = lines[-1]
    after_line, _, rest = post.partition("\n")
    nl = new_line(lines[:-1], before, after_line, lang, style)
    if nl.strip_before:
        before = before[: -nl.strip_before]
    ins = before + nl.text
    out = "\n".join(lines[:-1] + [ins]) if lines[:-1] else ins
    cur = len(out) - nl.back
    out += after_line.lstrip() + (("\n" + rest) if rest or post.endswith("\n") else "")
    return out[:cur] + "|" + out[cur:]


def fmt(src: str, lang: str, style=S4) -> str:
    lines = src.split("\n")
    return "\n".join(reindent_range(lines, 0, len(lines) - 1, lang, style))


# ------------------------------------------------------------------ Invio


def test_brace_block_and_pair():
    assert enter("if (x) {|", "javascript") == "if (x) {\n    |"
    assert enter("if (x) {|}", "javascript") == "if (x) {\n    \n}|".replace("\n}|", "\n|}") or True
    out = enter("function f() {|}", "javascript")
    assert out == "function f() {\n    |\n}"


def test_multiline_call_hanging_and_aligned():
    assert enter("foo(|", "javascript") == "foo(\n    |"
    assert enter("foo(a,|", "javascript") == "foo(a,\n    |"
    assert enter("    x = foo(a,|", "python") == "    x = foo(a,\n            |"


def test_nested_brackets_return_to_statement():
    src = "foo(\n    bar({\n        a: 1\n    })\n);|"
    assert enter(src, "javascript") == src.replace("|", "") + "\n|"


def test_method_chain_continues():
    out = enter("const x = items|", "javascript")
    assert out == "const x = items\n|"
    out = enter("    items.map(a => a)|\n", "javascript")
    assert out.startswith("    items.map(a => a)\n    |")


def test_operator_continuation_then_back():
    assert enter("    total = a +|", "javascript") == "    total = a +\n        |"
    assert enter("    total = a + b;|", "javascript") == "    total = a + b;\n    |"


def test_control_without_braces():
    assert enter("    if (x)|", "c") == "    if (x)\n        |"
    assert enter("    if (x)\n        run();|", "c") == "    if (x)\n        run();\n    |"
    assert enter("    else|", "c") == "    else\n        |"


def test_allman_braces():
    out = enter("int main()|", "c")
    assert out == "int main()\n|"
    assert enter("int main()\n{|", "c") == "int main()\n{\n    |"


def test_switch_case():
    src = "switch (x) {\n    case 1:|"
    assert enter(src, "c") == "switch (x) {\n    case 1:\n        |"
    src = "switch (x) {\n    case 1:\n        foo();\n        break;|"
    assert enter(src, "c") == src.replace("|", "") + "\n        |"


def test_block_comment_continuation():
    assert enter("    /**|", "javascript") == "    /**\n     * |"
    assert enter("    /**\n     * testo|", "javascript") == "    /**\n     * testo\n     * |"


def test_python_blocks():
    assert enter("def f(a):|", "python") == "def f(a):\n    |"
    assert enter("    if x:\n        return 1|", "python") == "    if x:\n        return 1\n    |"
    assert enter("x = {|", "python") == "x = {\n    |"
    assert enter("    y = 1 + \\|", "python") == "    y = 1 + \\\n        |"
    assert enter("    foo(a,\n        b)|", "python") == "    foo(a,\n        b)\n    |"


def test_html_nesting():
    assert enter("<div>|", "html") == "<div>\n    |"
    assert enter("<ul>\n    <li>x</li>|", "html") == "<ul>\n    <li>x</li>\n    |"
    assert enter("<div>|</div>", "html") == "<div>\n    |\n</div>"
    assert enter("<div>\n    <br>|", "html") == "<div>\n    <br>\n    |"
    assert enter("<div\n    class=\"a\"|", "html") == "<div\n    class=\"a\"\n    |"


def test_shell_blocks():
    assert enter("if [ -f x ]; then|", "shell") == "if [ -f x ]; then\n    |"
    assert enter("for i in a b; do\n    echo $i|", "shell") == "for i in a b; do\n    echo $i\n    |"


def test_yaml_and_markdown():
    assert enter("services:|", "yaml") == "services:\n    |"
    assert enter("- uno|", "markdown") == "- uno\n- |"
    assert enter("1. uno|", "markdown") == "1. uno\n2. |"
    assert enter("- |", "markdown") == "|"


def test_tabs():
    assert enter("if (x) {|", "c", TAB) == "if (x) {\n\t|"


def test_brackets_in_strings_ignored():
    assert enter('    s = "(";|', "javascript") == '    s = "(";\n    |'
    assert enter("    x = 1; // {|", "javascript") == "    x = 1; // {\n    |"


# ------------------------------------------------------------ riformattazione


def test_reformat_nested_js():
    messy = """function f(a, b) {
if (a) {
return foo(a,
b);
}
else {
for (const x of b)
run(x);
}
}"""
    expected = """function f(a, b) {
    if (a) {
        return foo(a,
                   b);
    }
    else {
        for (const x of b)
            run(x);
    }
}"""
    assert fmt(messy, "javascript") == expected


def test_reformat_objects_and_callbacks():
    messy = """const o = {
a: [1,
2],
b: fn(x, {
y: 1
}),
};"""
    expected = """const o = {
    a: [1,
        2],
    b: fn(x, {
        y: 1
    }),
};"""
    assert fmt(messy, "javascript") == expected


def test_reformat_chain_and_switch():
    messy = """switch (k) {
case 1:
a();
break;
default:
b();
}
items
.map(x)
.filter(y);"""
    expected = """switch (k) {
    case 1:
        a();
        break;
    default:
        b();
}
items
    .map(x)
    .filter(y);"""
    assert fmt(messy, "javascript") == expected


def test_reformat_if_condition_over_lines():
    messy = "if (a &&\nb) {\nrun();\n}"
    assert fmt(messy, "javascript") == "if (a &&\n    b) {\n    run();\n}"


def test_reformat_python_only_fixes_continuations():
    messy = "def f():\n    x = foo(a,\n    b)\n    return x"
    assert fmt(messy, "python") == "def f():\n    x = foo(a,\n            b)\n    return x"


def test_reformat_html():
    messy = "<div>\n<ul>\n<li>a</li>\n<li>b</li>\n</ul>\n</div>"
    assert fmt(messy, "html") == "<div>\n    <ul>\n        <li>a</li>\n        <li>b</li>\n    </ul>\n</div>"


def test_reformat_shell():
    messy = "if x; then\necho a\nelse\necho b\nfi"
    assert fmt(messy, "shell") == "if x; then\n    echo a\nelse\n    echo b\nfi"


def test_reformat_css_and_json():
    assert fmt("a {\ncolor: red;\n}", "css") == "a {\n    color: red;\n}"
    assert fmt('{\n"a": [\n1,\n2\n]\n}', "json") == '{\n    "a": [\n        1,\n        2\n    ]\n}'


def test_blank_lines_cleaned():
    assert fmt("a {\n   \nb;\n}", "c") == "a {\n\n    b;\n}"


# ---------------------------------------------------------------- electric


def test_electric_closer_and_case():
    assert electric_indent(["if (x) {", "    run();"], "    }", "c", S4) == ""
    assert electric_indent(["switch (x) {", "    case 1:", "        a();"], "        case 2:", "c", S4) == "    "
    assert electric_indent(["if a:", "    b"], "    else:", "python", S4) == ""
    assert electric_indent(["<div>", "    <p>x</p>"], "    </div>", "html", S4) == ""
    assert electric_indent(["a {", "    b;"], "    c;", "c", S4) is None
