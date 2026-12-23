"""Test di regressione — verifica fattura."""
from decimal import Decimal

from extensions import db
from models import Account, EconomicSubject, InvoiceInstallment, JournalEntry, Material, PurchaseOrder, PurchaseOrderLine


def _prepare_mm_order():
    for code, name, account_type in [
        ("150000", "Magazzino materie prime", "patrimoniale_attivo"),
        ("165000", "Ricevimenti da fatturare", "patrimoniale_passivo"),
        ("460000", "Varianze prezzo", "costo"),
        ("154000", "IVA a credito", "patrimoniale_attivo"),
        ("210000", "Debiti fornitori", "patrimoniale_passivo"),
    ]:
        if not Account.query.filter_by(code=code).first():
            db.session.add(Account(code=code, name=name, account_type=account_type))
    supplier = EconomicSubject.query.filter_by(code="F0001").one()
    material = Material(code="MP-T3", description="Materia prima test", material_type="ROH",
                        purchase_destination="wms")
    po = PurchaseOrder(doc_number="4500000099", economic_subject_id=supplier.id)
    db.session.add_all([material, po])
    db.session.flush()
    line = PurchaseOrderLine(po_id=po.id, material_id=material.id, qty=Decimal("10"), price=Decimal("5"))
    db.session.add(line)
    db.session.commit()
    return po.id, line.id, material.id


def test_invoice_verification_creates_installments_for_scadenzario(login, app):
    """Bug: le fatture create dal three-way match MM non generavano mai rate
    (InvoiceInstallment) — restavano invisibili allo Scadenzario, a
    differenza di ogni altra fattura fornitore (AP manuale, import XML)."""
    with app.app_context():
        po_id, line_id, mat_id = _prepare_mm_order()

    login.post("/mm/goods-receipts", data={
        "po_ids[]": po_id, "ddt_vendor_ref": "DDT-T3", "ddt_date": "2026-08-01",
        "posting_date": "2026-08-01", f"recv_qty_{line_id}": "10.000",
    })
    resp = login.post("/mm/invoice-verification", data={
        "po_id": po_id, "invoice_ref": "FT-T3-1", "invoice_date": "2026-08-05",
        "posting_date": "2026-08-05", "vat_rate": "22",
        f"inv_qty_{line_id}": "10.000", f"inv_price_{line_id}": "5.00",
    })
    assert resp.status_code == 302

    with app.app_context():
        invoice = JournalEntry.query.filter_by(doc_type="KR", reference="FT-T3-1").one()
        installments = InvoiceInstallment.query.filter_by(entry_id=invoice.id).all()
        assert len(installments) == 1
        assert installments[0].amount == invoice.gross_amount
        entry_id = invoice.id

    resp2 = login.post(f"/mm/invoice-verification/{entry_id}/elimina")
    assert resp2.status_code == 302
    with app.app_context():
        assert InvoiceInstallment.query.filter_by(entry_id=entry_id).count() == 0
        assert JournalEntry.query.get(entry_id) is None
