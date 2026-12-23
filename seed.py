"""seed.py — dati minimi di partenza di MasterBuy (idempotente)."""
import os
from decimal import Decimal
from extensions import db
from models import (
    Account, User, CostCenter, Company,
    DocumentSequence, 
    PaymentTerm, PaymentTermInstallment,
)


ACCOUNTS = [
    # code,     name,                                   type,                    cost_relevant, co_type
    ("150000", "Magazzino Materie Prime e Merci",        "patrimoniale_attivo",   False, None),
    ("152000", "Magazzino Blocco Qualità",                "patrimoniale_attivo",   False, None),
    ("155000", "Magazzino Semilavorati",                  "patrimoniale_attivo",   False, None),
    ("160000", "Magazzino Prodotti Finiti",                "patrimoniale_attivo",   False, None),
    ("140000", "Crediti v/Clienti (AR)",                   "patrimoniale_attivo",   False, None),
    ("141000", "Fatture da Emettere",                       "patrimoniale_attivo",   False, None),
    ("154000", "IVA a Credito",                             "patrimoniale_attivo",   False, None),
    ("180000", "Banca c/c",                                 "patrimoniale_attivo",   False, None),
    ("200000", "Cespiti — Impianti e Macchinari",           "patrimoniale_attivo",   False, None),
    ("210000", "Debiti v/Fornitori (AP)",                   "patrimoniale_passivo",  False, None),
    ("170000", "IVA a Debito",                              "patrimoniale_passivo",  False, None),
    ("018000", "Fondo Ammortamento",                        "patrimoniale_passivo",  False, None),
    ("590000", "Perdite su Magazzino (Scarti)",              "costo",                 True,  "COST"),
    ("400000", "Costi per Materie Prime e Consumo",          "costo",                 True,  "COST"),
    ("520000", "Ammortamenti",                               "costo",                 True,  "COST"),
    ("620000", "Costi di Manutenzione",                      "costo",                 True,  "COST"),
    ("640000", "Costi di Trasporto",                          "costo",                 True,  "COST"),
    # Conto ricavi vendita beni (Carpenteria + Commercializzati — sono
    # comunque vendita di prodotti, non prestazioni). Servizi (Saldatura
    # Conto Terzi, Gestione Cantieri) vanno invece sul 4010 qui sotto —
    # distinzione richiesta dal bilancio civilistico (voce A1 vs A1bis del
    # Conto Economico). La profittabilità PER ASA si legge dal Centro di
    # Costo/Ricavo assegnato a ogni articolo (vedi CostCenter più sotto),
    # non da altri conti: aggiungere una nuova ASA non tocca mai il piano
    # dei conti, solo l'anagrafica centri di costo.
    ("4000",   "Ricavi Vendita Prodotti",                     "ricavo",                True,  "REVENUE"),
    ("4010",   "Ricavi Prestazioni di Servizi",                "ricavo",                True,  "REVENUE"),
    ("450000", "Costo del Venduto",                           "costo",                 True,  "COST"),
    ("165000", "Ricevimenti da fatturare (EM/RF)",            "patrimoniale_passivo",  False, None),
    # Acconti da Clienti: passività, NON ricavo. Il ricavo si riconosce solo
    # alla consegna (DDT/PGI), non quando arriva l'acconto — è denaro
    # ricevuto in anticipo di una prestazione non ancora eseguita.
    ("166000", "Acconti da Clienti",                          "patrimoniale_passivo",  False, None),
    ("430000", "Variazione Rimanenze Prodotti Finiti",         "ricavo",                True,  "REVENUE"),
    ("460000", "Varianza Prezzo Materiali",                    "costo",                 True,  "COST"),
    ("461000", "Varianza Materiali (Produzione)",               "costo",                 True,  "COST"),
    ("462000", "Varianza Manodopera (Produzione)",              "costo",                 True,  "COST"),
    ("463000", "Varianza Overhead (Produzione)",                "costo",                 True,  "COST"),
    # I 4 conti seguenti esistevano già nel DB (inseriti dalla migrazione
    # 6g7h8i9j0k1l_commesse_wip_rfq.py con INSERT diretto, non da questo
    # seed) — li esplicito anche qui perché seed.py resti la fonte di
    # verità COMPLETA del piano dei conti: sono quelli che reggono il ciclo
    # MIGO (Entrata Merci)/MIRO (Verifica Fattura) e il costo standard con
    # varianze di produzione (vedi blueprints/mm, blueprints/operations).
    ("157000", "Produzione in Corso (WIP)",                     "patrimoniale_attivo",  False, None),
    ("464000", "Varianza di Produzione",                         "costo",                True,  "COST"),
    ("472000", "Manodopera Diretta Assorbita",                   "ricavo",                True,  "REVENUE"),
    ("473000", "Overhead Industriali Assorbiti",                 "ricavo",                True,  "REVENUE"),

    # ── Estensione piano dei conti "standard IRON APPALTI" ──────────
    # Aggiunta a supporto di: 1) Prima Nota manuale/AI per i documenti
    # che NON passano da un ciclo automatico (utenze, notule, rimborsi,
    # assestamenti di fine anno); 2) modulo Paghe (vedi PayrollAccountConfig
    # più sotto, obbligatorio perché il modulo Paghe funzioni).
    ("100000", "Cassa Contanti",                              "patrimoniale_attivo",   False, None),
    ("190000", "Crediti v/Erario c/IVA (credito da riportare)", "patrimoniale_attivo", False, None),
    ("191000", "Risconti Attivi",                              "patrimoniale_attivo",   False, None),
    ("192000", "Fatture da Emettere",                          "patrimoniale_attivo",   False, None),

    ("220000", "Debiti v/Professionisti",                      "patrimoniale_passivo",  False, None),
    ("221000", "Debiti v/Erario c/Ritenute su Compensi Professionali", "patrimoniale_passivo", False, None),
    ("222000", "Debiti v/Dipendenti c/Retribuzioni",           "patrimoniale_passivo",  False, None),
    ("223000", "Debiti v/INPS",                                "patrimoniale_passivo",  False, None),
    ("224000", "Debiti Tributari — Ritenute Lavoro Dipendente", "patrimoniale_passivo", False, None),
    ("225000", "Debiti Tributari per Imposte dell'Esercizio (IRES/IRAP)", "patrimoniale_passivo", False, None),
    ("226000", "TFR — Fondo Trattamento di Fine Rapporto",     "patrimoniale_passivo",  False, None),
    ("227000", "Ratei Passivi",                                "patrimoniale_passivo",  False, None),
    ("228000", "Fatture da Ricevere",                          "patrimoniale_passivo",  False, None),
    ("229000", "Fondo Svalutazione Crediti",                   "patrimoniale_passivo",  False, None),

    ("300000", "Capitale Sociale",                             "patrimoniale_passivo",  False, None),
    ("301000", "Riserva Legale",                               "patrimoniale_passivo",  False, None),
    ("302000", "Utili Portati a Nuovo",                        "patrimoniale_passivo",  False, None),
    ("303000", "Utile d'Esercizio",                             "patrimoniale_passivo",  False, None),
    ("304000", "Perdita d'Esercizio",                           "patrimoniale_attivo",   False, None),

    ("610000", "Costi per Lavorazioni e Subappalti",            "costo",                 True,  "COST"),
    ("645000", "Costi Telefonici e Trasmissione Dati",           "costo",                 True,  "COST"),
    ("646000", "Costi per Energia Elettrica",                    "costo",                 True,  "COST"),
    ("647000", "Premi Assicurativi",                             "costo",                 True,  "COST"),
    ("648000", "Interessi Passivi Bancari",                      "costo",                 True,  "COST"),
    ("650000", "Compensi a Professionisti",                      "costo",                 True,  "COST"),
    ("651000", "Rimborsi Spese a Dipendenti e Collaboratori",     "costo",                 True,  "COST"),
    ("652000", "Abbuoni Attivi Concessi a Clienti (Fase 3, pagamenti parziali)", "costo",   True,  "COST"),
    ("452000", "Abbuoni Passivi Ottenuti da Fornitori (Fase 3, pagamenti parziali)", "ricavo", True, "REVENUE"),
    ("660000", "Salari e Stipendi",                               "costo",                 True,  "COST"),
    ("661000", "Oneri Sociali (INPS/INAIL a carico azienda)",     "costo",                 True,  "COST"),
    ("662000", "Accantonamento TFR",                             "costo",                 True,  "COST"),
    ("663000", "Svalutazione Crediti",                           "costo",                 True,  "COST"),
    ("664000", "Imposte sul Reddito d'Esercizio (IRES/IRAP)",     "costo",                 True,  "COST"),

    # ── Estensione: conti degli Schemi 1-13 (Prima Nota libera / Sezione 13
    # Rettifiche) — services/classificazione_operazioni.py e
    # services/rettifiche_operazioni.py referenziano questi codici, presi dal
    # piano dei conti REALE del commercialista (~795 conti), mai importato
    # finora in questo seed. ATTENZIONE: qui sotto tipo/nome sono stati
    # DEDOTTI automaticamente dal nome e dal verso (Dare/Avere) usati negli
    # schemi, NON confermati riga per riga dal commercialista — usarli come
    # base di lavoro, non come piano dei conti definitivo. Verificare prima
    # di un vero go-live con dati reali.
    ("013203",   "Costi per migliorie beni di terzi",       "costo",                  True, "COST"),
    ("014003",   "Macchinari specifici",                    "patrimoniale_attivo",    False, None),
    ("014303",   "F.do amm. macchinari specifici",          "patrimoniale_passivo",   False, None),
    ("014401",   "F.do sval. impianti generici (o coppia coerente col bene)","patrimoniale_attivo",    False, None),
    ("015700",   "Crediti v/controllate entro es.",         "patrimoniale_attivo",    False, None),
    ("015750",   "Crediti v/controllate oltre es.",         "patrimoniale_attivo",    False, None),
    ("016301",   "Depositi cauz. a fornitori",              "costo",                  True, "COST"),
    ("017001",   "Rim. materie prime (finali, per categoria)","costo",                  True, "COST"),
    ("017301",   "Rim. lavori in corso su ordin.",          "costo",                  True, "COST"),
    ("017401",   "Rim. merci per la vendita (o categoria verificata)","costo",                  True, "COST"),
    ("030001",   "F.do sval.cred.v/clienti/breve",          "costo",                  True, "COST"),
    ("030354",   "Cred. erario c/iva da compens. (saldo, se iva a credito)","patrimoniale_passivo",   False, None),
    ("030393",   "Ires da compensare (o il credito usato: 030364 inps, 030354 iva...)","patrimoniale_attivo",    False, None),
    ("030552",   "Forn. nota accr. da ricevere",            "costo",                  True, "COST"),
    ("030553",   "Crediti commerciali diversi (solo se è il credito in valuta specifico)","patrimoniale_attivo",    False, None),
    ("032003",   "Intesa San Paolo c/c",                    "patrimoniale_attivo",    False, None),
    ("032004",   "PayPal",                                  "patrimoniale_attivo",    False, None),
    ("032601",   "Cassa Contanti (Iron Appalti)",           "patrimoniale_attivo",    False, None),
    ("032701",   "Ratei attivi",                            "costo",                  True, "COST"),
    ("032801",   "Risconti attivi",                         "costo",                  True, "COST"),
    ("032802",   "Canoni anticipati leasing",               "patrimoniale_attivo",    False, None),
    ("032804",   "Clienti c/fatture da emettere",           "patrimoniale_attivo",    False, None),
    ("033301",   "Riserva legale (o 033501 riserva straordinaria)","patrimoniale_passivo",   False, None),
    ("033502",   "Versam.in conto aumen.capitale (o 033503 copertura perdite)","patrimoniale_passivo",   False, None),
    ("033621",   "Utili esercizi precedenti",               "costo",                  True, "COST"),
    ("033651",   "Utile d'esercizio",                       "patrimoniale_passivo",   False, None),
    ("034102",   "F.do imposte differite",                  "costo",                  True, "COST"),
    ("034205",   "F.do controversie legali (utilizzo)",     "costo",                  True, "COST"),
    ("034301",   "F.do tratt.fine rapp. tfr",               "patrimoniale_passivo",   False, None),
    ("044001",   "Fatture da ricevere a breve",             "patrimoniale_passivo",   False, None),
    ("044202",   "Effetti Passivi",                         "patrimoniale_passivo",   False, None),
    ("044401",   "Debiti a breve v/controllate",            "patrimoniale_passivo",   False, None),
    ("044430",   "Debiti a lungo v/controllate",            "patrimoniale_passivo",   False, None),
    ("044604",   "Debito iva da versare (saldo, se iva a debito)","patrimoniale_passivo",   False, None),
    ("044610",   "Debito irap a saldo",                     "patrimoniale_passivo",   False, None),
    ("044614",   "Debito ires a saldo",                     "patrimoniale_passivo",   False, None),
    ("044692",   "Debiti v/INPS c/contributi",              "patrimoniale_passivo",   False, None),
    ("044902",   "Debiti v/inail",                          "patrimoniale_passivo",   False, None),
    ("044915",   "Debiti v/Cassa Edile",                    "patrimoniale_passivo",   False, None),
    ("044960",   "Debiti v/Fondo TFR Alleanza Previdenza",  "patrimoniale_passivo",   False, None),
    ("045001",   "Debiti v/Erario c/IVA",                   "patrimoniale_passivo",   False, None),
    ("045005",   "Iva acquisti",                            "patrimoniale_attivo",     False, None),
    ("045006",   "Iva vendite",                             "costo",                  True, "COST"),
    ("045202",   "Clienti nota accr. da emettere (totale)", "costo",                  True, "COST"),
    ("045501",   "Ratei passivi",                           "costo",                  True, "COST"),
    ("045551",   "Risconti passivi",                        "costo",                  True, "COST"),
    ("050501",   "Rim.fin.in corso su ordinaz.",            "costo",                  True, "COST"),
    ("050702",   "Affitti attivi",                          "costo",                  True, "COST"),
    ("051609",   "Resi su vendite (o 057039 sconti su vendite, per sconti)","costo",                  True, "COST"),
    ("051802",   "Prestazioni di servizi",                  "costo",                  True, "COST"),
    ("054002",   "Merci c/acquisti (imponibile)",           "costo",                  True, "COST"),
    ("054607",   "Multe e Sanzioni (indeducibile)",         "costo",                  True, "COST"),
    ("055007",   "Manut.e rip. su beni di prop.",           "costo",                  True, "COST"),
    ("055305",   "Costo di competenza documentato",         "costo",                  True, "COST"),
    ("055307",   "Altre utenze (o il conto errato effettivamente usato)","costo",                  True, "COST"),
    ("056002",   "Affitti passivi (o costo pluriperiodale coerente)","costo",                  True, "COST"),
    ("056003",   "Canoni leasing iva deducibile",           "costo",                  True, "COST"),
    ("056201",   "Contributi inps (costi - oneri sociali)", "costo",                  True, "COST"),
    ("056202",   "Oneri per contributi inail",              "costo",                  True, "COST"),
    ("056242",   "Accant. tfr dell'anno",                   "patrimoniale_passivo",   False, None),
    ("056550",   "Svalutaz. beni ammortizzabili",           "costo",                  True, "COST"),
    ("056602",   "Altre svalutazioni",                      "costo",                  True, "COST"),
    ("056801",   "Rim. fin. materie prime",                 "costo",                  True, "COST"),
    ("057019",   "Imposte di Bollo",                        "costo",                  True, "COST"),
    ("057036",   "Iva indetr. pro-rata (o il costo originario pertinente)","costo",                  True, "COST"),
    ("065401",   "Arrotondamenti attivi",                   "costo",                  True, "COST"),
    ("065404",   "Interessi attivi c/c bancari",            "patrimoniale_attivo",    False, None),
    ("070005",   "Interessi passivi c/c bancari",           "patrimoniale_attivo",    False, None),
    ("070009",   "Arrotondamenti passivi",                  "costo",                  True, "COST"),
    ("070010",   "Perdite su cambi (se perdita)",           "costo",                  True, "COST"),
    ("070018",   "Commissioni e Oneri Bancari",             "costo",                  True, "COST"),
    ("070500",   "Interessi Passivi su Pagamenti Rateali",  "costo",                  True, "COST"),
    ("072551",   "Rival.crediti attivo circol.",            "patrimoniale_attivo",    False, None),
    ("075000",   "Plusv. da alien. immobilizz. (se plusvalenza)","patrimoniale_attivo",    False, None),
    ("080000",   "Minusval.alienazione immobil. (se minusvalenza)","patrimoniale_attivo",    False, None),
    ("090005",   "Ires dell'esercizio",                     "costo",                  True, "COST"),
    ("090006",   "Irap dell'esercizio",                     "costo",                  True, "COST"),
]


def run_seed():
    # ── Piano dei Conti ──────────────────────────────────────────
    for code, name, acc_type, co_rel, co_type in ACCOUNTS:
        if not Account.query.filter_by(code=code).first():
            db.session.add(Account(
                code=code, name=name, account_type=acc_type,
                cost_relevant=co_rel, cost_relevant_type=co_type,
            ))

    # ── Numerazione documenti ────────────────────────────────────
    sequences = [
        ("SA", "10"), ("KR", "19"), ("DR", "14"), ("KZ", "15"),
        ("DZ", "16"), ("Cespiti", "20"), ("AF", "21"),
        ("QT", "30"), ("OR", "31"), ("DL", "32"), ("OA", "33"), ("GR", "34"),
        ("RFQ", "35"), ("PG", "22"),
    ]
    for doc_type, prefix in sequences:
        if not DocumentSequence.query.filter_by(doc_type=doc_type).first():
            db.session.add(DocumentSequence(doc_type=doc_type, prefix=prefix, current_number=0))

    # ── Primo utente: solo da variabili d'ambiente, nessuna password nel codice ──
    nome, password = os.environ.get("ADMIN_USERNAME"), os.environ.get("ADMIN_PASSWORD")
    if nome and password and not User.query.filter_by(username=nome).first():
        u = User(username=nome, full_name=nome, role="commercialista", portal="ledger")
        u.set_password(password)
        db.session.add(u)

    # ── Centri di costo ──────────────
    if not CostCenter.query.filter_by(code="CC-AMM-01").first():
        db.session.add(CostCenter(code="CC-AMM-01", name="Amministrazione"))
    if not CostCenter.query.filter_by(code="CC-PROD-01").first():
        db.session.add(CostCenter(code="CC-PROD-01", name="Produzione"))
    if not CostCenter.query.filter_by(code="CC-VEND-01").first():
        db.session.add(CostCenter(code="CC-VEND-01", name="Vendite"))
    if not CostCenter.query.filter_by(code="CC-ACQ-01").first():
        db.session.add(CostCenter(code="CC-ACQ-01", name="Acquisti e Logistica Post-Vendita"))
    if not CostCenter.query.filter_by(code="CC-DIR-01").first():
        db.session.add(CostCenter(code="CC-DIR-01", name="Direzione"))
    # Indiretti di produzione: due persone diverse, non spalmate su un
    # unico centro — una segue solo Falegnameria, l'altra segue insieme
    # Realizzazione Stelle/Saldatura Manuale e Carpenteria.
    if not CostCenter.query.filter_by(code="CC-INDFALE-01").first():
        db.session.add(CostCenter(code="CC-INDFALE-01", name="Indiretto Produzione — Falegnameria"))
    if not CostCenter.query.filter_by(code="CC-INDCARP-01").first():
        db.session.add(CostCenter(code="CC-INDCARP-01", name="Indiretto Produzione — Stelle/Saldatura Manuale/Carpenteria"))
    db.session.flush()

    # ── Centri di Ricavo ASA (linea di business) ────────────────
    # Ognuno porta con sé il conto ricavi giusto (CostCenter.revenue_account_id):
    # Carpenteria/Falegnameria/Commercializzati/Stelle sono vendita di beni
    # (4000), Saldatura/Gestione Cantieri sono prestazioni di servizi
    # (4010). Un articolo classificato con uno di questi
    # (Material.revenue_center_id) eredita conto + centro in automatico in
    # Fatturazione DDT.
    acc_4000 = Account.query.filter_by(code="4000").first()
    acc_4010 = Account.query.filter_by(code="4010").first()
    for code, name, acc in [
        ("CC-CARP-01", "Carpenteria", acc_4000),
        ("CC-FALE-01", "Falegnameria", acc_4000),
        ("CC-COMM-01", "Commercializzati", acc_4000),
        ("CC-STELLE-01", "Realizzazione Stelle e Saldatura Manuale", acc_4000),
        ("CC-SALD-01", "Saldatura Conto Terzi", acc_4010),
        ("CC-CANT-01", "Gestione Cantieri", acc_4010),
    ]:
        cc = CostCenter.query.filter_by(code=code).first()
        if cc is None:
            db.session.add(CostCenter(code=code, name=name, revenue_account_id=acc.id if acc else None))
        elif cc.revenue_account_id is None and acc is not None:
            cc.revenue_account_id = acc.id

    # ── Piano dei conti CANONICO configurabile (Fase 1, progettazione parti
    # mancanti punto 0) — default che puntano ESATTAMENTE ai codici già in
    # uso oggi in AP/AR/GL/Cespiti. Nessun comportamento cambia con questo
    # seed: cambia solo che ora il codice è centralizzato qui invece che
    # sparso in ogni blueprint. Quando arriverà la mappatura reale approvata
    # dal commercialista, si aggiornano queste righe in un solo posto.
    db.session.flush()  # serve avere gli Account già persistiti per risolvere account_id
    from models import AccountMapping
    ACCOUNT_MAPPING_DEFAULTS = [
        # concept_key,              codice conto attuale, etichetta,                          categoria
        ("banca_principale",        "180000", "Banca c/c",                              "banca"),
        ("iva_credito",             "154000", "IVA a Credito (acquisti)",                "iva"),
        ("iva_debito",              "170000", "IVA a Debito (vendite)",                  "iva"),
        ("crediti_clienti",         "140000", "Crediti v/Clienti (AR)",                  "clienti_fornitori"),
        ("fatture_da_emettere",     "141000", "Fatture da Emettere",                     "clienti_fornitori"),
        ("debiti_fornitori",        "210000", "Debiti v/Fornitori (AP)",                 "clienti_fornitori"),
        ("cespiti_impianti",        "200000", "Cespiti — Impianti e Macchinari",         "cespiti"),
        ("ammortamenti_costo",      "520000", "Ammortamenti (costo)",                    "cespiti"),
        ("fondo_ammortamento",      "018000", "Fondo Ammortamento",                      "cespiti"),
        ("ritenute_professionisti", "221000", "Debiti v/Erario c/Ritenute su Compensi Professionali", "iva"),
        ("abbuoni_attivi",          "652000", "Abbuoni Attivi Concessi a Clienti",       "pagamenti"),
        ("abbuoni_passivi",         "452000", "Abbuoni Passivi Ottenuti da Fornitori",   "pagamenti"),
    ]
    for concept_key, code, label, category in ACCOUNT_MAPPING_DEFAULTS:
        if not AccountMapping.query.filter_by(concept_key=concept_key).first():
            acc = Account.query.filter_by(code=code).first()
            if acc:
                db.session.add(AccountMapping(concept_key=concept_key, account_id=acc.id,
                                              label=label, category=category))

    # ── Gestione multi-azienda (Fase 1) — Iron Segnaletica (l'azienda già
    # gestita da tutto il resto di questo file) e Iron Wood (P.IVA
    # separata, propria numerazione documenti e propria Fatturazione
    # Elettronica — Fase 3). Dati fiscali SEGNAPOSTO, come già per
    # fe_denominazione più sopra: da correggere in Anagrafica Aziende con
    # i dati reali prima di un uso fiscale vero.
    if not Company.query.filter_by(code="IRSE").first():
        db.session.add(Company(
            code="IRSE", name="Iron Segnaletica", 
            regime_fiscale="RF01", indirizzo="Via delle Officine 1", cap="20100",
            comune="Milano", provincia="MI", nazione="IT", codice_destinatario="0000000",
            pec_destinatario="ironsegnaletica@pec.it",
        ))
    if not Company.query.filter_by(code="IRWD").first():
        db.session.add(Company(
            code="IRWD", name="Ironwood Srls", piva="03614490542", codice_fiscale="03614490542",
            regime_fiscale="RF01", indirizzo="Strada Tiberina Nord, 483", cap="06134",
            comune="Perugia", provincia="PG", nazione="IT", codice_destinatario="0000000",
            pec_destinatario="pec@pec.ironwoodpg.it",
        ))

    # ── Termini di Pagamento strutturati (calcolano DAVVERO le scadenze,
    # a differenza di EconomicSubject.payment_terms testuale) — set di
    # base, comuni nella pratica commerciale italiana.
    if not PaymentTerm.query.filter_by(code="NETTO30").first():
        t = PaymentTerm(code="NETTO30", description="Netto 30 giorni data fattura", payment_type="BONIFICO")
        db.session.add(t)
        db.session.flush()
        db.session.add(PaymentTermInstallment(payment_term_id=t.id, numero_rata=1, percentuale=100, giorni=30, fine_mese=False))
    if not PaymentTerm.query.filter_by(code="NETTO60").first():
        t = PaymentTerm(code="NETTO60", description="Netto 60 giorni data fattura", payment_type="BONIFICO")
        db.session.add(t)
        db.session.flush()
        db.session.add(PaymentTermInstallment(payment_term_id=t.id, numero_rata=1, percentuale=100, giorni=60, fine_mese=False))
    if not PaymentTerm.query.filter_by(code="RIBA6090").first():
        t = PaymentTerm(code="RIBA6090", description="Ri.Ba. 60/90 gg data fattura fine mese", payment_type="RIBA")
        db.session.add(t)
        db.session.flush()
        db.session.add(PaymentTermInstallment(payment_term_id=t.id, numero_rata=1, percentuale=50, giorni=60, fine_mese=True))
        db.session.add(PaymentTermInstallment(payment_term_id=t.id, numero_rata=2, percentuale=50, giorni=90, fine_mese=True))
    if not PaymentTerm.query.filter_by(code="RIBA30609").first():
        t = PaymentTerm(code="RIBA30609", description="Ri.Ba. 30/60/90 gg data fattura fine mese", payment_type="RIBA")
        db.session.add(t)
        db.session.flush()
        db.session.add(PaymentTermInstallment(payment_term_id=t.id, numero_rata=1, percentuale=Decimal("33.34"), giorni=30, fine_mese=True))
        db.session.add(PaymentTermInstallment(payment_term_id=t.id, numero_rata=2, percentuale=Decimal("33.33"), giorni=60, fine_mese=True))
        db.session.add(PaymentTermInstallment(payment_term_id=t.id, numero_rata=3, percentuale=Decimal("33.33"), giorni=90, fine_mese=True))

    db.session.commit()

