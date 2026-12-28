import io

import pytest

from conftest import xml_fattura
from extensions import db
from models import EconomicSubject, GoodsReceipt, Material, PurchaseOrder, SupplierInvoice, User
from services import fatture as sf
from services import ledger_client as ledger


def ordina(c, qty="10", prezzo="5", codice="TUBO48", **k):
    r = c.post("/mm/purchase-orders", data={"vendor_id": EconomicSubject.query.filter_by(code="F0001").one().id, "doc_date": "2026-12-01",
               "material_id_1": Material.query.filter_by(code=codice).one().id, "qty_1": qty, "price_1": prezzo, **k})
    db.session.expire_all()
    return PurchaseOrder.query.order_by(PurchaseOrder.id.desc()).first() if r.status_code == 302 else r.get_data(as_text=True)


def arriva(c, po, qty):
    r = c.post("/mm/goods-receipts", data={"po_ids[]": po.id, "ddt_date": "2026-12-10", f"recv_qty_{po.lines[0].id}": qty}, follow_redirects=True)
    db.session.expire_all()
    return r.get_data(as_text=True)


def carica(c, *xml):
    r = c.post("/fatture/carica", data={"xml_file": [(io.BytesIO(x), f"IT{i}.xml") for i, x in enumerate(xml)]},
               content_type="multipart/form-data", follow_redirects=True)
    db.session.expire_all()
    return r.get_data(as_text=True)


def azione(c, inv, quale, **dati):
    r = c.post(f"/fatture/{inv.id}/{quale}", data=dati, follow_redirects=True).get_data(as_text=True)
    db.session.expire_all()
    return r


def ultima():
    return SupplierInvoice.query.order_by(SupplierInvoice.id.desc()).first()


def test_giro_completo_che_torna(login, entra):
    c = entra("ufficio")
    po = ordina(c, "10,0", "5,00")
    assert "registrata" in arriva(c, po, "10")
    pagina = carica(c, xml_fattura())
    assert "Torna:" in pagina
    inv = ultima()
    assert inv.lines[0].po_line_id == po.lines[0].id
    azione(c, inv, "approva")
    assert ultima().stato == "approvata" and po.lines[0].qty_invoiced == 10 and po.status == "fatturato"
    assert "non è stata duplicata" in carica(c, xml_fattura())
    assert SupplierInvoice.query.count() == 1
    elenco = c.get("/fatture/").get_data(as_text=True)
    assert "Da verificare (0)" in elenco and "Approvate (1)" in elenco


@pytest.mark.parametrize("arrivati,fattura,atteso", [
    ("6", {}, "fatturati 10, arrivati e non ancora fatturati 6"),
    ("10", {"righe": (("TUBO48", "Tubo", 10, "5.50"),)}, "prezzo in fattura 5,50 €"),
    ("10", {"righe": (("", "Consulenza", 1, "100.00"),)}, "nessun ordine collegato"),
    ("10", {"tipo": "TD04"}, "nota di credito")])
def test_se_non_torna_decide_la_direzione_con_un_motivo(entra, arrivati, fattura, atteso):
    c, capo = entra("ufficio"), entra("angelo")
    arriva(c, ordina(c), arrivati)
    assert atteso in carica(c, xml_fattura(**fattura))
    azione(c, ultima(), "approva", motivo="provo io")
    assert ultima().stato == "da_verificare"
    azione(capo, ultima(), "approva")
    assert ultima().stato == "da_verificare"
    azione(capo, ultima(), "approva", motivo="Concordato al telefono")
    inv = ultima()
    assert (inv.stato, inv.motivo, inv.decisa_da.username) == ("approvata", "Concordato al telefono", "angelo") and atteso in inv.differenze


def test_prezzo_entro_due_per_cento_torna(login):
    arriva(login, ordina(login), "10")
    assert "Torna:" in carica(login, xml_fattura(righe=(("TUBO48", "Tubo", 10, "5.10"),)))


def test_due_fatture_sulla_stessa_merce_la_seconda_non_torna(login):
    arriva(login, ordina(login), "10")
    carica(login, xml_fattura("1"), xml_fattura("2"))
    a, b = SupplierInvoice.query.order_by(SupplierInvoice.numero).all()
    azione(login, a, "approva")
    assert sf.differenze(db.session.get(SupplierInvoice, b.id))
    azione(login, b, "approva")
    assert db.session.get(SupplierInvoice, b.id).stato == "da_verificare"


def test_fattura_di_una_riga_divisa_su_due_consegne(login):
    po = ordina(login)
    arriva(login, po, "4")
    carica(login, xml_fattura("1", (("TUBO48", "Tubo", 4, "5"),)))
    azione(login, ultima(), "approva")
    arriva(login, po, "6")
    assert "Torna:" in carica(login, xml_fattura("2", (("TUBO48", "Tubo", 6, "5"),)))


def test_sceglie_l_ordine_citato_in_fattura(login):
    ordina(login)
    secondo = ordina(login)
    arriva(login, secondo, "10")
    carica(login, xml_fattura(ordine=secondo.doc_number))
    assert ultima().lines[0].po_line.po_id == secondo.id


def test_collegamento_a_mano_solo_con_ordini_di_quel_fornitore(login):
    po = ordina(login, codice="VITE8")
    carica(login, xml_fattura(righe=(("X", "Bulloneria", 3, "5"),)))
    r = ultima().lines[0]
    assert r.po_line_id is None
    azione(login, ultima(), "collega", **{f"riga{r.id}": po.lines[0].id})
    assert ultima().lines[0].po_line_id == po.lines[0].id
    azione(login, ultima(), "collega", **{f"riga{r.id}": 9999})
    assert ultima().lines[0].po_line_id == po.lines[0].id


def test_fornitore_nuovo_creato_dalla_fattura(login):
    carica(login, xml_fattura(piva="11122233344"))
    assert ultima().party.piva == "11122233344" and ultima().party.is_supplier


@pytest.mark.parametrize("xml,atteso", [
    (xml_fattura(cessionario="99999999999"), "non è tra le tue aziende"),
    (xml_fattura(piva="03841450541", cessionario="01234567890"), "è una vendita"),
    (xml_fattura(tipo="TD16"), "non è una fattura di acquisto"), (b"ciao", "p7m"),
    (b"<!DOCTYPE x [<!ENTITY a 'b'>]><x/>", "DOCTYPE")])
def test_file_non_accettati(login, xml, atteso):
    assert atteso in carica(login, xml) and SupplierInvoice.query.count() == 0


def test_fattura_di_altra_azienda_va_nella_sua(login):
    assert "ti ho spostato lì" in carica(login, xml_fattura(cessionario="03614490542"))
    assert ultima().company.code == "IRWD"


def test_un_azienda_non_vede_i_documenti_dell_altra(entra):
    se, wd = entra("ufficio"), entra("ufficio", "IRWD")
    po = ordina(se)
    carica(se, xml_fattura())
    inv = ultima()
    assert po.doc_number not in wd.get("/mm/purchase-orders").get_data(as_text=True)
    for url in (f"/mm/purchase-orders/{po.id}", f"/fatture/{inv.id}", f"/fatture/{inv.id}/xml"):
        assert se.get(url).status_code == 200 and wd.get(url).status_code == 404
    azione(wd, inv, "respingi", motivo="x")
    assert ultima().stato == "da_verificare"
    assert "almeno un ordine" in arriva(wd, po, "1")


def test_entrata_merci_limiti_e_annullo(login):
    po = ordina(login)
    assert "ne mancano solo 10" in arriva(login, po, "11")
    arriva(login, po, "10")
    gr = GoodsReceipt.query.one()
    carica(login, xml_fattura())
    azione(login, ultima(), "approva")
    login.post(f"/mm/goods-receipts/{gr.id}/annulla", data={"reason": "errore"})
    db.session.expire_all()
    assert not gr.is_reversed and po.lines[0].qty_received == 10
    azione(login, ultima(), "riapri")
    login.post(f"/mm/goods-receipts/{gr.id}/annulla", data={"reason": "errore"})
    db.session.expire_all()
    assert gr.is_reversed and po.lines[0].qty_received == 0


def test_articolo_senza_destinazione_ferma_l_entrata(login):
    Material.query.filter_by(code="TUBO48").one().purchase_destination = None
    db.session.commit()
    assert "manca dove va la merce" in arriva(login, ordina(login), "10")


def test_castelletto_chiede_conferma_e_non_perde_i_dati(login):
    EconomicSubject.query.filter_by(code="F0001").one().credit_limit = 60
    db.session.commit()
    ordina(login)
    pagina = ordina(login, "7")
    assert "oltre il limite" in pagina and 'value="7"' in pagina and PurchaseOrder.query.count() == 1
    ordina(login, "7", conferma_castelletto="1")
    assert PurchaseOrder.query.count() == 2


def test_ordine_con_merce_non_si_elimina(login):
    a, b = ordina(login), ordina(login)
    arriva(login, a, "1")
    for po in (a, b):
        login.post(f"/mm/purchase-orders/{po.id}/elimina")
    assert [p.id for p in PurchaseOrder.query.all()] == [a.id]


# ── Ragioneria ──────────────────────────────────────────────────
class Risposta:
    def __init__(self, codice, dati):
        self.status_code, self.dati = codice, dati

    def json(self):
        return self.dati


@pytest.fixture()
def ragioneria(app, monkeypatch):
    app.config.update(LEDGER_URL="https://ledger.test", LEDGER_API_TOKEN="chiave")
    stato = {"chiamate": [], "risposta": Risposta(201, {"ok": True, "id": 7, "stato": "da_registrare"})}

    def chiama(metodo, url, **k):
        stato["chiamate"].append((metodo, url, k))
        if isinstance(stato["risposta"], Exception):
            raise stato["risposta"]
        return stato["risposta"]
    monkeypatch.setattr(ledger.requests, "request", chiama)
    yield stato


def pronta(c):
    arriva(c, ordina(c), "10")
    carica(c, xml_fattura())


def test_approvata_parte_subito_e_non_si_riapre(login, ragioneria):
    pronta(login)
    azione(login, ultima(), "approva")
    metodo, url, k = ragioneria["chiamate"][0]
    assert (metodo, url) == ("POST", "https://ledger.test/api/fatture-approvate") and k["headers"]["Authorization"] == "Bearer chiave"
    assert k["json"]["ciclo"] == "passivo" and k["json"]["approvata_da"] == "Capo"
    assert ultima().ledger_stato == "da_registrare"
    azione(login, ultima(), "riapri")
    assert ultima().stato == "approvata"
    ragioneria["risposta"] = Risposta(200, {"id": 7, "stato": "respinta", "motivo": "Manca il DDT"})
    login.post("/fatture/ragioneria")
    db.session.expire_all()
    assert ultima().ledger_errore == "Manca il DDT"
    azione(login, ultima(), "riapri")
    assert ultima().stato == "da_verificare"


def test_ragioneria_spenta_la_fattura_resta_da_inviare(login, ragioneria):
    pronta(login)
    ragioneria["risposta"] = ledger.requests.ConnectionError()
    assert "Non è ancora in ragioneria" in azione(login, ultima(), "approva")
    assert (ultima().stato, ultima().ledger_stato) == ("approvata", "")
    azione(login, ultima(), "riapri")  # forse l'ha presa: nel dubbio non si riapre
    assert ultima().stato == "approvata"
    ragioneria["risposta"] = Risposta(201, {"id": 7, "stato": "da_registrare"})
    login.post("/fatture/ragioneria")
    db.session.expire_all()
    assert ultima().ledger_stato == "da_registrare"


# ── Accessi ─────────────────────────────────────────────────────
@pytest.mark.parametrize("path", ["/", "/mm/rfq", "/mm/purchase-orders", "/mm/goods-receipts", "/fatture/", "/fatture/?stato=approvata",
                                  "/fatture/?stato=respinta", "/materials/", "/soggetti-economici/", "/soggetti-economici/termini-pagamento",
                                  "/logistics/magazzino-wood", "/logistics/ordini-fornitori", "/acquisti/cosa-ordinare", "/acquisti/ritardi", "/aziende/",
                                  "/aziende/nuova", "/utenti/", "/auth/password"])
def test_ogni_pagina_si_apre_e_senza_accesso_no(app, login, path):
    assert login.get(path).status_code == 200
    assert "/auth/login" in app.test_client().get(path).location


def test_aziende_solo_amministratore_utenti_anche_direzione(entra):
    for nome in ("angelo", "ufficio"):
        for path in ("/aziende/", "/aziende/nuova"):
            assert entra(nome).get(path).status_code == 403
    c = entra("ufficio")
    assert c.get("/utenti/").status_code == 403 and c.post("/utenti/nuovo", data={}).status_code == 403
    assert "/utenti/" not in c.get("/").get_data(as_text=True)
    casa = entra("angelo").get("/").get_data(as_text=True)
    assert "/utenti/" in casa and 'href="/aziende/"' not in casa


def _nuovo(nome, profilo, **altro):
    return {"full_name": nome, "username": nome, "profilo": profilo, "password": "segnale-verde-3", "ripeti": "segnale-verde-3"} | altro


def test_la_direzione_crea_e_gestisce_gli_utenti(app, entra):
    c = entra("angelo")
    c.post("/utenti/nuovo", data=_nuovo("grazia", "operatore", da_cambiare="1"))
    u = User.query.filter_by(username="grazia").one()
    assert u.role == "operatore" and u.must_change_password and u.check_password("segnale-verde-3")
    n = app.test_client()
    n.post("/auth/login", data={"username": "grazia", "password": "segnale-verde-3"})
    assert "/auth/password" in n.get("/").location
    c.post(f"/utenti/{u.id}/password", data={"password": "freccia-blu-82", "ripeti": "freccia-blu-82"})
    assert u.check_password("freccia-blu-82")
    c.post(f"/utenti/{u.id}/stato")
    assert not u.is_active_flag
    c.post(f"/utenti/{u.id}/elimina")
    assert User.query.filter_by(username="grazia").first() is None


def test_la_direzione_non_tocca_gli_amministratori(app, entra):
    c = entra("angelo")
    capo = User.query.filter_by(username="capo").one()
    pagina = c.get("/utenti/").get_data(as_text=True)
    assert 'value="commercialista"' not in pagina and f"/utenti/{capo.id}/" not in pagina
    for via in ("password", "stato", "elimina"):
        assert c.post(f"/utenti/{capo.id}/{via}", data={"password": "freccia-blu-82", "ripeti": "freccia-blu-82"}).status_code == 403
    assert c.get(f"/utenti/{capo.id}/password").status_code == 403
    c.post("/utenti/nuovo", data=_nuovo("furbo", "commercialista"))
    assert User.query.filter_by(username="furbo").first() is None
    capo.password_hash = User.PASSWORD_ASSENTE  # un amministratore rimasto senza password non si riprende da qui
    db.session.commit()
    assert c.post("/utenti/nuovo", data=_nuovo("capo", "operatore")).status_code == 403
    assert capo.is_commercialista and not capo.ha_password


def test_senza_azienda_scelta_si_va_alla_scelta(entra):
    c = entra("ufficio", None)
    assert "/aziende/scegli" in c.get("/mm/purchase-orders").location
    assert "/aziende/scegli" in c.post("/mm/purchase-orders", data={}).location


def test_utenti_dalle_variabili(app):
    from services.accessi import prepara_utenti
    User.query.filter_by(username="angelo").delete()
    prepara_utenti({"ADMIN": "strada-bianca-9", "ANGELO": "transenna-rossa-4"})
    a, b = User.query.filter_by(username="admin").one(), User.query.filter_by(username="Angelo").one()
    assert a.is_commercialista and b.role == "direzione" and b.check_password("transenna-rossa-4")
    prepara_utenti({"ANGELO": "un-altra-cosa-1"})
    assert b.check_password("transenna-rossa-4")


def test_nuovo_utente_acquisti(app, login):
    login.post("/utenti/nuovo", data={"full_name": "Luca", "username": "luca", "profilo": "operatore",
                                      "password": "segnale-verde-3", "ripeti": "segnale-verde-3"})
    assert User.query.filter_by(username="luca").one().role == "operatore"
