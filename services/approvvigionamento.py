"""services/approvvigionamento.py — cosa ordinare, entro quando, e cosa rischia di arrivare tardi.

Giacenze, impegni dei clienti (con date e distinte base) e ordini vecchi vengono
da MasterLogistic; per Iron Wood da IronProduction. Scorte, lotti e tempi vengono
dagli articoli di SalesFlow. Gli ordini aperti sono quelli di MasterBuy.
"""
import time
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from statistics import median

from flask import current_app

from extensions import db
from models import (EconomicSubject, GoodsReceipt, GoodsReceiptLine, Material, PurchaseOrder, PurchaseOrderLine,
                    RequestForQuotation, SupplierInvoice, SupplierQuotation)
from services import ironproduction_client, logistic_client, salesflow_client

ZERO = Decimal("0")
DURATA = 120       # secondi: le letture dagli altri programmi si riusano
MISURE_MINIME = 3  # consegne necessarie per fidarsi del tempo misurato
_letture = {}


def dimentica():
    _letture.clear()


def _una_volta(chiave, funzione):
    buona = _letture.get(chiave)
    if buona and time.monotonic() - buona[0] < DURATA:
        return buona[1]
    valore = funzione()
    _letture[chiave] = (time.monotonic(), valore)
    return valore


def _num(v):
    try:
        n = Decimal(str(v if v not in (None, "") else 0).replace(",", "."))
        return n if n.is_finite() else ZERO
    except InvalidOperation:
        return ZERO


def _giorno(testo):
    try:
        return datetime.strptime(str(testo or "").strip(), "%d/%m/%Y").date()
    except ValueError:
        return None


# ── Dati dagli altri programmi ──────────────────────────────────
def fonte(azienda):
    """Da dove arrivano le giacenze di quest'azienda: 'wms', 'wood' o None."""
    cfg = current_app.config
    if azienda.code == cfg["MASTERLOGISTIC_AZIENDA"] and cfg["MASTERLOGISTIC_URL"]:
        return "wms"
    if azienda.code == cfg["IRONPRODUCTION_WOOD_AZIENDA"] and cfg["IRONPRODUCTION_URL"]:
        return "wood"
    return None


def _da_wms(parametri):
    righe = {}
    for r in _una_volta("lista", logistic_client.get_lista_fabbisogni):
        righe[str(r["codice"])] = {
            "descrizione": r.get("descrizione") or "", "fornitore": r.get("fornitore") or "", "stock": _num(r.get("esistenza")),
            "impegnato": _num(r.get("impegnato")), "scorta": _num(r.get("scorta_minima")),
            "assemblato": bool(r.get("assemblato")), "sottoscorta": _num(r.get("sottoscorta")),
            # gli ordini di MasterBuy, se il magazzino li conta già, si tolgono: si sommano qui
            "altri_ordini": max(_num(r.get("ordinato")) - _num(r.get("ordinato_masterbuy")), ZERO),
            "impegni": [{"cliente": i.get("cliente") or "", "ordine": i.get("conferma") or "", "qty": _num(i.get("quantita")),
                         "data": _giorno(i.get("data_consegna"))} for i in r.get("impegni") or []]}
    # La lista tace sugli articoli senza ordini clienti e sopra la scorta del
    # magazzino: servono se in SalesFlow la scorta è più alta.
    altri = [c for c, p in parametri.items() if _scorta(p) and c not in {k.upper() for k in righe}]
    if altri:
        magazzino = {str(k).upper(): (k, v) for k, v in _una_volta("magazzino", logistic_client.get_magazzino).items() if isinstance(v, dict)}
        for c in altri:
            if c in magazzino:
                sku, v = magazzino[c]
                righe[sku] = {"descrizione": v.get("desc") or "", "fornitore": v.get("fornitore") or "", "stock": _num(v.get("stock")),
                              "impegnato": ZERO, "scorta": _num(v.get("scorta_minima")), "assemblato": False, "sottoscorta": ZERO,
                              "altri_ordini": max(_num(v.get("ordinati")) - _num(v.get("ordinati_masterbuy")), ZERO), "impegni": []}
    return righe


def _da_wood():
    dati = _una_volta("wood", lambda: ironproduction_client.get_giacenza_wood(timeout=20))
    return {str(r["codice"]): {
        "descrizione": r.get("descrizione") or "", "fornitore": "", "stock": _num(r.get("quantita")), "impegnato": _num(r.get("impegnato")),
        "scorta": _num(r.get("scorta_minima")), "assemblato": False, "sottoscorta": ZERO, "altri_ordini": _num(r.get("ordinato")),
        "impegni": []} for r in dati.get("righe", [])}


def _scorta(p):
    return max(_num(p.get("min_stock")), _num(p.get("reorder_point")))


# ── Ordini aperti e tempi dei fornitori ─────────────────────────
def righe_aperte(azienda, solo_magazzino=False):
    q = (PurchaseOrderLine.query.join(PurchaseOrder).join(Material, PurchaseOrderLine.material_id == Material.id)
         .filter(PurchaseOrder.company_id == azienda.id, PurchaseOrderLine.qty > PurchaseOrderLine.qty_received))
    if solo_magazzino:  # ciò che va in officina o in nessun magazzino non rifornisce il WMS
        q = q.filter(db.or_(Material.purchase_destination.is_(None), Material.purchase_destination == "wms"))
    return q.order_by(PurchaseOrder.doc_date, PurchaseOrderLine.id).execution_options(tutte_le_aziende=True).all()


def consegne(azienda):
    """Righe d'ordine arrivate del tutto, con il giorno dell'ultimo arrivo."""
    ultimo = db.func.max(GoodsReceipt.doc_date)
    q = (db.session.query(PurchaseOrder, PurchaseOrderLine.material_id, ultimo)
         .select_from(PurchaseOrderLine).join(PurchaseOrder, PurchaseOrderLine.po_id == PurchaseOrder.id)
         .join(GoodsReceiptLine, GoodsReceiptLine.po_line_id == PurchaseOrderLine.id)
         .join(GoodsReceipt, GoodsReceiptLine.receipt_id == GoodsReceipt.id)
         .filter(PurchaseOrder.company_id == azienda.id, GoodsReceipt.is_reversed.isnot(True),
                 PurchaseOrderLine.qty_received >= PurchaseOrderLine.qty)
         .group_by(PurchaseOrder.id, PurchaseOrderLine.id, PurchaseOrderLine.material_id))
    return [(po, materiale, giorno) for po, materiale, giorno in q if giorno >= po.doc_date]


def _tempi(azienda):
    """(fornitore, articolo) o (fornitore, None) → giorni misurati, uno per consegna."""
    tempi = {}
    for po, materiale, giorno in consegne(azienda):
        giorni = (giorno - po.doc_date).days
        tempi.setdefault((po.economic_subject_id, materiale), []).append(giorni)
        tempi.setdefault((po.economic_subject_id, None), []).append(giorni)
    return tempi


def _tempo(tempi, offerte, fornitore, materiale, p):
    """(giorni, da dove viene) oppure (None, '')."""
    f, m = fornitore.id if fornitore else None, materiale.id if materiale else None
    misurati = tempi.get((f, m), []) if m else []
    if len(misurati) >= MISURE_MINIME:
        return round(median(misurati)), "misurato sull'articolo"
    dichiarato = _num(p.get("supply_days")) or _num(p.get("global_lead_days"))
    if dichiarato:
        return int(dichiarato), "scheda articolo"
    if len(tempi.get((f, None), [])) >= MISURE_MINIME:
        return round(median(tempi[(f, None)])), "misurato sul fornitore"
    if offerte.get((f, m)) is not None:
        return offerte[(f, m)], "ultima offerta"
    return None, ""


# ── Cosa ordinare ───────────────────────────────────────────────
def calcola(azienda):
    """{'righe': [...], 'avvisi': [...], 'fonte': …}. Le righe comprendono anche
    gli articoli coperti: servono alla pagina dei ritardi."""
    origine, avvisi, parametri = fonte(azienda), [], {}
    if origine is None:
        return {"righe": [], "avvisi": [], "fonte": None}
    if salesflow_client.configurato():
        try:
            parametri = _una_volta(("parametri", azienda.piva), lambda: salesflow_client.get_parametri(azienda.piva))
        except salesflow_client.SalesFlowError as e:
            avvisi.append(f"{e}: scorte e lotti sono quelli del magazzino, senza i parametri degli articoli.")
    try:
        dati = _da_wms(parametri) if origine == "wms" else _da_wood()
    except (logistic_client.LogisticError, ironproduction_client.IronProductionError) as e:
        return {"righe": [], "avvisi": [str(e)], "fonte": origine, "errore": True}

    articoli = {m.code.strip().upper(): m for m in Material.query}
    fornitori = EconomicSubject.query.filter_by(is_supplier=True, active=True).all()
    per_piva = {f.piva: f for f in fornitori if f.piva}
    per_nome = {f.name.strip().casefold(): f for f in fornitori}
    in_arrivo = {}
    for r in righe_aperte(azienda, solo_magazzino=origine == "wms"):
        in_arrivo.setdefault(r.material.code.strip().upper(), []).append(r)
    ultimi = {}
    for r in (PurchaseOrderLine.query.join(PurchaseOrder).filter(PurchaseOrder.company_id == azienda.id)
              .order_by(PurchaseOrder.doc_date, PurchaseOrderLine.id)):
        ultimi[r.material_id] = r
    offerte = {(o.economic_subject_id, o.rfq.material_id): o.lead_days for o in SupplierQuotation.query.join(RequestForQuotation)
               .filter(RequestForQuotation.company_id == azienda.id, SupplierQuotation.lead_days.isnot(None)).order_by(SupplierQuotation.id)}
    tempi, oggi, righe = _tempi(azienda), date.today(), []

    for codice, d in dati.items():
        chiave = codice.strip().upper()
        p, m, aperte = parametri.get(chiave, {}), articoli.get(chiave), in_arrivo.get(chiave, [])
        nostri = sum((r.qty - r.qty_received for r in aperte), ZERO)
        scorta = ZERO if d["assemblato"] else _scorta(p) or d["scorta"]
        # Di un prodotto che si assembla si comprano i componenti: vale il conto del magazzino.
        lordo = d["sottoscorta"] if d["assemblato"] else max(scorta + d["impegnato"] - d["stock"], ZERO)
        manca = max(lordo - d["altri_ordini"] - nostri, ZERO)
        impegni = sorted(d["impegni"], key=lambda i: (i["data"] or date.max, i["ordine"]))
        attese = _scoperti(impegni, d["stock"])
        scoperti = _scoperti(impegni, d["stock"] + d["altri_ordini"] + nostri) if manca else []
        ultimo = ultimi.get(m.id) if m else None
        fornitore = (per_piva.get(p.get("supplier_vat")) or (ultimo.po.party if ultimo and ultimo.po.party in fornitori else None)
                     or per_nome.get(d["fornitore"].strip().casefold()))
        giorni, da_dove = _tempo(tempi, offerte, fornitore, m, p)
        serve = next((i["data"] for i in scoperti if i["data"]), None)
        entro = serve - timedelta(days=giorni + int(_num(p.get("safety_lead_days")))) if serve and giorni is not None else None
        prezzo = ultimo.price if ultimo else m.standard_cost if m and m.standard_cost else _num(p.get("standard_cost"))
        righe.append({
            "codice": codice, "descrizione": d["descrizione"] or p.get("description") or "", "material": m,
            "um": m.uom if m else p.get("unit") or "NR", "stock": d["stock"], "impegnato": d["impegnato"], "scorta": scorta,
            "altri_ordini": d["altri_ordini"], "nostri": nostri, "aperte": aperte, "manca": manca, "proposta": _lotto(manca, p),
            "attese": attese, "scoperti": scoperti, "serve": serve, "entro": entro, "giorni": giorni, "da_dove": da_dove,
            "ritardo": bool((entro and entro < oggi) or (serve and serve < oggi)),
            "fornitore": fornitore, "fornitore_nome": d["fornitore"] or p.get("supplier_name") or "", "prezzo": prezzo})
    righe.sort(key=lambda r: (not r["ritardo"], r["entro"] or r["serve"] or date.max, not r["scoperti"], r["codice"]))
    return {"righe": righe, "avvisi": avvisi, "fonte": origine}


def _scoperti(impegni, disponibile):
    """Gli impegni che la quantità disponibile non copre, servendo prima le date più vicine."""
    fuori = []
    for i in impegni:
        preso = min(max(disponibile, ZERO), i["qty"])
        disponibile -= preso
        if i["qty"] > preso:
            fuori.append({**i, "qty": i["qty"] - preso})
    return fuori


def _lotto(manca, p):
    if not manca:
        return ZERO
    qty, lotto = max(manca, _num(p.get("reorder_min"))), _num(p.get("reorder_lot"))
    return (qty / lotto).to_integral_value(rounding=ROUND_CEILING) * lotto if lotto else qty


# ── Ritardi e fornitori ─────────────────────────────────────────
def ritardi(azienda):
    """Le righe d'ordine da ricevere, con i clienti che le aspettano."""
    calcolo, oggi = calcola(azienda), date.today()
    attese = {}
    for r in calcolo["righe"]:
        coda = _scoperti(r["attese"], r["altri_ordini"])  # prima arrivano gli ordini vecchi del magazzino
        for riga in sorted(r["aperte"], key=lambda x: (x.po.delivery_due_date or date.max, x.id)):
            residuo, serviti = riga.qty - riga.qty_received, []
            while coda and residuo > 0:
                preso = min(residuo, coda[0]["qty"])
                serviti.append({**coda[0], "qty": preso})
                residuo -= preso
                coda = coda[1:] if preso == coda[0]["qty"] else [{**coda[0], "qty": coda[0]["qty"] - preso}, *coda[1:]]
            attese[riga.id] = serviti
    righe = []
    for riga in righe_aperte(azienda):
        arrivo, clienti = riga.po.delivery_due_date, attese.get(riga.id, [])
        prima = min((c["data"] for c in clienti if c["data"]), default=None)
        if arrivo and arrivo < oggi:
            stato, peso = f"In ritardo di {(oggi - arrivo).days} giorni", 0
        elif prima and ((arrivo and arrivo > prima) or prima < oggi):
            stato, peso = "Arriva dopo la consegna al cliente", 1
        elif arrivo is None:
            stato, peso = "Senza data di consegna", 2
        elif not riga.po.confirmed:
            stato, peso = "Non confermato dal fornitore", 3
        else:
            stato, peso = "In tempo", 4
        righe.append({"riga": riga, "arrivo": arrivo, "clienti": clienti, "stato": stato, "peso": peso})
    righe.sort(key=lambda r: (r["peso"], r["arrivo"] or date.max, r["riga"].id))
    return {"righe": righe, "avvisi": calcolo["avvisi"], "fonte": calcolo["fonte"]}


def pagella(azienda):
    """Per fornitore: tempi reali, puntualità e fatture approvate con differenze."""
    voci = {}

    def voce(f):
        return voci.setdefault(f.id, {"fornitore": f, "giorni": [], "puntuali": 0, "con_data": 0, "ritardi": [], "fatture": 0, "storte": 0})
    for po, _, giorno in consegne(azienda):
        if po.party is None:
            continue
        v, promessa = voce(po.party), po.promised_date or po.delivery_due_date
        v["giorni"].append((giorno - po.doc_date).days)
        if promessa:
            v["con_data"] += 1
            if giorno <= promessa:
                v["puntuali"] += 1
            else:
                v["ritardi"].append((giorno - promessa).days)
    for f in SupplierInvoice.query.filter_by(company_id=azienda.id, stato="approvata").filter(SupplierInvoice.tipo_documento != "TD04"):
        v = voce(f.party)
        v["fatture"] += 1
        v["storte"] += bool(f.differenze)
    for v in voci.values():
        v["tempo"] = round(median(v["giorni"])) if v["giorni"] else None
        v["puntualita"] = round(v["puntuali"] * 100 / v["con_data"]) if v["con_data"] else None
        v["ritardo_medio"] = round(sum(v["ritardi"]) / len(v["ritardi"])) if v["ritardi"] else None
    return sorted(voci.values(), key=lambda v: (v["puntualita"] if v["puntualita"] is not None else 101, v["fornitore"].name))
