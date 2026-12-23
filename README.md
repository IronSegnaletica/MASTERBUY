# MasterBuy — ciclo passivo

**Stato: messo da parte (23/12/2026).** Codice estratto da MasterLedgerLight (commit 962c491): si avvia da solo, con un database suo, ma non è ancora online.

## Cosa contiene
Richieste di offerta → ordini fornitore → entrata merci → verifica fattura a tre vie; fornitori, termini di pagamento, articoli; fabbisogno di magazzino letto da MasterLogistic-WMS.

## Regola decisa
MasterBuy arriva **fino all'approvazione della fattura**. Da lì la fattura passa a MasterLedgerLight (`POST /api/fatture-approvate`, `ciclo=passivo`, XML della fattura).

## Da fare quando si riprende
1. La verifica fattura crea ancora la scrittura contabile qui dentro, come faceva in MasterLedgerLight: va sostituita con "fattura approvata" e invio in ragioneria.
2. Lo stesso vale per la scrittura dell'entrata merci (magazzino / fatture da ricevere).
3. Fornitori e articoli: decidere se leggerli da SalesFlow, dove sta l'anagrafica unica.
4. Portare i dati da MasterLedgerLight, dove le tabelle degli acquisti sono rimaste intatte.

## Avvio
`DATABASE_URL`, `SECRET_KEY`, `ADMIN_USERNAME` e `ADMIN_PASSWORD` (primo utente), poi `sh start.sh`.
