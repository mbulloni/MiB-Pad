# Novità

## 0.4.3
- Cerca e sostituisci con regex corretto: ora lavora sul testo intero, quindi funzionano i modelli su più righe e
  `\n` / `\r\n` nel campo «Cerca» (prima non combaciavano mai) e `;` → `;\r\n` inserisce davvero un a capo
  (prima finiva come testo letterale)
- Nella sostituzione in modalità regex: `\n`, `\r\n` (a capo), `\t`, `\\`, gruppi `\1` `$1` `${1}` `\g<nome>`;
  gruppi con nome anche alla maniera `(?<nome>…)`
- «Sostituisci tutto» agisce su tutto il documento, o solo sulla selezione se la selezione l'hai fatta tu
  (non quando è solo la corrispondenza corrente evidenziata mentre scrivi); un solo passo di annulla
- Le corrispondenze su più righe vengono evidenziate; «Cerca nei file» accetta modelli con a capo e, nella
  sostituzione, `\r\n` vale CR LF reale

## 0.4.2
- Formattatore SQL: **Comprimi / espandi** (`Ctrl+Alt+K`) alterna tra una riga per istruzione e il testo formattato;
  «Espandi (annulla la compressione)» rimette l'impaginazione, e `Ctrl+Z` annulla in un solo passo
- «Comprimi su una riga» ora mette **una riga per istruzione** (prima un intero script finiva su una riga sola),
  mantiene le righe `DELIMITER` e funziona anche sulle stored procedure; i commenti `--` diventano `/* */`

## 0.4.1
- Formattatore SQL: ora formatta anche **dentro** le stored procedure, le funzioni e i trigger. Ogni istruzione
  del corpo viene formattata fino al `;`, i blocchi `IF/ELSEIF/ELSE`, `WHILE`, `LOOP`, `REPEAT`, `CASE`,
  `BEGIN…END` e le `DECLARE` (cursori, gestori) vengono rientrati, commenti e righe vuote restano dove sono.
  Prima un `DELIMITER $$` o un `CREATE PROCEDURE` faceva lasciare intatto tutto lo script: per questo funzionava
  solo selezionando piccole porzioni
- Gli script con `DELIMITER` personalizzato (anche `END$$ DELIMITER;` sulla stessa riga) sono gestiti, `DELIMITER ;`
  viene scritto su una riga propria
- Istruzioni separate anche senza `;` (nuova riga che inizia con SELECT, INSERT, UPDATE…) e separatore `GO` di T-SQL
- `ALTER TABLE` con una modifica per riga; `CALL`, `DECLARE` e tipi senza spazio prima della parentesi
- Un'istruzione che il formattatore non capisce resta com'era e non blocca le altre; la barra di stato dice quante
  istruzioni sono state formattate e quali no
- Verificato su uno script reale da 5.900 righe: 548 istruzioni formattate in 0,2 secondi, stesso codice token per token
- «Cerca aggiornamenti…» spiega quando non c'è ancora nessuna release invece di «HTTP 404»

## 0.4.0
- Aggiornamenti integrati: all'avvio (al massimo ogni 6 ore) e da «? › Cerca aggiornamenti…» MiB-Pad confronta
  la versione con l'ultima release su GitHub; con «Aggiorna ora» scarica l'archivio, ne verifica il checksum
  SHA-256, sostituisce il programma e si riavvia riaprendo i documenti
- Script di installazione `install.sh` (nessun permesso di amministratore), anche per aggiornare e disinstallare
- Formattatore SQL: gli script con transazioni (`BEGIN;`, `COMMIT;`) e comandi semplici vengono formattati per
  intero; restano intatti solo i corpi di procedure, funzioni e trigger
- Riferimenti a programmi di terzi rimossi dalla documentazione

## 0.3.0
- Formattatore SQL con tre impaginazioni (a blocchi, allineato, river), anteprima delle impostazioni,
  «Comprimi su una riga», maiuscole/minuscole delle parole chiave
- Minimappa, vista divisa, macro registrabili e salvabili
- Git nel margine (righe aggiunte/modificate/cancellate), annulla blocco, confronto con HEAD
- Evidenzia tutte le corrispondenze della ricerca, chiusura automatica dei tag HTML, snippet con più tappe

## 0.2.0
- Motore di rientro che legge il contesto (parentesi su più righe, `if` senza graffe, `switch/case`, catene
  `.metodo()`, Python, HTML, shell, YAML, commenti `/** */`, elenchi Markdown), rientro all'incolla e riformatta
- Guide di rientro colorate con scope attivo, parentesi colorate per profondità, intestazione dello scope fissa
- Multi-cursore, palette comandi / vai a file / simboli, cartella di progetto, cerca nei file, folding, segnalibri
- Sessione ripristinata alla riapertura anche per i testi non salvati, backup ogni 8 secondi
