# MiB-Pad

A text editor for developers, for Linux. An educational project: Python + PySide6, with syntax highlighting,
smart indentation and SQL formatting written from scratch (no external editing library).

[Italiano](README.md)

![MiB-Pad](docs/img/editor.png)

## Install

Needs Python 3.10 or newer. No administrator rights.

```bash
git clone https://github.com/mbulloni/MiB-Pad.git
cd MiB-Pad
./install.sh
```

The script creates the Python environment, installs PySide6, adds the `mib-pad` command and a **MiB-Pad** entry in
the applications menu (program in `~/.local/share/mib-pad`, command in `~/.local/bin`). To remove it:
`./install.sh --uninstall` (settings stay in `~/.config/mib-pad`).

**Updates.** At startup (at most every 6 hours) and from **? › Cerca aggiornamenti…** MiB-Pad compares its version
with the latest GitHub release. **Aggiorna ora** downloads the archive, verifies its SHA-256 checksum, replaces the
program and restarts, reopening every document, unsaved ones included. The startup check can be turned off in
**Strumenti**. If the checksum does not match or the install fails, the running version is left untouched. A
development copy (not installed with `install.sh`) opens the release page instead.

The interface is in Italian.

## Features

- **Smart indentation** that reads the context: multi-line brackets (hanging or aligned), nested calls, braceless
  `if`/`for`, `switch`/`case`, method chains, continued statements, Python blocks, nested HTML tags, shell
  `then/fi`, `/** */` comments, Markdown lists; re-indent on paste; reformat a selection or the whole file
- **Reading nested code:** coloured indent guides with the active scope highlighted, bracket pairs coloured by
  depth, a sticky header with the enclosing `class`/`def`/`if` lines, the scope path in the status bar
- **SQL formatter** (`Ctrl+Alt+F`): three layouts (block, aligned, river), live preview of the options, keyword
  case, comma position, CTEs, subqueries, joins, `CASE`, `CREATE TABLE`, transactions, comments; whole scripts
  are split at `;` (or at a new line starting a statement); stored procedure, function and trigger bodies are
  formatted statement by statement, with `IF`/`WHILE`/`LOOP`/`CASE`/`BEGIN…END` re-indented and
  `DELIMITER $$` scripts supported; a body with an unrecognised structure is left as it is
- **Editing:** multi-cursor, column selection, command palette (`Ctrl+Shift+P`), go to file/symbol/line, project
  tree, find in files, folding, bookmarks, snippets with tab stops, word completion, minimap, split view, macros
- **Git:** gutter marks against HEAD, jump between changes, revert a hunk, diff with HEAD
- **Session:** closing never asks to save; documents, unsaved ones too, come back where they were, with a backup
  every 8 seconds
- 12 languages, 7 themes, encodings and line endings, automatic reload of files changed elsewhere

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m mibpad [file ...]
.venv/bin/pytest
```

To publish a version: bump `mibpad/__init__.py` and `CHANGELOG.md`, commit, then `scripts/release.sh` builds the
archive and checksum in `dist/` and prints the `gh release create` command.

## License

MIT, see [LICENSE](LICENSE).
