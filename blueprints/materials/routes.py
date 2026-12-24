"""Anagrafica degli articoli che si comprano."""
from flask import Blueprint, render_template, redirect, url_for, request, flash, jsonify
from flask_login import login_required

from extensions import db
from models import Material

materials_bp = Blueprint("materials", __name__, template_folder="../../templates/materials")


def _purchase_destination(form):
    """Legge purchase_destination dal form: stringa valida, o None se vuoto
    ('non ancora classificato' — l'Entrata Merci lo richiederà quando serve,
    non lo forziamo qui per non rompere la creazione di prodotti finiti che
    vendiamo soltanto e non compriamo mai)."""
    value = (form.get("purchase_destination") or "").strip()
    return value if value in Material.PURCHASE_DESTINATIONS else None


@materials_bp.route("/", methods=["GET", "POST"])
@login_required
def material_list():
    if request.method == "POST":
        code = request.form.get("code", "").strip().upper()
        description = request.form.get("description", "").strip()
        if not code or not description:
            flash("Codice e descrizione sono obbligatori.", "danger")
        elif Material.query.filter_by(code=code).first():
            flash(f"Esiste già un articolo con codice {code}.", "danger")
        else:
            m = Material(
                code=code, description=description,
                material_type=request.form.get("material_type") if request.form.get("material_type") in Material.TYPE_LABELS else "ROH",
                uom=request.form.get("uom", "PZ").strip() or "PZ",
                standard_cost=request.form.get("standard_cost", type=float) or 0,
                vat_rate=request.form.get("vat_rate", type=float) or 22,
                purchase_destination=_purchase_destination(request.form),
            )
            db.session.add(m)
            db.session.commit()
            flash(f"Articolo {code} creato.", "success")
            return redirect(url_for("materials.material_list"))

    mats = Material.query.order_by(Material.code).all()
    return render_template("materials/list.html", materials=mats)


@materials_bp.route("/<int:mat_id>/update", methods=["POST"])
@login_required
def material_update(mat_id):
    m = Material.query.get_or_404(mat_id)
    m.standard_cost = request.form.get("standard_cost", type=float) or 0
    m.vat_rate = request.form.get("vat_rate", type=float) or 22
    m.purchase_destination = _purchase_destination(request.form)
    db.session.commit()
    flash(f"Articolo {m.code} aggiornato.", "success")
    return redirect(url_for("materials.material_list"))


@materials_bp.route("/api/search")
@login_required
def api_search():
    """
    Ricerca-mentre-scrivi per il widget autocomplete nei form di riga
    (Preventivi, Ordini Cliente, RFQ, Ordini Fornitore): per codice O
    descrizione, case-insensitive, max 15 risultati — pensata per
    un'anagrafica con centinaia/migliaia di articoli, dove un <select>
    con tutto dentro non è più utilizzabile.
    """
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify([])
    like = f"%{q}%"
    mats = (Material.query.filter_by(active=True)
           .filter(db.or_(Material.code.ilike(like), Material.description.ilike(like)))
           .order_by(Material.code).limit(15).all())
    return jsonify([{
        "id": m.id, "code": m.code, "description": m.description, "uom": m.uom,
        "standard_cost": float(m.standard_cost),
    } for m in mats])
