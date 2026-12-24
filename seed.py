"""seed.py — dati di partenza, a ogni avvio. Si può ripetere senza danni."""
import os
from decimal import Decimal

from flask import current_app

from extensions import db
from models import Company, PaymentTerm, PaymentTermInstallment
from services import importa_ledger
from services.accessi import prepara_utenti

SEDE = {"regime_fiscale": "RF01", "indirizzo": "Strada Tiberina Nord, 483", "cap": "06134", "comune": "Perugia",
        "provincia": "PG", "nazione": "IT", "codice_destinatario": "0000000"}
AZIENDE_IRON = [("IRSE", "Iron Segnaletica Srls", "03841450541"), ("IRWD", "Ironwood Srls", "03614490542"),
                ("IRAA", "Iron Appalti Srl", "03909660544")]
T = Decimal
TERMINI = [  # codice, descrizione, tipo, [(percentuale, giorni, fine mese)]
    ("NETTO30", "Netto 30 giorni data fattura", "BONIFICO", [(T(100), 30, False)]),
    ("NETTO60", "Netto 60 giorni data fattura", "BONIFICO", [(T(100), 60, False)]),
    ("RIBA6090", "Ri.Ba. 60/90 gg data fattura fine mese", "RIBA", [(T(50), 60, True), (T(50), 90, True)]),
    ("RIBA30609", "Ri.Ba. 30/60/90 gg data fattura fine mese", "RIBA",
     [(T("33.34"), 30, True), (T("33.33"), 60, True), (T("33.33"), 90, True)]),
]


def run_seed():
    prepara_utenti(os.environ)
    # Le aziende Iron solo in MasterBuy: altrove si aggiungono dalla pagina Aziende.
    if current_app.config["APP_NAME"] == "MasterBuy":
        for code, nome, piva in AZIENDE_IRON:
            if not Company.query.filter(db.or_(Company.code == code, Company.piva == piva)).first():
                db.session.add(Company(code=code, name=nome, piva=piva, codice_fiscale=piva, **SEDE))
    if not PaymentTerm.query.first():
        for code, descrizione, tipo, rate in TERMINI:
            db.session.add(PaymentTerm(code=code, description=descrizione, payment_type=tipo, installments=[
                PaymentTermInstallment(numero_rata=n, percentuale=p, giorni=g, fine_mese=fm)
                for n, (p, g, fm) in enumerate(rate, 1)]))
    db.session.commit()

    url = os.environ.get("LEDGER_DATABASE_URL", "").strip()
    if url and importa_ledger.vuoto():
        try:
            print("Acquisti portati da MasterLedger:", importa_ledger.importa(url))
        except Exception as e:  # il programma parte lo stesso e riprova al prossimo avvio
            print("Acquisti NON portati da MasterLedger:", type(e).__name__)
