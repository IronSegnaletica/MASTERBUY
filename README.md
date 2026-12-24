# MasterBuy — acquisti e fatture dei fornitori

Richieste di offerta → ordini ai fornitori → entrata merci → fatture in arrivo, **fino all'approvazione**. Da lì la fattura passa a MasterLedger, che la registra e la paga.

## Come funziona la verifica
Si carica l'XML del fornitore. Ogni riga si collega alla riga d'ordine e si confrontano prezzo (tolleranza 2%) e quantità arrivata non ancora fatturata.
- **Torna:** la approva chiunque.
- **Non torna** (prezzo, quantità, riga senza ordine, nota di credito): la approva solo la direzione, scrivendo perché.

## Variabili
| Nome | A cosa serve |
|---|---|
| `DATABASE_URL` | database PostgreSQL di MasterBuy (non quello di MasterLedger) |
| `ADMIN`, `ANGELO` | password iniziali degli utenti `admin` (amministratore) e `Angelo` (direzione); poi si possono togliere |
| `LEDGER_URL`, `LEDGER_API_TOKEN` | indirizzo di MasterLedger e chiave uguale alla sua `FATTURE_API_TOKEN` |
| `LEDGER_DATABASE_URL` | solo la prima volta: database di MasterLedger da cui copiare fornitori, articoli, ordini ed entrate merci. Si usa solo se MasterBuy è vuoto, e in MasterLedger legge soltanto |
| `MASTERLOGISTIC_URL`, `IRONPRODUCTION_URL`, `IRONPRODUCTION_API_KEY` | giacenze e carico in officina (facoltative) |
| `RFQ_SMTP_HOST`, `RFQ_SMTP_USERNAME`, `RFQ_SMTP_PASSWORD`, `RFQ_FROM_EMAIL` | invio delle richieste di offerta (facoltative) |
| `APP_NAME` | nome mostrato, per esempio `MasterProcurement`. Con un nome diverso da `MasterBuy` le aziende Iron non si creano |

## Avvio e prove
`sh start.sh` aggiorna il database e avvia. Test: `pip install -r requirements-dev.txt`, poi `python -m pytest`.
