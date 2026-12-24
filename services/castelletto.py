"""services/castelletto.py — quanto abbiamo già ordinato a un fornitore.

Il castelletto (EconomicSubject.credit_limit) si confronta con gli ordini non
ancora fatturati dell'azienda corrente. Le fatture già approvate e non pagate
stanno in MasterLedger e qui non si contano.
"""
from decimal import Decimal

from models import PurchaseOrder


def esposizione_fornitore(vendor_id, company_id):
    ordini = PurchaseOrder.query.filter_by(economic_subject_id=vendor_id, company_id=company_id)
    return sum((max(Decimal(r.qty) - Decimal(r.qty_invoiced or 0), Decimal("0")) * Decimal(r.price)
                for o in ordini for r in o.lines), Decimal("0"))
