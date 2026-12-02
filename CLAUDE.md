# CLAUDE.md

Guida per Claude Code (claude.ai/code) in questo repository.

## Cos'è

MiB-Pad: editor di testo per sviluppatori per Linux (Python 3.12 + PySide6-Essentials, nessuna libreria di editing
esterna). Repository pubblico `mbulloni/MiB-Pad`, licenza MIT. Interfaccia e commenti in **italiano**. README in
italiano (`README.md`) e inglese (`README.en.md`); novità in `CHANGELOG.md`, idee e limiti in `BACKLOG.md`.

**Regola:** nella documentazione, nei commenti, nella UI e nei commit non citare prodotti di terzi (altri editor,
formattatori SQL…). Michele li ha fatti togliere.

## Comandi

```bash
.venv/bin/pytest -q                  # tutti i test (offscreen, ~7 s, nessuna rete)
.venv/bin/python -m mibpad [file]    # avvio dalla copia di sviluppo
./install.sh                         # installa/aggiorna in ~/.local/share/mib-pad (+ comando mib-pad, menu, icona)
./install.sh --uninstall
scripts/release.sh                   # test + archivio dist/mib-pad-X.Y.Z.tar.gz + .sha256 + note
QT_QPA_PLATFORM=offscreen .venv/bin/python scripts/screenshots.py    # rigenera docs/img
.venv/bin/python build/make_icon.py <font.ttf>                       # rigenera le icone
```

Setup sviluppo: `python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt`.

## Architettura (`mibpad/`)

Moduli **puri** (nessun Qt, testabili da soli): `autoindent.py` (motore di rientro), `indent.py` (primitive),
`sqlformat.py` (formattatore SQL), `gitutil.py` (diff con HEAD), `textops.py` (righe, maiuscole, fuzzy, simboli),
`updates.py` (aggiornamenti), `snippets.py`, `languages.py`, `themes.py`, `session.py`.
Con Qt: `editor.py` (CodeEditor: multi-cursore, folding, guide, minimappa, completamento, git nel margine),
`highlighter.py` (regex + parentesi colorate), `main_window.py` (schede, menu, FindBar, SplitView, macro, SQL,
git, aggiornamenti), `palette.py`, `sidebar.py` (albero progetto, cerca nei file in thread), `sqldialog.py`.

- **Rientro:** `autoindent.compute_indents` legge il contesto (pila parentesi, continuazioni, corpi senza graffe,
  `case`, catene, Python, HTML, shell, YAML). `new_line` (Invio), `electric_indent` (`}` `)` `case:` `</div>` `fi`),
  `reindent_range`. Finestra di contesto di 400 righe sopra il cursore.
- **SQL:** `format_sql_ex` → segmenti (`DELIMITER`) → `_split_statements` (al `;` o all'inizio riga di una nuova
  istruzione, `GO`, corpi di procedure) → `_Formatter.query/create_table/alter_table` oppure `format_proc` (corpo di
  procedure/funzioni/trigger: `_parse_body` + rientro dei blocchi). Un'istruzione che dà errore resta com'era
  (`FormatResult.failed`); struttura non riconosciuta (T-SQL `IF` senza `THEN`, `$$…$$` PostgreSQL) →
  `verbatim`. Tre impaginazioni: block, aligned, river. Proprietà verificata dai test: stessi token prima/dopo,
  risultato idempotente.
- **Sessione (hot exit):** `session.json` + buffer in `~/.config/mib-pad/`, backup ogni 8 s; i documenti senza nome con
  testo restano sempre «modificati». `MIBPAD_CONFIG` sposta la cartella (prove).
- **Aggiornamenti:** `updates.py` legge `releases/latest` di GitHub, richiede l'asset `mib-pad-X.Y.Z.tar.gz` **e** il
  `.sha256`, verifica, estrae con controlli sui percorsi e lancia `install.sh --update`. Funziona solo se esiste
  `app/.installed` (installazione con `install.sh`); la copia di sviluppo apre la pagina della release.
  `MIBPAD_UPDATE_FEED` sposta il controllo (prove), `MIBPAD_NO_UPDATE_CHECK=1` lo spegne (i test lo impostano).

## Convenzioni e trabocchetti

- Test Qt: usare la fixture `winenv` (`tests/conftest.py`) per isolare sessione e `QSettings`; mai toccare quelli veri.
- `setPlainText` azzera il flag «modificato»: nei test chiamare `document().setModified(True)`.
- Le scorciatoie standard (copia/incolla/annulla) passano dalle azioni di menu tramite la proprietà
  `route_std_shortcuts` sugli editor (serve al multi-cursore); nei test standalone resta il comportamento nativo.
- `'' in ")]}"` è vero in Python: controllare `first and first in …` prima di usare un carattere vuoto.
- Il folding è per rientro e nascondere i blocchi è condiviso fra viste dello stesso documento: nella vista divisa è
  disattivato (`allow_fold = False`).
- Le macro registrano tasti e voci di menu (testo dell'azione; `NO_RECORD` esclude apri/salva/chiudi…).

## Rilascio

1. Aggiornare `mibpad/__init__.py` e `CHANGELOG.md` (sezione `## X.Y.Z`), README se serve; `.venv/bin/pytest -q`.
2. Commit in stile `feat:/fix: … (X.Y.Z)` (identità git locale: Michele / m.bulloni@gmail.com), `git push`.
3. `scripts/release.sh` → archivio in `dist/`; stampa il comando `gh release create vX.Y.Z …`.
4. **Il comando `gh release create` lo lancia Michele** con `!` (il classificatore lo blocca): dargli la riga pronta e
   dopo verificare con `gh release list -R mbulloni/MiB-Pad` e controllando check + checksum dal vivo. Se il messaggio
   di Michele non mostra l'indirizzo della release, il comando non è stato eseguito: controllare sempre.
5. Per lasciare subito aggiornata l'installazione locale: eseguire `updates.install` con `MIBPAD_UPDATE_FEED` su un
   server HTTP locale che serve `dist/` (prova reale dell'aggiornamento) oppure `./install.sh`. Poi verificare che
   `mib-pad` parta su DISPLAY reale (`timeout 6 ~/.local/bin/mib-pad`).

## Quando Michele dice «su pezzi piccoli funziona, su tutto no»

Leggere il suo documento aperto: `~/.config/mib-pad/session.json` elenca i buffer in `~/.config/mib-pad/buffers/`
(copiarli prima, non modificarli). Così si è scoperto che i suoi script SQL sono stored procedure MySQL da migliaia di
righe con `DELIMITER $$`. Riprodurre sul testo vero, verificare token per token e idempotenza, poi fissare il caso
nei test con un esempio sintetico (mai con il suo codice).
