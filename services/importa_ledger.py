"""services/importa_ledger.py — porta qui gli acquisti che stavano in MasterLedger.

Si lancia da solo all'avvio se c'è la variabile LEDGER_DATABASE_URL e MasterBuy
è ancora vuoto; una volta riuscito non si ripete. In MasterLedger legge e basta.
"""
from sqlalchemy import create_engine, text

from extensions import db
from models import (Company, DocumentSequence, EconomicSubject, GoodsReceipt, GoodsReceiptLine, Material, PaymentTerm,
                    PaymentTermInstallment, PurchaseOrder, PurchaseOrderLine, RequestForQuotation, SupplierQuotation)


def _url(url):
    return "postgresql+psycopg2://" + url.split("://", 1)[1] if url.startswith(("postgres://", "postgresql://")) else url


def vuoto():
    return not any(db.session.query(m.id).execution_options(tutte_le_aziende=True).first()
                   for m in (EconomicSubject, Material, PurchaseOrder, RequestForQuotation, GoodsReceipt))


def importa(url):
    """Tutto o niente. Ritorna quanti record per tipo."""
    motore = create_engine(_url(url), connect_args={"connect_timeout": 15} if url.startswith("postgres") else {})
    try:
        with motore.connect() as c:
            if c.dialect.name == "postgresql":
                c.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
            conteggi = _copia(lambda t: [dict(r) for r in c.execute(text(f"SELECT * FROM {t} ORDER BY id")).mappings()])
        db.session.commit()
        return conteggi
    except Exception:
        db.session.rollback()
        raise
    finally:
        motore.dispose()


def _copia(leggi):
    def crea(modello, r, **cambi):
        """Copia i campi con lo stesso nome; id e collegamenti si rifanno qui."""
        campi = {c.name for c in modello.__table__.columns if c.name != "id" and not c.foreign_keys}
        o = modello(**{k: v for k, v in r.items() if k in campi and v is not None} | cambi)
        db.session.add(o)
        return o

    aziende = {}
    for r in leggi("companies"):
        a = Company.query.filter_by(piva=r["piva"]).first() if r["piva"] else None
        aziende[r["id"]] = a or Company.query.filter_by(code=r["code"]).first() or crea(Company, r)
    termini = {}
    rate = leggi("payment_term_installments")
    for r in leggi("payment_terms_master"):
        t = PaymentTerm.query.filter_by(code=r["code"]).first()
        if t is None:
            t = crea(PaymentTerm, r)
            t.installments = [PaymentTermInstallment(numero_rata=x["numero_rata"], percentuale=x["percentuale"],
                                                     giorni=x["giorni"], fine_mese=x["fine_mese"])
                              for x in rate if x["payment_term_id"] == r["id"]]
        termini[r["id"]] = t

    ordini_l, offerte_l, righe_l = leggi("purchase_orders"), leggi("supplier_quotations"), leggi("purchase_order_lines")
    usati = {r["economic_subject_id"] for r in ordini_l + offerte_l}
    soggetti = {r["id"]: crea(EconomicSubject, r, is_supplier=True, payment_term=termini.get(r["payment_term_id"]))
                for r in leggi("economic_subjects") if r["is_supplier"] or r["id"] in usati}
    articoli = {r["id"]: crea(Material, r) for r in leggi("materials")}
    ordini = {r["id"]: crea(PurchaseOrder, r, company=aziende.get(r["company_id"]), party=soggetti.get(r["economic_subject_id"]),
                        promised_date=r.get("delivery_due_date") if r.get("confirmed") else None)
              for r in ordini_l}
    righe = {r["id"]: crea(PurchaseOrderLine, r, po=ordini[r["po_id"]], material=articoli[r["material_id"]],
                           qty_invoiced_prior=r["qty_invoiced"] or 0) for r in righe_l}
    entrate = {}
    for r in leggi("goods_receipts"):
        o = ordini.get(r["po_id"])
        entrate[r["id"]] = crea(GoodsReceipt, r, po=o, company=aziende.get(r["company_id"]) or (o.company if o else None))
    for r in leggi("goods_receipt_lines"):
        crea(GoodsReceiptLine, r, receipt=entrate[r["receipt_id"]], po_line=righe[r["po_line_id"]])
    richieste = {r["id"]: crea(RequestForQuotation, r, company=aziende.get(r["company_id"]), material=articoli[r["material_id"]])
                 for r in leggi("requests_for_quotation")}
    for r in offerte_l:
        crea(SupplierQuotation, r, rfq=richieste[r["rfq_id"]], supplier=soggetti[r["economic_subject_id"]],
             purchase_order=ordini.get(r["purchase_order_id"]))
    db.session.flush()
    # La numerazione continua dall'ultimo numero usato, contatori e documenti insieme.
    contatori = {(r["doc_type"], r["company_id"]): r["prefix"] + str(r["current_number"]) for r in leggi("document_sequences")}
    for tipo, prefisso, documenti, campo in (("OA", "33", ordini, "doc_number"), ("GR", "34", entrate, "doc_number"),
                                             ("RFQ", "35", richieste, "rfq_number")):
        for vecchio, a in aziende.items():
            numeri = [getattr(d, campo) for d in documenti.values() if d.company_id == a.id]
            DocumentSequence.non_prima_di(tipo, prefisso, a.id, numeri + [contatori.get((tipo, vecchio), "")])
    return {"fornitori": len(soggetti), "articoli": len(articoli), "ordini": len(ordini), "entrate merci": len(entrate),
            "richieste di offerta": len(richieste)}
