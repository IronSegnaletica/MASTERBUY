from sqlalchemy import create_engine, text

from extensions import db
from models import Company, DocumentSequence, EconomicSubject, Material, PurchaseOrder
from services import importa_ledger


def _ledger(percorso):
    """Un MasterLedger in miniatura, con le stesse colonne che si leggono."""
    e = create_engine(f"sqlite:///{percorso}")
    with e.begin() as c:
        for s in (
            "CREATE TABLE companies (id, code, name, piva)", "INSERT INTO companies VALUES (8,'IRSE','Iron','03841450541'),(9,'ZZ','Nuova','11111111111')",
            "CREATE TABLE payment_terms_master (id, code, description)", "INSERT INTO payment_terms_master VALUES (3,'T30','30 gg')",
            "CREATE TABLE payment_term_installments (id, payment_term_id, numero_rata, percentuale, giorni, fine_mese)",
            "INSERT INTO payment_term_installments VALUES (1,3,1,100,30,0)",
            "CREATE TABLE economic_subjects (id, code, name, is_supplier, is_customer, payment_term_id, split_payment)",
            "INSERT INTO economic_subjects VALUES (5,'F5','Fornitore',1,0,3,0),(6,'C6','Cliente',0,1,NULL,0)",
            "CREATE TABLE materials (id, code, description, standard_cost, sales_price)", "INSERT INTO materials VALUES (4,'ART','Articolo',2,9)",
            "CREATE TABLE purchase_orders (id, doc_number, economic_subject_id, company_id)",
            "INSERT INTO purchase_orders VALUES (1,'3300000007',5,8),(2,'3300000008',5,NULL)",
            "CREATE TABLE purchase_order_lines (id, po_id, material_id, qty, price, qty_received, qty_invoiced)",
            "INSERT INTO purchase_order_lines VALUES (1,1,4,10,2,10,4),(2,2,4,1,2,0,0)",
            "CREATE TABLE goods_receipts (id, doc_number, po_id, company_id)", "INSERT INTO goods_receipts VALUES (1,'3400000002',1,8)",
            "CREATE TABLE goods_receipt_lines (id, receipt_id, po_line_id, qty)", "INSERT INTO goods_receipt_lines VALUES (1,1,1,10)",
            "CREATE TABLE requests_for_quotation (id, rfq_number, material_id, company_id, qty)",
            "CREATE TABLE supplier_quotations (id, rfq_id, economic_subject_id, purchase_order_id, unit_price)",
            "CREATE TABLE document_sequences (id, doc_type, prefix, company_id, current_number)", "INSERT INTO document_sequences VALUES (1,'OA','33',8,5)"):
            c.execute(text(s))
    return f"sqlite:///{percorso}"


def test_porta_gli_acquisti_e_continua_la_numerazione(login, tmp_path):
    for m in (EconomicSubject, Material):
        m.query.delete()
    db.session.commit()
    assert importa_ledger.vuoto()
    assert importa_ledger.importa(_ledger(tmp_path / "l.db"))["ordini"] == 2
    assert not importa_ledger.vuoto()
    irse = Company.query.filter_by(code="IRSE").one()
    po = PurchaseOrder.query.filter_by(company_id=irse.id).one()
    assert po.lines[0].qty_received == 10 and po.lines[0].qty_invoiced == 4
    assert [s.code for s in EconomicSubject.query] == ["F5"] and po.party.payment_term.installments[0].giorni == 30
    login.post("/aziende/assegna", data={"company_id": irse.id})
    db.session.expire_all()
    assert PurchaseOrder.query.filter_by(company_id=None).count() == 0
    assert DocumentSequence.next_number("OA", "33", irse.id) == "3300000009"
    assert DocumentSequence.next_number("GR", "34", irse.id) == "3400000003"
