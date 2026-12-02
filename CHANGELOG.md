# Novità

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
