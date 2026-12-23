"""Pagina iniziale di MasterBuy."""
from flask import Blueprint, render_template
from flask_login import login_required

from extensions import db
from models import GoodsReceipt, PurchaseOrder, PurchaseOrderLine, RequestForQuotation

dashboard_bp = Blueprint("dashboard", __name__, template_folder="../../templates/dashboard")


@dashboard_bp.route("/")
@login_required
def home():
    da_verificare = (db.session.query(PurchaseOrderLine.po_id)
                     .filter(PurchaseOrderLine.qty_received > PurchaseOrderLine.qty_invoiced)
                     .distinct().count())
    return render_template(
        "dashboard/home.html",
        numeri=[
            ("Richieste di offerta aperte", RequestForQuotation.query.filter_by(status="aperta").count(), "mm.rfqs"),
            ("Ordini fornitore aperti", PurchaseOrder.query.filter(PurchaseOrder.status != "fatturato").count(), "mm.purchase_orders"),
            ("Entrate merci registrate", GoodsReceipt.query.filter_by(is_reversed=False).count(), "mm.goods_receipts"),
            ("Ordini con fattura da verificare", da_verificare, "mm.invoice_verification"),
        ],
    )
