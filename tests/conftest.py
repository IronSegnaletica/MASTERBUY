import pytest
from flask import g

from app import create_app
from config import Config
from extensions import db
from models import Company, EconomicSubject, Material, User


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = False
    SECRET_KEY = "test-secret"
    LEDGER_URL = LEDGER_API_TOKEN = MASTERLOGISTIC_URL = IRONPRODUCTION_URL = SALESFLOW_URL = SALESFLOW_API_TOKEN = ORDINI_API_TOKEN = ""


@pytest.fixture()
def app():
    app = create_app(TestConfig)
    # I test tengono aperto un solo contesto: l'utente va riletto a ogni richiesta.
    app.before_request_funcs[None].insert(0, lambda: g.pop("_login_user", None) and None)
    with app.app_context():
        db.create_all()
        for nome, ruolo in (("capo", "commercialista"), ("angelo", "direzione"), ("ufficio", "operatore")):
            u = User(username=nome, full_name=nome.capitalize(), role=ruolo)
            u.set_password("cartello-giallo-7")
            db.session.add(u)
        db.session.add_all([
            Company(code="IRSE", name="Iron Segnaletica Srls", piva="03841450541", codice_fiscale="03841450541"),
            Company(code="IRWD", name="Ironwood Srls", piva="03614490542", codice_fiscale="03614490542"),
            EconomicSubject(code="F0001", name="Ferramenta Rossi", is_supplier=True, piva="01234567890"),
            EconomicSubject(code="F0002", name="Altro Fornitore", is_supplier=True, piva="09876543210"),
            Material(code="TUBO48", description="Tubo zincato 48", standard_cost=5, purchase_destination="wms"),
            Material(code="VITE8", description="Vite M8", standard_cost="0.10", purchase_destination="nessuno")])
        db.session.commit()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def entra(app):
    def come(nome, azienda="IRSE"):
        c = app.test_client()
        c.post("/auth/login", data={"username": nome, "password": "cartello-giallo-7"})
        if azienda:
            c.post("/aziende/scegli", data={"company_id": Company.query.filter_by(code=azienda).one().id})
        return c
    return come


@pytest.fixture()
def login(entra):
    return entra("capo")


def xml_fattura(numero="55", righe=(("TUBO48", "Tubo zincato 48", 10, "5.00"),), tipo="TD01", piva="01234567890",
                cessionario="03841450541", ordine=None, data="2026-12-20"):
    det, tot = "", 0
    for n, (cod, descr, q, p) in enumerate(righe, 1):
        imp = round(float(q) * float(p), 2)
        tot += imp
        codice = f"<CodiceArticolo><CodiceTipo>Fornitore</CodiceTipo><CodiceValore>{cod}</CodiceValore></CodiceArticolo>" if cod else ""
        det += (f"<DettaglioLinee><NumeroLinea>{n}</NumeroLinea>{codice}<Descrizione>{descr}</Descrizione><Quantita>{q}</Quantita>"
                f"<PrezzoUnitario>{p}</PrezzoUnitario><PrezzoTotale>{imp:.2f}</PrezzoTotale><AliquotaIVA>22.00</AliquotaIVA></DettaglioLinee>")
    oa = f"<DatiOrdineAcquisto><IdDocumento>{ordine}</IdDocumento></DatiOrdineAcquisto>" if ordine else ""
    return f"""<?xml version="1.0" encoding="UTF-8"?><p:FatturaElettronica xmlns:p="http://ivaservizi.agenziaentrate.gov.it/docs/xsd/fatture/v1.2" versione="FPR12">
<FatturaElettronicaHeader><DatiTrasmissione><CodiceDestinatario>0000000</CodiceDestinatario></DatiTrasmissione>
<CedentePrestatore><DatiAnagrafici><IdFiscaleIVA><IdPaese>IT</IdPaese><IdCodice>{piva}</IdCodice></IdFiscaleIVA><Anagrafica><Denominazione>Ferramenta Rossi</Denominazione></Anagrafica></DatiAnagrafici><Sede><Indirizzo>Via Roma 1</Indirizzo><CAP>06100</CAP><Comune>Perugia</Comune><Provincia>PG</Provincia><Nazione>IT</Nazione></Sede></CedentePrestatore>
<CessionarioCommittente><DatiAnagrafici><IdFiscaleIVA><IdPaese>IT</IdPaese><IdCodice>{cessionario}</IdCodice></IdFiscaleIVA><Anagrafica><Denominazione>Cliente</Denominazione></Anagrafica></DatiAnagrafici></CessionarioCommittente></FatturaElettronicaHeader>
<FatturaElettronicaBody><DatiGenerali><DatiGeneraliDocumento><TipoDocumento>{tipo}</TipoDocumento><Divisa>EUR</Divisa><Data>{data}</Data><Numero>{numero}</Numero></DatiGeneraliDocumento>{oa}</DatiGenerali>
<DatiBeniServizi>{det}<DatiRiepilogo><AliquotaIVA>22.00</AliquotaIVA><ImponibileImporto>{tot:.2f}</ImponibileImporto><Imposta>{tot * .22:.2f}</Imposta></DatiRiepilogo></DatiBeniServizi></FatturaElettronicaBody></p:FatturaElettronica>""".encode()
