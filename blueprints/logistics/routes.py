"""Consegne dai fornitori e magazzino di Iron Wood."""
from datetime import datetime

from flask import Blueprint, jsonify, render_template, request, session
from flask_login import login_required

from extensions import db
from models import PurchaseOrder
from services.azienda_corrente import SESSION_KEY
from services.ironproduction_client import get_giacenza_wood, IronProductionError

logistics_bp = Blueprint("logistics", __name__, template_folder="../../templates/logistics")


def _parse_data_it(s):
    """'gg/mm/aaaa' -> date, oppure None se vuoto/non valido."""
    s = (s or "").strip()
    if not s:
        return None
    try:
        return datetime.strptime(s, "%d/%m/%Y").date()
    except ValueError:
        return None


# Il magazzino di Iron Wood sta in IronProduction, che calcola già tutto.
@logistics_bp.route("/magazzino-wood")
@login_required
def magazzino_wood():
    q = request.args.get("q", "").strip()
    errore = None
    righe = []
    try:
        dati = get_giacenza_wood(q=q)
        righe = dati.get("righe", [])
    except IronProductionError as e:
        errore = str(e)
    return render_template("logistics/magazzino_wood.html", righe=righe, errore=errore, q=q)


# ══════════════════════════════════════════════════════════════
# ORDINI FORNITORE — card stile MasterLogistic
# ══════════════════════════════════════════════════════════════
@logistics_bp.route("/ordini-fornitori")
@login_required
def ordini_fornitori():
    ordini = (
        PurchaseOrder.query.order_by(PurchaseOrder.priority, PurchaseOrder.doc_date.desc()).all()
    )
    cards = []
    for o in ordini:
        if o.status == "fatturato":
            continue  # ciclo chiuso, non interessa il cruscotto operativo
        tot = sum(float(l.qty) for l in o.lines) or 1
        ricevuto = sum(float(l.qty_received or 0) for l in o.lines)
        perc = round(ricevuto / tot * 100)

        if perc >= 100:
            stato = "EVASI"
        elif not o.confirmed:
            stato = "DA_CONFERMARE"
        elif ricevuto > 0:
            stato = "IN_ARRIVO"
        elif o.pickup_mode == "ritiriamo_noi":
            stato = "DA_RITIRARE"
        else:
            stato = "CONFERMATO"

        cards.append({"ordine": o, "perc": perc, "stato": stato})
    return render_template("logistics/ordini_fornitori.html", cards=cards)


@logistics_bp.route("/ordini-fornitori/<int:order_id>/conferma", methods=["POST"])
@login_required
def mm_conferma_toggle(order_id):
    o = db.first_or_404(db.select(PurchaseOrder).filter_by(id=order_id))
    o.segna_conferma(not o.confirmed)
    db.session.commit()
    return jsonify({"ok": True, "confirmed": o.confirmed})


@logistics_bp.route("/ordini-fornitori/<int:order_id>/consegna", methods=["POST"])
@login_required
def mm_consegna(order_id):
    o = db.first_or_404(db.select(PurchaseOrder).filter_by(id=order_id))
    data = request.get_json(silent=True) or request.form
    o.segna_consegna(_parse_data_it(data.get("data")))
    db.session.commit()
    return jsonify({"ok": True, "data": o.delivery_due_date.strftime("%d/%m/%Y") if o.delivery_due_date else ""})


@logistics_bp.route("/ordini-fornitori/<int:order_id>/ritiro", methods=["POST"])
@login_required
def mm_ritiro(order_id):
    o = db.first_or_404(db.select(PurchaseOrder).filter_by(id=order_id))
    data = request.get_json(silent=True) or request.form
    valore = data.get("pickup_mode")
    if valore not in ("consegnano_loro", "ritiriamo_noi"):
        return jsonify({"ok": False, "error": "valore non valido"}), 400
    o.pickup_mode = valore
    db.session.commit()
    return jsonify({"ok": True, "pickup_mode": o.pickup_mode})


@logistics_bp.route("/ordini-fornitori/riordina", methods=["POST"])
@login_required
def mm_riordina():
    data = request.get_json(silent=True) or {}
    for i, order_id in enumerate(data.get("ids", [])):
        PurchaseOrder.query.filter_by(id=order_id, company_id=session.get(SESSION_KEY)).update({"priority": i})
    db.session.commit()
    return jsonify({"ok": True})
