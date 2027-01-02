"""services/archivio.py — clienti e fornitori dell'archivio unico, che sta in SalesFlow. File uguale in MasterLedger e MasterBuy.

Qui resta una copia dei soggetti, perché documenti e saldi ci poggiano; la scheda si crea e si modifica solo là. `aggiorna()` chiede l'elenco
al massimo una volta al minuto e riscrive i dati cambiati. Una scheda dell'archivio è di una sola azienda, il soggetto qui è uno per tutte:
`SubjectLink` tiene insieme i due. L'abbinamento è per partita IVA, poi per codice fiscale; un nome uguale senza dati fiscali è un dubbio, e
lo scioglie una persona. Nessun documento e nessun saldo viene toccato. Finché l'archivio non ha mai risposto valgono le pagine di prima.
"""
import base64
import hashlib
import hmac
import json
import time
import uuid
from collections import defaultdict
from datetime import datetime

import requests
from flask import current_app
from sqlalchemy import func, select, update

from extensions import db
from models import ArchiveState, Company, EconomicSubject, SubjectLink

RUOLI = {"customer": "is_customer", "supplier": "is_supplier"}
# campo qui → campi dell'archivio, il primo pieno; con la lunghezza che ci sta
CAMPI = {"name": (("name",), 120), "piva": (("vat_number",), 20), "codice_fiscale": (("tax_code",), 16), "indirizzo": (("address",), 120), "cap": (("postal_code",), 10), "comune": (("city",), 80),
         "provincia": (("province",), 2), "nazione": (("country_iso",), 2), "email": (("email",), 120), "pec": (("recipient_pec", "pec"), 120), "telefono": (("phone", "mobile"), 40),
         "codice_destinatario": (("recipient_code",), 7), "iban": (("iban",), 34), "payment_terms": (("payment_terms", "payment_code"), 40)}
_ultimo = {"quando": None}


class ArchivioError(ValueError):
    """L'archivio non risponde o rifiuta, col motivo leggibile."""


def configurato():
    return bool(current_app.config.get("SALESFLOW_URL") and current_app.config.get("ARCHIVIO_TOKEN"))


def stato():
    return db.session.get(ArchiveState, 1) or ArchiveState(id=1)


def attivo():
    """Vero da quando l'archivio ha risposto la prima volta: da lì in poi qui non si creano più soggetti."""
    return configurato() and bool(stato().version)


def _chiama(metodo, **k):
    try:
        r = requests.request(metodo, current_app.config["SALESFLOW_URL"] + "/api/archivio/soggetti", timeout=(4, 15), allow_redirects=False,
                             headers={"Authorization": f"Bearer {current_app.config['ARCHIVIO_TOKEN']}"}, **k)
    except requests.RequestException:
        raise ArchivioError("L'archivio in SalesFlow non risponde") from None
    try:
        dati = r.json()
    except ValueError:
        dati = None
    if r.status_code == 401:
        raise ArchivioError("SalesFlow rifiuta la chiave: le due variabili su Railway devono essere uguali")
    if r.status_code not in (200, 201) or not isinstance(dati, dict):
        raise ArchivioError((dati or {}).get("error") if isinstance(dati, dict) and dati.get("error") else f"SalesFlow ha risposto {r.status_code}")
    return dati


# ── dalla scheda dell'archivio al soggetto ───────────────────────────────────
def _id(v):
    v = "".join((v or "").split()).upper()
    return v[2:] if v.startswith("IT") and v[2:].isdigit() else v


def _nome(v):
    return " ".join((v or "").casefold().replace(".", "").split())


def _scrivi(s, p):
    """I dati dell'archivio sul soggetto. Un campo vuoto là non cancella quello che c'è qui."""
    for campo, (fonti, lungo) in CAMPI.items():
        v = next((str(p.get(f)).strip() for f in fonti if p.get(f)), "")
        if v and getattr(s, campo) != v[:lungo]:
            setattr(s, campo, v[:lungo])
    s.subject_type = "persona" if p.get("individual") is True else s.subject_type or "azienda"
    s.is_customer, s.is_supplier = bool(s.is_customer or p["is_customer"]), bool(s.is_supplier or p["is_supplier"])


def _codice(p):
    base = (p.get("customer_code") or p.get("supplier_code") or p.get("other_code") or f"SF-{p['id']}")[:20]
    return base if not EconomicSubject.query.filter_by(code=base).first() else f"SF-{p['id']}"


def _applica(dati):
    aziende = {_id(c.piva): c.id for c in Company.query if c.piva}
    soggetti = EconomicSubject.query.order_by(EconomicSubject.active.desc(), EconomicSubject.id).all()
    per_id, per_piva, per_cf, per_nome = {s.id: s for s in soggetti}, {}, {}, {}
    for s in soggetti:
        per_piva.setdefault(_id(s.piva), s)
        per_cf.setdefault(_id(s.codice_fiscale), s)
        per_nome.setdefault(_nome(s.name), s)
    legami, accesi, visti = {l.partner_id: l for l in SubjectLink.query}, defaultdict(bool), set()
    for p in dati["soggetti"]:      # dal più vecchio al più recente: fra due aziende vince l'ultima scheda modificata
        azienda, l = aziende.get(_id(p["company_vat"])), legami.get(p["id"])
        if azienda is None or (l is None and current_app.config.get("ARCHIVIO_SOLO_FORNITORI") and not p["is_supplier"]):
            continue
        visti.add(p["id"])
        if l is None:
            piva, cf = _id(p["vat_number"]), _id(p["tax_code"])
            s = (per_piva.get(piva) if piva else None) or (per_cf.get(cf) if cf else None)
            omonimo = per_nome.get(_nome(p["name"])) if s is None else None
            if omonimo is not None and (omonimo.piva or omonimo.codice_fiscale) and (piva or cf):
                omonimo = None      # stesso nome ma dati fiscali diversi: è un altro
            l = SubjectLink(partner_id=p["id"], doubt_id=omonimo.id if omonimo is not None else None)
            if s is None and omonimo is None:
                s = nuovo_soggetto(p)
                per_id[s.id] = s
                for dove, k in ((per_piva, piva), (per_cf, cf), (per_nome, _nome(p["name"]))):
                    if k:
                        dove.setdefault(k, s)
            l.economic_subject_id = s.id if s is not None else None
            db.session.add(l)
        l.company_id, l.name = azienda, p["name"][:300]
        l.code = " · ".join(c for c in (p.get("customer_code"), p.get("supplier_code"), p.get("other_code")) if c)[:60]
        if l.economic_subject_id:
            _scrivi(per_id[l.economic_subject_id], p)
            accesi[l.economic_subject_id] |= p["active"]
    usati_qui = usati()
    for pid, l in legami.items():
        if pid not in visti:      # scheda eliminata dall'archivio
            if l.economic_subject_id and l.economic_subject_id not in usati_qui:
                accesi[l.economic_subject_id] |= False
            db.session.delete(l)
    for i, acceso in accesi.items():
        per_id[i].active = acceso


def nuovo_soggetto(p):
    s = EconomicSubject(code=_codice(p), name=p["name"][:120], is_customer=False, is_supplier=False, active=p["active"])
    _scrivi(s, p)
    db.session.add(s)
    db.session.flush()
    return s


def aggiorna(forza=False):
    """Allinea la copia. Non fa mai cadere la pagina: se l'archivio non risponde si lavora con quello che c'è, e lo stato lo dice."""
    if not configurato() or (not forza and _ultimo["quando"] is not None and time.monotonic() - _ultimo["quando"] < 60):
        return
    _ultimo["quando"] = time.monotonic()
    try:
        if db.session.get(ArchiveState, 1) is None:
            db.session.add(ArchiveState(id=1))
            db.session.commit()
        st = ArchiveState.query.filter_by(id=1).with_for_update(skip_locked=True).first()
        if st is None:      # lo sta già facendo un altro processo
            return
        prima = st.version
        dati = _chiama("GET", params={"versione": prima or ""})
        if not dati.get("invariato"):
            _applica(dati)
            st.version = dati["versione"]
        if prima is None:      # quelli che c'erano già li manda una persona; da qui in poi chi nasce da una fattura va da solo
            st.auto_from = db.session.query(func.coalesce(func.max(EconomicSubject.id), 0)).scalar()
        st.checked_at, st.error = datetime.utcnow(), None
        db.session.commit()
        _manda_nuovi()
    except Exception as e:
        db.session.rollback()
        if not isinstance(e, ArchivioError):
            current_app.logger.exception("Archivio unico non aggiornato")
        st = db.session.get(ArchiveState, 1)
        if st is not None:
            st.error = (str(e) if isinstance(e, ArchivioError) else "I dati dell'archivio non si sono letti")[:300]
            db.session.commit()


# ── da qui all'archivio ──────────────────────────────────────────────────────
def _colonne():
    """Ogni colonna del database che punta a un soggetto, tranne i legami con l'archivio."""
    qui = EconomicSubject.__table__
    return [(t, c) for t in db.metadata.tables.values() if t is not SubjectLink.__table__ for c in t.columns if any(f.column.table is qui for f in c.foreign_keys)]


def usati():
    """{soggetto: {aziende in cui ha documenti}}."""
    fuori = defaultdict(set)
    for t, c in _colonne():
        for r in db.session.execute(select(c, t.c.company_id if "company_id" in t.c else c).where(c.isnot(None)).distinct()):
            fuori[r[0]] |= {r[1]} if "company_id" in t.c and r[1] else set()
    return fuori


def manda(s, aziende):
    """Scrive il soggetto nell'archivio, in ognuna di queste aziende: se là c'è già una scheda con la stessa partita IVA si aggancia a quella."""
    if not (s.piva or s.codice_fiscale):
        raise ArchivioError(f"{s.name}: senza partita IVA né codice fiscale va creato a mano nell'archivio")
    base = {"name": s.name, "vat_number": _id(s.piva), "tax_code": _id(s.codice_fiscale), "country_iso": s.nazione or "IT", "address": s.indirizzo or "", "postal_code": s.cap or "", "city": s.comune or "",
            "province": s.provincia or "", "email": s.email or "", "pec": s.pec or "", "phone": s.telefono or "", "iban": s.iban or "",
            "recipient_code": s.codice_destinatario if (s.codice_destinatario or "0000000") != "0000000" else ""}
    for c in Company.query.filter(Company.id.in_(list(aziende))):
        for ruolo, campo in RUOLI.items():
            if not getattr(s, campo) or (ruolo == "customer" and current_app.config.get("ARCHIVIO_SOLO_FORNITORI")):
                continue
            p = _chiama("POST", json={**base, "company_vat": c.piva or "", "role": ruolo})
            l = db.session.get(SubjectLink, p["id"]) or SubjectLink(partner_id=p["id"])
            l.economic_subject_id, l.doubt_id, l.company_id, l.name = s.id, None, c.id, p["name"][:300]
            l.code = " · ".join(x for x in (p.get("customer_code"), p.get("supplier_code"), p.get("other_code")) if x)[:60]
            db.session.add(l)
            db.session.commit()


def _manda_nuovi():
    """Chi è nato qui da una fattura, dopo il collegamento, va nell'archivio da solo."""
    da, usi = stato().auto_from or 0, None
    for s in solo_qui():
        if s.id > da and (s.piva or s.codice_fiscale):
            usi = usati() if usi is None else usi
            if usi.get(s.id):
                manda(s, usi[s.id])


def solo_qui():
    q = EconomicSubject.query.filter(EconomicSubject.active.is_(True), EconomicSubject.id.notin_(select(SubjectLink.economic_subject_id).where(SubjectLink.economic_subject_id.isnot(None))))
    if current_app.config.get("ARCHIVIO_SOLO_FORNITORI"):
        q = q.filter(EconomicSubject.is_supplier.is_(True))
    return q.order_by(EconomicSubject.name).all()


# ── dubbi e doppioni, li scioglie una persona ────────────────────────────────
def dubbi():
    return SubjectLink.query.filter(SubjectLink.economic_subject_id.is_(None)).order_by(SubjectLink.name).all()


def sciogli_dubbio(partner_id, stesso):
    """«È lo stesso» aggancia la scheda al soggetto che c'è; «è un altro» ne crea uno nuovo."""
    l = db.session.get(SubjectLink, partner_id)
    if l is None or l.economic_subject_id:
        raise ArchivioError("Questo dubbio è già stato risolto.")
    dati = _chiama("GET", params={"versione": ""})
    p = next((x for x in dati["soggetti"] if x["id"] == partner_id), None)
    if p is None:
        raise ArchivioError("La scheda non è più nell'archivio.")
    if stesso and l.doubt is not None:
        _scrivi(l.doubt, p)
        l.economic_subject_id = l.doubt_id
    else:
        l.economic_subject_id = nuovo_soggetto(p).id
    l.doubt_id = None
    db.session.commit()


def doppioni():
    """Gruppi di soggetti con la stessa partita IVA o lo stesso codice fiscale."""
    gruppi, visti = defaultdict(list), set()
    for s in EconomicSubject.query.order_by(EconomicSubject.id):
        for k in {_id(s.piva), _id(s.codice_fiscale)} - {""}:
            gruppi[k].append(s)
    fuori = []
    for g in gruppi.values():
        chiave = tuple(s.id for s in g)
        if len(g) > 1 and chiave not in visti:
            visti.add(chiave)
            fuori.append(g)
    return fuori


def unisci(tieni_id, togli_id):
    """Sposta su un soggetto tutti i documenti dell'altro, poi toglie l'altro. Importi e conti restano uguali."""
    tieni, togli = db.session.get(EconomicSubject, tieni_id or 0), db.session.get(EconomicSubject, togli_id or 0)
    if tieni is None or togli is None or tieni is togli or not ({_id(tieni.piva), _id(tieni.codice_fiscale)} & {_id(togli.piva), _id(togli.codice_fiscale)} - {""}):
        raise ArchivioError("Si uniscono solo due soggetti con la stessa partita IVA o lo stesso codice fiscale.")
    for campo in CAMPI:
        if not getattr(tieni, campo) and getattr(togli, campo):
            setattr(tieni, campo, getattr(togli, campo))
    for campo in ("payment_term_id", "credit_limit"):
        if getattr(tieni, campo) is None:
            setattr(tieni, campo, getattr(togli, campo))
    tieni.is_customer, tieni.is_supplier, tieni.active = tieni.is_customer or togli.is_customer, tieni.is_supplier or togli.is_supplier, tieni.active or togli.active
    db.session.flush()
    for t, c in [*_colonne(), *((SubjectLink.__table__, SubjectLink.__table__.c[n]) for n in ("economic_subject_id", "doubt_id"))]:
        db.session.execute(update(t).where(c == togli.id).values({c.name: tieni.id}))
    db.session.expire_all()
    nome = togli.code
    db.session.delete(togli)
    db.session.commit()
    return tieni, nome


# ── aprire la scheda vera ────────────────────────────────────────────────────
def biglietto(azienda, vai=""):
    """Indirizzo che apre le anagrafiche di SalesFlow già dentro l'azienda giusta: vale due minuti e una volta sola."""
    corpo = base64.urlsafe_b64encode(json.dumps({"azienda": azienda.piva or "", "vai": str(vai or ""), "scade": time.time() + 120, "nonce": uuid.uuid4().hex}).encode()).decode().rstrip("=")
    chiave = hashlib.sha256(("iron-anagrafiche-v1:" + current_app.config["ARCHIVIO_TOKEN"]).encode()).digest()
    return f"{current_app.config['SALESFLOW_URL']}/anagrafiche/entra?b={corpo}.{hmac.new(chiave, corpo.encode(), hashlib.sha256).hexdigest()}"
