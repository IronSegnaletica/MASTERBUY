"""services/ledger_client.py — consegna a MasterLedger le fatture approvate.

L'invio si può ripetere: MasterLedger riconosce la stessa fattura e non la
duplica. Se non risponde, la fattura resta approvata qui e si rimanda.
"""
import base64

import requests
from flask import current_app

from extensions import db

STATI = {"da_registrare", "registrata", "respinta"}
NON_RISPONDE = "MasterLedger non risponde: riprova più tardi."


def configurato():
    return bool(current_app.config["LEDGER_URL"] and current_app.config["LEDGER_API_TOKEN"])


def _chiama(metodo, percorso="", **kw):
    r = requests.request(metodo, current_app.config["LEDGER_URL"] + "/api/fatture-approvate" + percorso, timeout=10,
                         headers={"Authorization": f"Bearer {current_app.config['LEDGER_API_TOKEN']}"},
                         allow_redirects=False, **kw)
    return r.status_code, r.json()


def _annota(inv, dati):
    if dati.get("stato") not in STATI:
        raise ValueError("stato non previsto")
    inv.ledger_id, inv.ledger_stato = int(dati["id"]), dati["stato"]
    inv.ledger_documento = (dati.get("documento_contabile") or "")[:30] or None
    inv.ledger_errore = (dati.get("motivo") or "")[:500] or None


def _prova(inv, metodo, percorso="", **kw):
    if not configurato():
        return False
    try:
        codice, dati = _chiama(metodo, percorso, **kw)
        if codice in (200, 201):
            _annota(inv, dati)
        else:
            inv.ledger_errore = str(dati.get("errore") or f"MasterLedger ha risposto {codice}.")[:500]
        ok = codice in (200, 201)
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        inv.ledger_errore, ok = NON_RISPONDE, False
    db.session.commit()
    return ok


def invia(inv):
    """True se la ragioneria ha preso in carico la fattura."""
    if inv.stato != "approvata" or inv.ledger_stato in ("da_registrare", "registrata"):
        return inv.stato == "approvata"
    return _prova(inv, "POST", json={
        "ciclo": "passivo", "xml_base64": base64.b64encode(inv.xml).decode(), "file_name": inv.file_name,
        "riferimento": ", ".join(sorted({r.po_line.po.doc_number for r in inv.lines if r.po_line}))[:80],
        "approvata_da": inv.decisa_da.full_name if inv.decisa_da else ""})


def aggiorna(inv):
    """Rilegge a che punto è la fattura in ragioneria."""
    return bool(inv.ledger_id) and _prova(inv, "GET", f"/{inv.ledger_id}")
