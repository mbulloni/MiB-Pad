# MiB-Pad — backlog

## Fatto (v0.2.0)
- Motore di rientro consapevole del contesto (`autoindent.py`): pila parentesi, continuazioni, `if` senza graffe,
  `switch/case`, catene `.metodo()`, Python, HTML/XML, shell (`then/fi`), YAML, commenti `/** */`, elenchi Markdown
- Rientro elettrico (`}` `)` `case:` `</div>` `fi` `else:`), incolla con rientro, riformatta selezione/documento,
  conversione tab/spazi, avviso rientro misto
- Leggibilità: guide colorate per livello, scope attivo evidenziato, parentesi colorate per profondità,
  intestazione scope fissa in alto, percorso dello scope nella barra di stato, evidenzia occorrenze
- Multi-cursore (Ctrl+D, Ctrl+Alt+↑/↓, Ctrl+clic, selezione a colonna col tasto centrale o Alt+Maiusc+trascina)
- Palette comandi (Ctrl+Shift+P), vai a file (Ctrl+P), simboli (Ctrl+R), riga (Ctrl+G)
- Cartella di progetto, cerca/sostituisci nei file (thread separato), folding, segnalibri
- Completamento parole, snippet con Tab, operazioni sulle righe, maiuscole/stile, 7 temi
- Sessione con ripristino «hot exit» (testo non salvato riaperto al punto in cui era, backup ogni 8 s),
  ricarica automatica dei file modificati dall'esterno, recenti, riapri scheda chiusa, salvataggio automatico

## Fatto (v0.4.0)
- Aggiornamenti integrati dalle release GitHub, `install.sh`, `scripts/release.sh`, README con immagini

## Fatto (v0.3.0)
- Formattatore SQL (3 impaginazioni, anteprima, comprimi, maiuscole), minimappa, vista divisa, macro
- Git nel margine + annulla blocco + confronto con HEAD, evidenzia-tutte nella ricerca
- Chiusura automatica dei tag HTML, snippet con più tappe e segnaposto condivisi
- Marcatore `⋯ }` nei blocchi piegati (la `}` finale ora si piega insieme al blocco)
- Finestre standard di Qt in italiano

## Prossimi passi
1. Terminale integrato
2. Confronto affiancato tra due file/versioni (diff a due colonne)
3. Stato git nell'albero di progetto (colori) e nella barra di stato (ramo)
4. Emmet per HTML/CSS
5. LSP (completamento, errori, vai a definizione)
6. Sistema di plugin Python
7. Formattatori per altri linguaggi (JSON, XML/HTML, CSS) con le stesse opzioni dell'SQL
8. SQL: ALTER TABLE su più righe, T-SQL `GO`, dialetti (PL/SQL) e blocchi procedurali
9. Visualizzatore esadecimale, modalità file enormi, anteprima colori, controllo ortografico
10. Editor delle scorciatoie e impostazioni a pagina; import temi `.tmTheme`/VS Code
11. Stampa/esporta HTML; pacchetto `.deb`/AppImage
12. Più lingue di sintassi (Ruby, Lua, Rust/Go dedicati, TOML)

## Limiti noti (= lavoro da fare)
- Il rientro Python in «riformatta» non cambia il livello dei blocchi (non è deducibile): sistema solo
  continuazioni e parentesi
- Regex JavaScript (`/.../`) e heredoc non sono riconosciuti dal mascheramento di stringhe/commenti
- Il folding è per rientro, non per parentesi; una `}` di chiusura resta visibile sotto il blocco piegato
- Selezione a colonna oltre la fine riga: colonna virtuale solo con il mouse
- Le sostituzioni nei file scrivono su disco senza anteprima/annulla
- Nella vista divisa il folding è disattivato (i blocchi nascosti sono condivisi tra le due viste)
- Le macro registrano tasti e voci di menu, non i clic del mouse
- Il formattatore SQL lascia com'è il corpo di `CREATE PROCEDURE/FUNCTION/TRIGGER` e dei blocchi `BEGIN…END` (anche con `$$…$$`); con un `DELIMITER` diverso da `;` lascia com'è tutto il resto dello script
