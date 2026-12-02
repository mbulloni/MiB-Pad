# MiB-Pad

Editor di testo per sviluppatori, per Linux. Progetto didattico: Python + PySide6, con evidenziazione della
sintassi, rientro automatico e formattazione SQL scritti da zero (nessuna libreria di editing esterna).

[English](README.en.md)

![MiB-Pad](docs/img/editor.png)

## Installazione

Serve Python 3.10 o più recente. Nessun permesso di amministratore.

```bash
git clone https://github.com/mbulloni/MiB-Pad.git
cd MiB-Pad
./install.sh
```

Lo script crea l'ambiente Python, installa PySide6, aggiunge il comando `mib-pad` e la voce **MiB-Pad** nel menu
delle applicazioni (programma in `~/.local/share/mib-pad`, comando in `~/.local/bin`). Per rimuoverlo:
`./install.sh --uninstall` (le impostazioni restano in `~/.config/mib-pad`).

**Aggiornamenti.** All'avvio (al massimo ogni 6 ore) e da **? › Cerca aggiornamenti…** MiB-Pad confronta la propria
versione con l'ultima release su GitHub. Con **Aggiorna ora** scarica l'archivio, verifica il checksum SHA-256,
sostituisce il programma e si riavvia riaprendo tutti i documenti, anche quelli non salvati. Il controllo
all'avvio si disattiva da **Strumenti**. Se il checksum non torna o l'installazione fallisce, la versione in uso
non viene toccata. Una copia di sviluppo (non installata con `install.sh`) apre invece la pagina della release.

## Funzioni

![Palette comandi](docs/img/palette.png)

**Editor:** schede, codifica (UTF-8, UTF-8 con BOM, Latin-1, Windows-1252, UTF-16) e fine riga (LF/CRLF),
cerca/sostituisci con regex su più righe (`\n`, `\r\n`, `\t`, gruppi `\1` / `$1`) che evidenzia tutte le corrispondenze
mentre scrivi, cerca e sostituisci nei file,
segnalibri, 12 linguaggi, 7 temi, minimappa, vista divisa, ricarica automatica dei file modificati da altri
programmi, macro registrabili e salvabili.

**Navigazione e modifica:** palette comandi `Ctrl+Shift+P`, vai a file `Ctrl+P` (con `:riga`), simboli `Ctrl+R`,
riga `Ctrl+G`; multi-cursore (`Ctrl+D`, `Ctrl+Alt+↑↓`, `Ctrl+clic`, selezione a colonna con il tasto centrale),
cartella di progetto con albero, folding, completamento delle parole, snippet con più tappe (`Tab`),
operazioni su righe e testo (duplica, ordina, rimuovi duplicate, maiuscole/camelCase/snake_case…).

**Sessione.** Alla chiusura MiB-Pad non chiede di salvare: tiene i documenti, anche senza nome e non salvati, e
li riapre alla partenza successiva con cursore, scorrimento, segnalibri e pieghe. Ogni 8 secondi scrive un
backup, quindi un crash o uno spegnimento non fanno perdere il testo. Il file vero cambia solo con `Ctrl+S`.

**Git.** Barre nel margine per righe aggiunte, modificate e cancellate rispetto a HEAD, salto tra i cambiamenti
(`Alt+.` / `Alt+,`), *Annulla la modifica in questo blocco*, *Confronta con HEAD* in una nuova scheda.

## Indentazione intelligente

Il motore (`mibpad/autoindent.py`, senza Qt, coperto da test) legge il contesto, non solo la riga sopra:

| Situazione | Comportamento |
|---|---|
| Parentesi aperta su più righe | `foo(a,` allinea sotto `a` (stile PEP 8); `foo(` + Invio rientra di un livello; la chiusura torna alla riga che ha aperto |
| Parentesi annidate (`foo(bar({ … }))`) | ogni livello ha il suo rientro, `})` e `);` tornano al posto giusto |
| `if (x)` / `else` / `for` senza graffe | il corpo rientra, poi si torna al livello dell'istruzione |
| `switch` / `case` / `default` | etichette e corpi su livelli distinti, riallineo mentre digiti `case x:` |
| Istruzione spezzata (`a +`, `&&`, `=>`) e catene `.map().filter()` | continuazione rientrata, poi si torna indietro |
| Graffa su riga propria (stile Allman) | allineata all'istruzione |
| Python | blocchi con `:`, `return/pass/raise` escono, `else:/elif:/except:` tornano all'`if`, `\` e parentesi |
| HTML/XML | tag annidati, tag void, attributi su più righe, `<div>\|</div>` apre tre righe, chiusura automatica dei tag |
| Shell | `then/do/case…in` aprono, `fi/done/esac/else/elif` riallineano |
| Commenti `/** */` | Invio continua con ` * ` |
| Markdown | continua gli elenchi puntati e numerati; Invio su voce vuota la toglie |
| Incolla | ricalcola il rientro del blocco rispetto al punto in cui incolli (`Ctrl+Shift+V` per incollare grezzo) |
| `Ctrl+Shift+I` | riformatta i rientri di selezione o documento |
| Rientro misto | avviso in barra di stato e conversione tab ↔ spazi dal menu Rientro |

**Leggere codice annidato:** guide di rientro colorate per livello con lo scope attivo in evidenza, parentesi
colorate per profondità (quelle senza compagna sono rosse), intestazione fissa in alto con le righe
`class …` / `def …` / `if …` che racchiudono ciò che stai leggendo, percorso dello scope nella barra di stato.
Tutto attivabile da *Visualizza › Leggibilità del codice*.

## Formattazione SQL

![Formattazione SQL](docs/img/sql.png)

Menu **SQL**: `Ctrl+Alt+F` formatta la selezione o il documento, `Ctrl+Alt+Shift+F` l'istruzione sotto il
cursore. Con tutto selezionato, o senza selezione, lo script viene diviso al `;` e ogni istruzione formattata.

![Impostazioni SQL](docs/img/sql-settings.png)

Tre impaginazioni, con anteprima dal vivo in *Impostazioni formattazione SQL…*:

```
a blocchi             allineato                river
SELECT                SELECT a.id,                SELECT a.id,
    a.id,                    a.name                      a.name
    a.name            FROM customers c              FROM customers c
FROM customers c      WHERE a.x = 1            LEFT JOIN orders o
LEFT JOIN orders o      AND a.y = 2                  ON o.cid = a.id
    ON o.cid = a.id                               WHERE a.x = 1
WHERE a.x = 1                                       AND a.y = 2
    AND a.y = 2
```

Gestisce SELECT/INSERT/UPDATE/DELETE, JOIN con ON, sottoquery, CTE (`WITH`), UNION, `CASE`, funzioni con molti
argomenti, `CREATE TABLE` con tipi allineati, transazioni, commenti `--` e `/* */`. Opzioni: maiuscole/minuscole
di parole chiave e funzioni, virgola a fine o inizio riga, larghezza massima, righe vuote tra le istruzioni.
Inoltre «Comprimi / espandi» (`Ctrl+Alt+K`: una riga per istruzione, e di nuovo formattato; `Ctrl+Z` annulla) e
«Parole chiave MAIUSCOLE/minuscole».

**Stored procedure, funzioni, trigger.** Il corpo viene formattato istruzione per istruzione fino al `;`;
`IF/ELSEIF/ELSE`, `WHILE`, `LOOP`, `REPEAT`, `CASE`, `BEGIN … END`, cursori e gestori (`DECLARE`) vengono rientrati,
commenti e righe vuote restano dove sono. Funziona con `DELIMITER $$ … $$`, anche con `END$$ DELIMITER;` sulla stessa
riga. Se il corpo ha una struttura non riconosciuta (es. T-SQL con `IF` senza `THEN`, corpo tra `$$ … $$` di
PostgreSQL) quel blocco resta com'era e il resto dello script viene formattato lo stesso. La barra di stato dice
quante istruzioni sono state formattate. Le istruzioni sono separate anche senza `;` (nuova riga che inizia con
`SELECT`, `INSERT`…) e `GO` di T-SQL fa da separatore.

## Scorciatoie principali

| | |
|---|---|
| `Ctrl+Shift+P` palette comandi | `Ctrl+P` vai a file · `Ctrl+R` simboli · `Ctrl+G` riga |
| `Ctrl+F` cerca · `Ctrl+Shift+F` cerca nei file | `F3` / `Shift+F3` successivo / precedente |
| `Ctrl+D` aggiungi occorrenza · `Ctrl+Shift+L` tutte | `Ctrl+Alt+↑/↓` cursore sopra / sotto |
| `Ctrl+Shift+D` duplica riga · `Ctrl+Shift+K` elimina riga | `Alt+↑/↓` sposta riga · `Ctrl+J` unisci righe |
| `Ctrl+/` commenta · `Ctrl+]` / `Ctrl+[` rientro | `Ctrl+Shift+I` riformatta i rientri |
| `Ctrl+F2` segnalibro · `F2` / `Shift+F2` salta | `Ctrl+B` barra laterale · `Ctrl+Alt+2` vista divisa |
| `Ctrl+Alt+M` registra macro · `F9` riproduci | `Ctrl+Alt+F` formatta SQL |
| `Alt+.` / `Alt+,` cambiamento git | `Ctrl+Alt+Z` annulla il blocco git |

## Sviluppo

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m mibpad [file ...]
.venv/bin/pytest
```

Struttura: `mibpad/autoindent.py` (rientro, puro) · `sqlformat.py` (SQL, puro) · `gitutil.py` (puro) ·
`textops.py` (puro) · `updates.py` (aggiornamenti, puro) · `editor.py` · `highlighter.py` · `main_window.py` ·
`palette.py` · `sidebar.py` · `session.py` · `sqldialog.py`.

Per pubblicare una versione: aggiorna `mibpad/__init__.py` e `CHANGELOG.md`, committa, poi `scripts/release.sh`
prepara archivio e checksum in `dist/` e stampa il comando `gh release create`. Backlog e limiti noti:
[BACKLOG.md](BACKLOG.md).

## Licenza

MIT, vedi [LICENSE](LICENSE).
