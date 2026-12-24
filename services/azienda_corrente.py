"""services/azienda_corrente.py — in quale azienda si sta lavorando.

La si sceglie all'ingresso e vale per tutto: i documenti nuovi nascono lì, e
ogni lettura del database è filtrata QUI, non pagina per pagina. Chi deve
guardare oltre lo dice con .execution_options(tutte_le_aziende=True).
"""
from flask import has_request_context, session
from sqlalchemy import event, select
from sqlalchemy.orm import with_loader_criteria

from extensions import db
from models import (Company, GoodsReceipt, GoodsReceiptLine, PurchaseOrder, PurchaseOrderLine,
                    RequestForQuotation, SupplierInvoice, SupplierInvoiceLine)

SESSION_KEY = "azienda_corrente_id"


def _id_corrente():
    return session.get(SESSION_KEY) if has_request_context() else None


def get_azienda_corrente():
    """L'azienda scelta, o None se non è ancora stata scelta."""
    azienda_id = _id_corrente()
    azienda = db.session.get(Company, azienda_id) if azienda_id else None
    return azienda if azienda is not None and azienda.active else None


def set_azienda_corrente(company_id):
    session[SESSION_KEY] = int(company_id)


def _criteri(azienda_id):
    def dentro(tabella):
        return select(tabella.c.id).where(tabella.c.company_id == azienda_id)
    return [with_loader_criteria(m, m.company_id == azienda_id)
            for m in (PurchaseOrder, GoodsReceipt, RequestForQuotation, SupplierInvoice)] + [
        with_loader_criteria(PurchaseOrderLine, PurchaseOrderLine.po_id.in_(dentro(PurchaseOrder.__table__))),
        with_loader_criteria(GoodsReceiptLine, GoodsReceiptLine.receipt_id.in_(dentro(GoodsReceipt.__table__))),
        with_loader_criteria(SupplierInvoiceLine, SupplierInvoiceLine.invoice_id.in_(dentro(SupplierInvoice.__table__))),
    ]


@event.listens_for(db.session, "do_orm_execute")
def _solo_azienda_corrente(stato):
    azienda_id = _id_corrente()
    if (azienda_id and stato.is_select and not stato.is_column_load
            and not stato.execution_options.get("tutte_le_aziende")):
        stato.statement = stato.statement.options(*_criteri(azienda_id))
