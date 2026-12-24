from datetime import date, timedelta
from decimal import Decimal

import pytest

from extensions import db
from models import Company, EconomicSubject, GoodsReceipt, GoodsReceiptLine, Material, PurchaseOrder, PurchaseOrderLine
from services import approvvigionamento as ap
from services import logistic_client, salesflow_client

OGGI = date.today()


def fra(giorni):
    return (OGGI + timedelta(days=giorni)).strftime("%d/%m/%Y")


def articolo(codice="TUBO48", esistenza=0, scorta=0, ordinato=0, impegni=(), **k):
    impegnato = sum(q for _, q, _ in impegni)
    return {"codice": codice, "descrizione": codice, "fornitore": "Ferramenta Rossi", "esistenza": esistenza, "impegnato": impegnato,
            "ordinato": ordinato, "scorta_minima": scorta, "assemblato": False, "sottoscorta": max(scorta + impegnato - esistenza, 0),
            "impegni": [{"cliente": c, "conferma": c, "quantita": q, "data_consegna": d} for c, q, d in impegni], **k}


@pytest.fixture()
def mondo(app, monkeypatch):
    """Il magazzino e SalesFlow finti: si cambiano dal test."""
    app.config.update(MASTERLOGISTIC_URL="https://wms.test", SALESFLOW_URL="https://sf.test", SALESFLOW_API_TOKEN="x", ORDINI_API_TOKEN="chiave")
    stato = {"lista": [], "parametri": {}, "magazzino": {}}

    def leggi(cosa):
        def f(*a, **k):
            if isinstance(stato[cosa], Exception):
                raise stato[cosa]
            return stato[cosa]
        return f
    monkeypatch.setattr(logistic_client, "get_lista_fabbisogni", leggi("lista"))
    monkeypatch.setattr(logistic_client, "get_magazzino", leggi("magazzino"))
    monkeypatch.setattr(salesflow_client, "get_parametri", leggi("parametri"))
    monkeypatch.setattr(ap, "DURATA", -1)
    yield stato
    ap.dimentica()


def irse():
    return Company.query.filter_by(code="IRSE").one()


def ordine(qty=10, giorno=OGGI, arrivato=None, consegna=None, promessa=None, codice="TUBO48", azienda="IRSE", confermato=False):
    f, m = EconomicSubject.query.filter_by(code="F0001").one(), Material.query.filter_by(code=codice).one()
    a = Company.query.filter_by(code=azienda).one()
    n = PurchaseOrder.query.execution_options(tutte_le_aziende=True).count() + 1
    po = PurchaseOrder(doc_number=f"33{n:08d}", doc_date=giorno, economic_subject_id=f.id, company_id=a.id, delivery_due_date=consegna,
                       promised_date=promessa, confirmed=confermato,
                       lines=[PurchaseOrderLine(material_id=m.id, qty=qty, price=5, qty_received=qty if arrivato else 0)])
    db.session.add(po)
    db.session.flush()
    if arrivato:
        db.session.add(GoodsReceipt(doc_number=f"34{n:08d}", doc_date=arrivato, po_id=po.id, company_id=a.id,
                                    lines=[GoodsReceiptLine(po_line_id=po.lines[0].id, qty=qty)]))
    db.session.commit()
    return po


def riga(codice="TUBO48"):
    return next(r for r in ap.calcola(irse())["righe"] if r["codice"] == codice)


def test_non_fa_ricomprare_quello_gia_ordinato_qui(mondo):
    mondo["lista"] = [articolo(esistenza=5, scorta=10, impegni=[("Comune", 20, fra(30))])]
    assert riga()["manca"] == 25
    ordine(15)
    assert (riga()["manca"], riga()["nostri"]) == (10, 15)
    ordine(10, azienda="IRWD")
    assert riga()["manca"] == 10
    # il magazzino aggiornato conta già i nostri 15: non si sommano due volte
    mondo["lista"] = [articolo(esistenza=5, scorta=10, ordinato=18, ordinato_masterbuy=15, impegni=[("Comune", 20, fra(30))])]
    assert (riga()["altri_ordini"], riga()["manca"]) == (3, 7)


def test_entro_quando_e_per_chi(mondo):
    mondo["lista"] = [articolo(esistenza=5, impegni=[("Tardi", 4, fra(60)), ("Primo", 5, fra(10)), ("Secondo", 6, fra(30)), ("Boh", 1, "")])]
    mondo["parametri"] = {"TUBO48": {"supply_days": "12", "safety_lead_days": "3"}}
    r = riga()
    assert [c["cliente"] for c in r["scoperti"]] == ["Secondo", "Tardi", "Boh"]
    assert r["serve"] == OGGI + timedelta(days=30) and r["entro"] == OGGI + timedelta(days=15) and not r["ritardo"]
    mondo["parametri"]["TUBO48"]["supply_days"] = "40"
    assert riga()["ritardo"]


def test_scorta_e_lotto_vengono_da_salesflow(mondo):
    mondo["lista"] = [articolo(esistenza=5, scorta=5)]
    mondo["parametri"] = {"TUBO48": {"min_stock": "20", "reorder_lot": "6", "reorder_min": "10"}}
    assert (riga()["manca"], riga()["proposta"]) == (15, 18)
    # articolo che il magazzino considera a posto e non manda nella lista
    mondo["parametri"]["VITE8"] = {"min_stock": "100"}
    mondo["magazzino"] = {"VITE8": {"stock": 40, "ordinati": 10, "desc": "Vite", "scorta_minima": 5}}
    assert riga("VITE8")["manca"] == 50


def test_prodotto_assemblato_non_si_compra(mondo):
    mondo["lista"] = [articolo(impegni=[("Comune", 8, fra(5))], assemblato=True, sottoscorta=0)]
    mondo["parametri"] = {"TUBO48": {"min_stock": "20"}}
    assert riga()["manca"] == 0


def test_il_tempo_misurato_vince_solo_con_tre_consegne(mondo):
    mondo["lista"] = [articolo(impegni=[("Comune", 8, fra(50))])]
    mondo["parametri"] = {"TUBO48": {"supply_days": "7"}}
    for giorni in (20, 22):
        ordine(giorno=OGGI - timedelta(days=60), arrivato=OGGI - timedelta(days=60 - giorni))
    assert (riga()["giorni"], riga()["da_dove"]) == (7, "scheda articolo")
    ordine(giorno=OGGI - timedelta(days=60), arrivato=OGGI - timedelta(days=30))
    assert (riga()["giorni"], riga()["da_dove"]) == (22, "misurato sull'articolo")


def test_programmi_spenti(mondo, login):
    mondo["parametri"] = salesflow_client.SalesFlowError("SalesFlow non risponde")
    mondo["lista"] = [articolo(scorta=5)]
    assert ap.calcola(irse())["avvisi"] and riga()["manca"] == 5
    mondo["lista"] = logistic_client.LogisticError("Magazzino non raggiungibile")
    pagina = login.get("/acquisti/cosa-ordinare").get_data(as_text=True)
    assert "Magazzino non raggiungibile" in pagina and "Non manca niente" not in pagina
    assert login.get("/acquisti/ritardi").status_code == login.get("/mm/rfq").status_code == 200


def test_crea_un_ordine_per_fornitore_e_l_articolo_nuovo(mondo, login):
    a, b = EconomicSubject.query.filter(EconomicSubject.code.in_(["F0001", "F0002"])).order_by(EconomicSubject.code)
    dati = {"riga": ["1", "2", "3"]}
    for i, (codice, f, serve) in enumerate((("TUBO48", a, "2027-02-10"), ("NUOVO", a, "2027-02-01"), ("VITE8", b, "")), 1):
        dati |= {f"codice_{i}": codice, f"fornitore_{i}": f.id, f"qty_{i}": "4,5", f"prezzo_{i}": "2,10", f"serve_{i}": serve, f"descrizione_{i}": "D", f"um_{i}": "KG"}
    senza = dict(dati, fornitore_3="")
    login.post("/acquisti/cosa-ordinare", data=senza)
    assert PurchaseOrder.query.count() == 0 and Material.query.filter_by(code="NUOVO").count() == 0
    login.post("/acquisti/cosa-ordinare", data=dati)
    uno, due = PurchaseOrder.query.order_by(PurchaseOrder.id)
    assert (len(uno.lines), len(due.lines), uno.note, due.note) == (2, 1, "Serve entro il 01/02/2027", "")
    assert uno.lines[0].qty == Decimal("4.5") and uno.company.code == "IRSE"
    assert Material.query.filter_by(code="NUOVO").one().uom == "KG"


def test_oltre_il_castelletto_non_crea_niente(mondo, login):
    f = EconomicSubject.query.filter_by(code="F0001").one()
    f.credit_limit = 10
    db.session.commit()
    login.post("/acquisti/cosa-ordinare", data={"riga": "1", "codice_1": "TUBO48", "fornitore_1": f.id, "qty_1": "10", "prezzo_1": "5"})
    assert PurchaseOrder.query.count() == 0


def test_ritardi_e_clienti_coinvolti(mondo, login):
    mondo["lista"] = [articolo(esistenza=2, impegni=[("Comune A", 6, fra(5)), ("Comune B", 6, fra(40))])]
    tardi = ordine(4, consegna=OGGI - timedelta(days=3))
    dopo = ordine(20, consegna=OGGI + timedelta(days=50))
    nudo = ordine(1, codice="VITE8")
    stati = {r["riga"].po_id: (r["stato"], [c["cliente"] for c in r["clienti"]]) for r in ap.ritardi(irse())["righe"]}
    assert stati[tardi.id] == ("In ritardo di 3 giorni", ["Comune A"])
    assert stati[dopo.id] == ("Arriva dopo la consegna al cliente", ["Comune B"])
    assert stati[nudo.id][0] == "Senza data di consegna"
    assert "Comune B" in login.get("/acquisti/ritardi").get_data(as_text=True)


def test_la_data_promessa_resta_ferma(mondo, login):
    po = ordine(consegna=OGGI + timedelta(days=5))
    login.post(f"/logistics/ordini-fornitori/{po.id}/conferma")
    login.post(f"/logistics/ordini-fornitori/{po.id}/consegna", json={"data": fra(20)})
    db.session.expire_all()
    assert (po.promised_date, po.delivery_due_date) == (OGGI + timedelta(days=5), OGGI + timedelta(days=20))


def test_pagella(mondo):
    ieri = OGGI - timedelta(days=1)
    ordine(giorno=OGGI - timedelta(days=11), arrivato=ieri, consegna=ieri, promessa=ieri - timedelta(days=4))
    ordine(giorno=OGGI - timedelta(days=11), arrivato=ieri, consegna=ieri)
    v, = ap.pagella(irse())
    assert (v["tempo"], v["puntualita"], v["ritardo_medio"]) == (10, 50, 4)


def test_ordini_aperti_per_il_magazzino(mondo, app):
    ordine(10, consegna=date(2027, 1, 10))
    ordine(10, codice="VITE8")          # non va in magazzino
    ordine(10, azienda="IRWD")          # altra azienda
    ordine(10, arrivato=OGGI)           # già arrivato
    c = app.test_client()
    assert c.get("/api/ordini-aperti").status_code == 401
    r = c.get("/api/ordini-aperti", headers={"Authorization": "Bearer chiave"}).get_json()["righe"]
    assert [(x["codice"], Decimal(x["qta"]), x["data_consegna"], x["fornitore"]) for x in r] == [("TUBO48", 10, "10/01/2027", "Ferramenta Rossi")]
    app.config["ORDINI_API_TOKEN"] = ""
    assert c.get("/api/ordini-aperti", headers={"Authorization": "Bearer "}).status_code == 503
