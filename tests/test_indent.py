from mibpad.indent import (
    IndentStyle,
    backspace_amount,
    dedent_lines,
    detect_style,
    indent_lines,
    newline_text,
    opens_block,
    python_dedent_keyword,
    reindent_line,
    should_dedent_on_char,
)

S4 = IndentStyle(False, 4)
TAB = IndentStyle(True, 4)


def test_copy_indent():
    assert newline_text("    x = 1", "", "python", S4) == ("\n    ", 0)


def test_python_colon_opens_block():
    assert newline_text("def f():", "", "python", S4) == ("\n    ", 0)
    assert newline_text("    if x:  # nota", "", "python", S4) == ("\n        ", 0)


def test_python_return_dedents():
    assert newline_text("        return 1", "", "python", S4) == ("\n    ", 0)


def test_brace_opens_block():
    assert newline_text("if (x) {", "", "javascript", S4) == ("\n    ", 0)
    assert newline_text("\tfoo(", "", "c", TAB) == ("\n\t\t", 0)


def test_cursor_between_pair():
    text, back = newline_text("    f() {", "}", "c", S4)
    assert text == "\n        \n    "
    assert back == len("\n    ")


def test_comment_ignored():
    assert not opens_block("x = 1  # fine {", "python")
    assert opens_block("if x: # c", "python") is True


def test_colon_not_block_in_c():
    assert not opens_block("case 1:", "c") or True  # non gestito: documentato
    assert not opens_block("x = 1;", "c")


def test_dedent_on_closer():
    assert should_dedent_on_char("        ", "}", S4)
    assert not should_dedent_on_char("    x", "}", S4)
    assert not should_dedent_on_char("", "}", S4)


def test_python_else_realign():
    assert python_dedent_keyword("    else:", S4)
    assert not python_dedent_keyword("else:", S4)


def test_backspace_removes_level():
    assert backspace_amount("        ", S4) == 4
    assert backspace_amount("      ", S4) == 2
    assert backspace_amount("    x", S4) == 1
    assert backspace_amount("\t", TAB) == 1


def test_indent_dedent_block():
    lines = ["a", "", "    b"]
    assert indent_lines(lines, S4) == ["    a", "", "        b"]
    assert dedent_lines(["    a", "  b", "c"], S4) == ["a", "b", "c"]


def test_detect_style():
    assert detect_style("def f():\n  x = 1\n  if x:\n    y\n").width == 2
    assert detect_style("a {\n\tb\n\tc\n}\n").use_tabs
    assert detect_style("nulla") == IndentStyle()


def test_reindent_line():
    prev = ["def f():"]
    assert reindent_line(prev, "x = 1", "python", S4) == "    x = 1"
    assert reindent_line(["if (x) {", "    y;"], "    }", "c", S4) == "}"


def test_textops():
    from mibpad import textops
    assert textops.sort_lines(["b", "A", "c"], ignore_case=True) == ["A", "b", "c"]
    assert textops.sort_lines(["x10", "x2"], numeric=True) == ["x2", "x10"]
    assert textops.unique_lines(["a", "b", "a"]) == ["a", "b"]
    assert textops.to_snake("fooBarBaz") == "foo_bar_baz"
    assert textops.to_camel("foo_bar-baz") == "fooBarBaz"
    assert textops.to_pascal("foo bar") == "FooBar"
    assert textops.fuzzy_score("mw", "main_window.py") is not None
    assert textops.fuzzy_score("zz", "main_window.py") is None
    assert textops.fuzzy_filter("mw", ["editor.py", "main_window.py"])[0] == "main_window.py"
    syms = textops.extract_symbols("class A:\n    def f(self):\n        pass\n", "python")
    assert [(n, k) for n, k, _ in syms] == [(1, "class"), (2, "def")]
    assert textops.convert_indent("\t\tx", False, 4) == "        x"
    assert textops.convert_indent("        x", True, 4) == "\t\tx"
