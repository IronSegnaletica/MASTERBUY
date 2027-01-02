# MasterBuy — acquisti e fatture dei fornitori

Richieste di offerta → ordini ai fornitori → entrata merci → fatture in arrivo, **fino all'approvazione**. Da lì la fattura passa a MasterLedger, che la registra e la paga.

## Come funziona la verifica
Si carica l'XML del fornitore. Ogni riga si collega alla riga d'ordine e si confrontano prezzo (tolleranza 2%) e quantità arrivata non ancora fatturata.
- **Torna:** la approva chiunque.
- **Non torna** (prezzo, quantità, riga senza ordine, nota di credito): la approva solo la direzione, scrivendo perché.

## Utenti
- **Acquisti:** ordini, entrate merci e fatture che tornano con l'ordine.
- **Direzione:** in più approva le fatture che non tornano e gestisce gli utenti, tranne gli amministratori.
- **Amministratore:** tutto, comprese aziende e altri amministratori.

## Cosa ordinare
Manca = scorta + ordini dei clienti − giacenza − ordini del magazzino − ordini aperti di MasterBuy, arrotondato al lotto. "Ordinare entro" = data del primo cliente scoperto − tempo del fornitore − giorni di sicurezza. Il tempo è quello misurato se ci sono almeno 3 consegne complete, altrimenti quello della scheda articolo o dell'ultima offerta.

La merce arrivata va registrata **lo stesso giorno** qui e in MasterLogistic: finché manca uno dei due, il conto è sbagliato.

## Variabili
| Nome | A cosa serve |
|---|---|
| `DATABASE_URL` | database PostgreSQL di MasterBuy (non quello di MasterLedger) |
| `ADMIN`, `ANGELO` | password iniziali degli utenti `admin` (amministratore) e `Angelo` (direzione); poi si possono togliere |
| `LEDGER_URL`, `LEDGER_API_TOKEN` | indirizzo di MasterLedger e chiave uguale alla sua `FATTURE_API_TOKEN` |
| `LEDGER_DATABASE_URL` | solo la prima volta: database di MasterLedger da cui copiare fornitori, articoli, ordini ed entrate merci. Si usa solo se MasterBuy è vuoto, e in MasterLedger legge soltanto |
| `MASTERLOGISTIC_URL` | giacenze, impegni e date dei clienti: serve a "Cosa ordinare" |
| `ORDINI_API_TOKEN` | chiave con cui MasterLogistic legge gli ordini aperti (là `MASTERBUY_API_TOKEN`, con `MASTERBUY_URL`) |
| `SALESFLOW_URL`, `SALESFLOW_API_TOKEN` | scorte, lotti e tempi degli articoli, e archivio unico dei fornitori (`services/archivio.py`) (in SalesFlow la chiave si chiama `ACQUISTI_API_TOKEN`) |
| `IRONPRODUCTION_URL`, `IRONPRODUCTION_API_KEY` | carico in officina e magazzino di Iron Wood |
| `RFQ_SMTP_HOST`, `RFQ_SMTP_USERNAME`, `RFQ_SMTP_PASSWORD`, `RFQ_FROM_EMAIL` | invio delle richieste di offerta (facoltative) |
| `APP_NAME` | nome mostrato, per esempio `MasterProcurement`. Con un nome diverso da `MasterBuy` le aziende Iron non si creano |

## Avvio e prove
`sh start.sh` aggiorna il database e avvia. Test: `pip install -r requirements-dev.txt`, poi `python -m pytest`.
