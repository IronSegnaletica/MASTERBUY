"""Archivio unico visto da MasterBuy: solo i fornitori, senza più crearli qui."""
import pytest

from conftest import xml_fattura
from models import EconomicSubject, SubjectLink
from services import archivio

IRSE = "03841450541"


@pytest.fixture()
def sf(app, monkeypatch):
    app.config.update(SALESFLOW_URL="https://sf.test", ARCHIVIO_TOKEN="t")
    monkeypatch.setitem(archivio._ultimo, "quando", None)
    f = type("SF", (), {"schede": [], "mandati": []})()

    def scheda(i, nome, piva, ruolo="supplier"):
        s = {"id": i, "company_vat": IRSE, "name": nome, "vat_number": piva, "tax_code": "", "active": True, "is_customer": ruolo == "customer", "is_supplier": ruolo == "supplier", "is_other": False,
             "customer_code": None, "supplier_code": f"IS-F{i:05d}", "other_code": None}
        f.schede.append(s)
        return s

    def chiama(metodo, params=None, json=None):
        if metodo == "POST":
            f.mandati.append(json)
            return scheda(900 + len(f.mandati), json["name"], json["vat_number"])
        v = str(len(f.schede))
        return {"versione": v, "invariato": True} if params["versione"] == v else {"versione": v, "soggetti": f.schede}
    f.scheda = scheda
    monkeypatch.setattr(archivio, "_chiama", chiama)
    return f


def test_solo_fornitori(sf, login):
    sf.scheda(1, "Ferramenta Rossi Srl", "01234567890")
    sf.scheda(2, "Un cliente", "55555555555", "customer")
    sf.scheda(3, "Vernici Spa", "66666666666")
    t = login.get("/soggetti-economici/").get_data(as_text=True)
    assert "IS-F00001" in t and "Ferramenta Rossi Srl" in t and "Vernici Spa" in t and "Un cliente" not in t and "Nuovo cliente" not in t
    assert login.get("/soggetti-economici/archivio?vai=supplier").location.startswith("https://sf.test/anagrafiche/entra?b=")
    assert SubjectLink.query.count() == 2
    f = EconomicSubject.query.filter_by(code="F0001").one()
    login.post(f"/soggetti-economici/{f.id}", data={"name": "Altro nome", "credit_limit": "100"})
    assert (f.name, f.credit_limit) == ("Ferramenta Rossi Srl", 100)


def test_fornitore_nato_da_fattura(sf, login):
    from services.fatture import importa
    archivio.aggiorna(forza=True)
    importa(xml_fattura(piva="07777777770"))
    from extensions import db
    db.session.commit()
    archivio.aggiorna(forza=True)
    assert [m["vat_number"] for m in sf.mandati] == ["07777777770"]


def test_spento_resta_come_prima(login):
    assert "Nuovo fornitore" in login.get("/soggetti-economici/").get_data(as_text=True)
