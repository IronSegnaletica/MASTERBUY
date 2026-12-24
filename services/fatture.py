"""services/fatture.py — le fatture dei fornitori, dall'XML all'approvazione.

Caricata la fattura, ogni riga si abbina a una riga d'ordine e si confronta:
ordinato, ricevuto, fatturato. Se torna si approva; se non torna decide la
direzione, scrivendo perché. Una fattura approvata passa a MasterLedger.
"""
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from xml.etree import ElementTree as ET

from sqlalchemy.exc import IntegrityError

from extensions import db
from models import (Company, EconomicSubject, PurchaseOrder, PurchaseOrderLine, SupplierInvoice,
                    SupplierInvoiceLine)
from services.fatturapa_import import (FatturaImportError, _extract_xml_from_p7m, _find, _findall, _text,
                                       parse_fatturapa)

CENT = Decimal("0.01")
TOLLERANZA_PREZZO = Decimal("2")  # % oltre la quale il prezzo "non torna"
TIPI = {"TD01": "Fattura", "TD02": "Acconto su fattura", "TD03": "Acconto su parcella", "TD04": "Nota di credito",
        "TD05": "Nota di debito", "TD06": "Parcella", "TD24": "Fattura differita", "TD25": "Fattura differita"}


class FatturaError(ValueError):
    """Operazione non possibile, con il motivo leggibile."""


def numero_it(valore):
    """1234.500 → '1234,5': le quantità come si scrivono a mano."""
    testo = f"{Decimal(valore):f}"
    return (testo.rstrip("0").rstrip(".") if "." in testo else testo).replace(".", ",")


def leggi(raw, file_name="fattura.xml"):
    """XML o .p7m → dati della fattura."""
    try:
        if file_name.lower().endswith(".p7m") or not raw.lstrip(b"\xef\xbb\xbf \r\n\t").startswith(b"<"):
            raw = _extract_xml_from_p7m(raw)
        raw = raw.lstrip(b"\xef\xbb\xbf \r\n\t")
        if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
            raise FatturaError("XML non accettato: contiene dichiarazioni DOCTYPE/ENTITY.")
        base = parse_fatturapa(raw)
        root = ET.fromstring(raw)
        header, body = _find(root, "FatturaElettronicaHeader"), _find(root, "FatturaElettronicaBody")
        ced, ces = _find(header, "CedentePrestatore"), _find(header, "CessionarioCommittente")
        data = datetime.strptime(base["data"], "%Y-%m-%d").date()
        # Ordini citati in fattura: {numero riga, o None per tutte: [numeri d'ordine]}
        citati = {}
        for o in _findall(body, "DatiOrdineAcquisto"):
            righe = [e.text.strip() for e in o if e.tag.split("}")[-1] == "RiferimentoNumeroLinea" and e.text]
            for r in righe or [None]:
                citati.setdefault(r, []).append(_text(o, "IdDocumento"))
        righe = []
        for l in _findall(body, "DettaglioLinee"):
            importo = Decimal(_text(l, "PrezzoTotale") or "0").quantize(CENT, rounding=ROUND_HALF_UP)
            if not importo:  # righe solo descrittive
                continue
            qty = Decimal(_text(l, "Quantita") or "1") or Decimal("1")
            n = _text(l, "NumeroLinea")
            righe.append({"numero": int(n or len(righe) + 1), "descrizione": _text(l, "Descrizione") or "—",
                          "codici": [_text(c, "CodiceValore") for c in _findall(l, "CodiceArticolo")],
                          "qty": qty, "price": Decimal(_text(l, "PrezzoTotale")) / qty, "amount": importo,
                          "ordini": citati.get(n, []) + citati.get(None, [])})
        cedente = {
            "nome": base["cedente_denominazione"], "piva": base["cedente_piva"], "cf": base["cedente_cf"].upper(),
            "indirizzo": " ".join(filter(None, (_text(ced, "Sede/Indirizzo"), _text(ced, "Sede/NumeroCivico")))),
            "cap": _text(ced, "Sede/CAP"), "comune": _text(ced, "Sede/Comune"),
            "provincia": _text(ced, "Sede/Provincia"), "nazione": _text(ced, "Sede/Nazione") or "IT"}
        cessionario = {
            "nome": _text(ces, "DatiAnagrafici/Anagrafica/Denominazione") or "—",
            "piva": _text(ces, "DatiAnagrafici/IdFiscaleIVA/IdCodice"),
            "cf": _text(ces, "DatiAnagrafici/CodiceFiscale").upper()}
    except FatturaImportError as e:
        raise FatturaError(str(e))
    except FatturaError:
        raise
    except (InvalidOperation, ValueError, AttributeError, TypeError, ET.ParseError):
        raise FatturaError("File non leggibile: non è una fattura elettronica valida.")
    if base["multi_body"]:
        raise FatturaError("Il file contiene più fatture: serve un file per ciascuna.")
    if base["tipo_documento"] not in TIPI:
        raise FatturaError(f"Documento {base['tipo_documento'] or 'senza tipo'}: non è una fattura di acquisto, "
                           "va registrato direttamente in ragioneria.")
    if not base["numero"] or not (cedente["piva"] or cedente["cf"]):
        raise FatturaError("Mancano il numero della fattura o la partita IVA del fornitore.")
    return {"xml": raw, "cedente": cedente, "cessionario": cessionario, "tipo_documento": base["tipo_documento"],
            "numero": base["numero"], "data": data, "righe": righe,
            "imponibile": base["totale_imponibile"], "imposta": base["totale_imposta"]}


def _azienda(s):
    ids = [i for i in (s["piva"], s["cf"]) if i]
    return Company.query.filter(Company.active.is_(True), db.or_(
        Company.piva.in_(ids), Company.codice_fiscale.in_(ids))).first() if ids else None


def _fornitore(c):
    for campo, valore in ((EconomicSubject.piva, c["piva"]), (EconomicSubject.codice_fiscale, c["cf"])):
        if valore:
            s = EconomicSubject.query.filter(campo == valore).order_by(
                EconomicSubject.active.desc(), EconomicSubject.id).first()
            if s:
                s.is_supplier = True
                return s
    n = EconomicSubject.query.count() + 1
    while EconomicSubject.query.filter_by(code=f"F{n:04d}").first():
        n += 1
    s = EconomicSubject(code=f"F{n:04d}", name=c["nome"][:120] or "Senza nome", piva=c["piva"][:20] or None,
                        codice_fiscale=c["cf"][:16] or None, indirizzo=c["indirizzo"][:120] or None,
                        cap=c["cap"][:10] or None, comune=c["comune"][:80] or None,
                        provincia=c["provincia"][:2] or None, nazione=c["nazione"][:2], is_supplier=True)
    db.session.add(s)
    db.session.flush()
    return s


def importa(raw, file_name="fattura.xml"):
    """Carica una fattura. Ritorna (fattura, nuova): la stessa fattura
    caricata due volte resta una sola."""
    f = leggi(raw, file_name)
    azienda = _azienda(f["cessionario"])
    if azienda is None:
        if _azienda(f["cedente"]):
            raise FatturaError(f"La fattura {f['numero']} l'avete emessa voi: è una vendita, non va caricata qui.")
        raise FatturaError(f"La fattura {f['numero']} è intestata a {f['cessionario']['nome']} "
                           f"({f['cessionario']['piva'] or f['cessionario']['cf'] or 'senza partita IVA'}), "
                           "che non è tra le tue aziende.")
    chiave = {"emittente_id": (f["cedente"]["piva"] or f["cedente"]["cf"])[:30], "anno": f["data"].year,
              "numero": f["numero"], "tipo_documento": f["tipo_documento"]}

    def gia():
        return SupplierInvoice.query.filter_by(**chiave).execution_options(tutte_le_aziende=True).first()
    if gia():
        return gia(), False
    fornitore = _fornitore(f["cedente"])
    inv = SupplierInvoice(**chiave, company_id=azienda.id, economic_subject_id=fornitore.id, data=f["data"],
                          imponibile=f["imponibile"], imposta=f["imposta"], xml=f["xml"],
                          file_name=file_name.replace("\\", "/").split("/")[-1][:120] or "fattura.xml")
    db.session.add(inv)
    proposte = _abbina(f["righe"], candidate(fornitore.id, azienda.id)) if f["tipo_documento"] != "TD04" else {}
    for i, r in enumerate(f["righe"]):
        inv.lines.append(SupplierInvoiceLine(
            numero=r["numero"], codice=next((c for c in r["codici"] if c), "")[:60] or None,
            descrizione=r["descrizione"], qty=r["qty"], price=r["price"], amount=r["amount"],
            po_line_id=proposte.get(i)))
    try:
        db.session.commit()
    except IntegrityError:  # caricata due volte nello stesso istante
        db.session.rollback()
        if gia() is None:
            raise
        return gia(), False
    return inv, True


def candidate(fornitore_id, company_id):
    """Righe d'ordine del fornitore ancora da fatturare, le più vecchie prima."""
    righe = (PurchaseOrderLine.query.join(PurchaseOrder)
             .filter(PurchaseOrder.economic_subject_id == fornitore_id, PurchaseOrder.company_id == company_id)
             .order_by(PurchaseOrder.doc_date, PurchaseOrderLine.id)
             .execution_options(tutte_le_aziende=True).all())
    return [r for r in righe if r.qty_invoiced < r.qty]


def _abbina(righe, ordini):
    """Propone la riga d'ordine: stesso codice articolo, meglio se l'ordine è
    citato in fattura e la merce è arrivata. Nel dubbio non propone niente."""
    liberi = {o.id: Decimal(o.qty_received or 0) - o.qty_invoiced for o in ordini}
    proposte = {}
    for i, r in enumerate(righe):
        if r["amount"] < 0:
            continue
        codici = {c.strip().upper() for c in r["codici"] if c}
        parole = set(r["descrizione"].upper().replace(",", " ").replace("(", " ").replace(")", " ").split())
        stessi = [o for o in ordini if o.material.code.upper() in codici | parole]
        if not stessi:
            stessi = [o for o in ordini if o.qty == r["qty"] and abs(o.price - r["price"]) < Decimal("0.005")]
            if len(stessi) != 1:
                continue
        scelta = max(stessi, key=lambda o: (any(n and o.po.doc_number in n for n in r["ordini"]),
                                            liberi[o.id] >= r["qty"], liberi[o.id] > 0))
        proposte[i] = scelta.id
        liberi[scelta.id] -= r["qty"]
    return proposte


def differenze(inv):
    """Quello che non torna tra fattura, ordini e merce ricevuta."""
    if inv.nota_credito:
        return ["È una nota di credito: controlla a quale fattura si riferisce."]
    trovate, per_ordine = [], {}
    for r in inv.lines:
        if r.po_line is None:
            if r.amount > 0:  # sconti e abbuoni sono a favore nostro
                trovate.append(f"Riga {r.numero}: nessun ordine collegato ({r.descrizione[:60]}).")
            continue
        per_ordine.setdefault(r.po_line, []).append(r)
        ordine = Decimal(r.po_line.price)
        scarto = (abs(r.price - ordine) / ordine * 100) if ordine else (Decimal("100") if r.price else Decimal("0"))
        if scarto > TOLLERANZA_PREZZO:
            trovate.append(f"Riga {r.numero}: prezzo in fattura {_euro(r.price)}, "
                           f"nell'ordine {r.po_line.po.doc_number} {_euro(ordine)}.")
    for o, righe in per_ordine.items():
        qty = sum((r.qty for r in righe), Decimal("0"))
        gia = o.qty_invoiced - (qty if inv.stato == "approvata" else 0)
        arrivata = Decimal(o.qty_received or 0) - gia
        if qty > arrivata:
            trovate.append(f"{o.material.code}, ordine {o.po.doc_number}: fatturati {numero_it(qty)}, "
                           f"arrivati e non ancora fatturati {numero_it(max(arrivata, Decimal('0')))}.")
    return trovate


def _euro(v):
    v = Decimal(v).quantize(Decimal("0.0001")).normalize()
    v = v.quantize(CENT) if v.as_tuple().exponent > -2 else v
    return f"{v:f} €".replace(".", ",")


def _blocca(invoice_id, stato):
    inv = SupplierInvoice.query.filter_by(id=invoice_id).populate_existing().with_for_update().first()
    if inv is None:
        raise FatturaError("Fattura non trovata.")
    if inv.stato != stato:
        raise FatturaError(f"Questa fattura nel frattempo è cambiata: ora è tra le {SupplierInvoice.STATI[inv.stato].lower()}.")
    return inv


def collega(invoice_id, scelte):
    """scelte: {id riga fattura: id riga ordine o None}."""
    inv = _blocca(invoice_id, "da_verificare")
    ammesse = {o.id for o in candidate(inv.economic_subject_id, inv.company_id)}
    for r in inv.lines:
        if r.id in scelte:
            if scelte[r.id] is not None and scelte[r.id] not in ammesse:
                raise FatturaError(f"Riga {r.numero}: quella riga d'ordine non è più disponibile.")
            r.po_line_id = scelte[r.id]
    db.session.commit()
    return inv


def approva(invoice_id, user, motivo=""):
    inv = _blocca(invoice_id, "da_verificare")
    ids = sorted({r.po_line_id for r in inv.lines if r.po_line_id})
    if ids:  # due fatture sullo stesso ordine non si approvano insieme
        db.session.execute(db.select(PurchaseOrderLine).filter(PurchaseOrderLine.id.in_(ids))
                           .order_by(PurchaseOrderLine.id).with_for_update(of=PurchaseOrderLine)
                           .execution_options(populate_existing=True)).all()
    trovate, motivo = differenze(inv), (motivo or "").strip()
    if trovate and not user.puo_forzare:
        raise FatturaError("Questa fattura non torna con l'ordine: può approvarla solo la direzione.")
    if trovate and not motivo:
        raise FatturaError("Scrivi perché la approvi anche se non torna.")
    inv.stato, inv.motivo, inv.differenze = "approvata", motivo[:500] or None, "\n".join(trovate) or None
    inv.decisa_da_id, inv.decisa_il = user.id, datetime.utcnow()
    inv.ledger_stato, inv.ledger_errore, inv.ledger_documento = "", None, None
    db.session.commit()
    return inv


def respingi(invoice_id, user, motivo):
    inv = _blocca(invoice_id, "da_verificare")
    motivo = (motivo or "").strip()
    if not motivo:
        raise FatturaError("Scrivi perché la respingi.")
    inv.stato, inv.motivo, inv.differenze = "respinta", motivo[:500], "\n".join(differenze(inv)) or None
    inv.decisa_da_id, inv.decisa_il = user.id, datetime.utcnow()
    db.session.commit()
    return inv


def riapri(invoice_id):
    """Torna da verificare: se respinta, o se approvata ma non in ragioneria."""
    inv = SupplierInvoice.query.filter_by(id=invoice_id).populate_existing().with_for_update().first()
    if inv is None or inv.stato == "da_verificare":
        raise FatturaError("Questa fattura è già da verificare.")
    if inv.stato == "approvata" and inv.ledger_stato not in ("", "respinta"):
        raise FatturaError("La fattura è già in ragioneria: prima devono respingerla da MasterLedger.")
    inv.stato, inv.motivo, inv.differenze, inv.decisa_da_id, inv.decisa_il = "da_verificare", None, None, None, None
    inv.ledger_errore = None
    db.session.commit()
    return inv
