"""Pagina iniziale: cosa c'è da fare oggi."""
from datetime import date

from flask import Blueprint, render_template, url_for
from flask_login import login_required

from models import PurchaseOrder, RequestForQuotation, SupplierInvoice

dashboard_bp = Blueprint("dashboard", __name__, template_folder="../../templates/dashboard")


@dashboard_bp.route("/")
@login_required
def home():
    def conta(modello, *filtri):
        return modello.query.filter(*filtri).count()
    ordini = PurchaseOrder.query.all()
    F = SupplierInvoice
    return render_template("dashboard/home.html", numeri=[
        ("Fatture da verificare", conta(F, F.stato == "da_verificare"), url_for("fatture.lista")),
        ("Approvate da inviare in ragioneria", conta(F, F.stato == "approvata", F.ledger_stato == ""),
         url_for("fatture.lista", stato="approvata")),
        ("Respinte dalla ragioneria", conta(F, F.stato == "approvata", F.ledger_stato == "respinta"),
         url_for("fatture.lista", stato="approvata")),
        ("Consegne in ritardo", sum(o.status in ("aperto", "parz. ricevuto") and o.delivery_due_date is not None
                                    and o.delivery_due_date < date.today() for o in ordini), url_for("approvvigionamento.ritardi")),
        ("Ordini in attesa di merce", sum(o.status in ("aperto", "parz. ricevuto") for o in ordini), url_for("mm.purchase_orders")),
        ("Merce arrivata senza fattura", sum(any((r.qty_received or 0) > r.qty_invoiced for r in o.lines) for o in ordini),
         url_for("mm.purchase_orders")),
        ("Richieste di offerta aperte", conta(RequestForQuotation, RequestForQuotation.status != "ordinata"), url_for("mm.rfqs")),
    ])
