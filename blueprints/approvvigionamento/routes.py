"""Cosa ordinare, ritardi e fornitori, e l'elenco degli ordini aperti per MasterLogistic."""
import hmac
from datetime import date

from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from blueprints.mm.routes import _numero
from extensions import db
from models import Company, DocumentSequence, EconomicSubject, Material, PurchaseOrder, PurchaseOrderLine
from services import approvvigionamento as ap
from services.azienda_corrente import get_azienda_corrente
from services.castelletto import esposizione_fornitore

approvvigionamento_bp = Blueprint("approvvigionamento", __name__)
api_bp = Blueprint("ordini_api", __name__)


@approvvigionamento_bp.route("/cosa-ordinare")
@login_required
def cosa_ordinare():
    if request.args.get("aggiorna"):
        ap.dimentica()
        return redirect(url_for(".cosa_ordinare"))
    dati = ap.calcola(get_azienda_corrente())
    return render_template("approvvigionamento/cosa_ordinare.html", **{**dati, "righe": [r for r in dati["righe"] if r["manca"]]},
                           oggi=date.today(), fornitori=EconomicSubject.query.filter_by(is_supplier=True, active=True).order_by(EconomicSubject.name).all())


@approvvigionamento_bp.route("/cosa-ordinare", methods=["POST"])
@login_required
def ordina():
    """Un ordine per fornitore con le righe scelte. O tutti o nessuno."""
    azienda, per_fornitore = get_azienda_corrente(), {}
    try:
        for i in request.form.getlist("riga", type=int):
            codice = (request.form.get(f"codice_{i}") or "").strip()
            fornitore = db.session.get(EconomicSubject, request.form.get(f"fornitore_{i}", type=int) or 0)
            if not codice or fornitore is None or not fornitore.is_supplier or not fornitore.active:
                raise ValueError(f"{codice}: scegli il fornitore.")
            qty = _numero(f"qty_{i}", f"{codice}, quantità")
            prezzo = _numero(f"prezzo_{i}", f"{codice}, prezzo", decimali=4)
            if qty <= 0 or prezzo < 0:
                raise ValueError(f"{codice}: quantità e prezzo devono essere positivi.")
            m = Material.query.filter(db.func.upper(Material.code) == codice.upper()).first()
            if m is None:
                if len(codice) > 30:
                    raise ValueError(f"{codice}: codice troppo lungo, crea prima l'articolo.")
                m = Material(code=codice, description=(request.form.get(f"descrizione_{i}") or codice)[:200], material_type="ROH",
                             uom=(request.form.get(f"um_{i}") or "NR")[:10], standard_cost=prezzo, purchase_destination="wms")
                db.session.add(m)
                db.session.flush()
            per_fornitore.setdefault(fornitore, []).append((PurchaseOrderLine(material_id=m.id, qty=qty, price=prezzo), request.form.get(f"serve_{i}")))
        if not per_fornitore:
            raise ValueError("Scegli almeno un articolo.")
        creati = []
        for fornitore, scelte in per_fornitore.items():
            righe = [r for r, _ in scelte]
            valore = sum(r.qty * r.price for r in righe)
            if fornitore.credit_limit is not None and esposizione_fornitore(fornitore.id, azienda.id) + valore > fornitore.credit_limit:
                raise ValueError(f"{fornitore.name}: con questo ordine superi il limite di {fornitore.credit_limit:.2f} €. "
                                 "Se vuoi farlo lo stesso, crealo da Ordini ai fornitori.")
            date_ = sorted(d for _, d in scelte if d)
            po = PurchaseOrder(doc_number=DocumentSequence.next_number("OA", "33", company_id=azienda.id), doc_date=date.today(),
                               economic_subject_id=fornitore.id, company_id=azienda.id, created_by_id=current_user.id, lines=righe,
                               note=f"Serve entro il {date.fromisoformat(date_[0]):%d/%m/%Y}" if date_ else "")
            db.session.add(po)
            creati.append((po, fornitore))
        db.session.commit()
        flash("Ordini creati: " + ", ".join(f"{po.doc_number} a {f.name}" for po, f in creati) + ".", "success")
        return redirect(url_for("mm.purchase_orders"))
    except ValueError as e:
        db.session.rollback()
        flash(str(e), "danger")
        return redirect(url_for(".cosa_ordinare"))


@approvvigionamento_bp.route("/ritardi")
@login_required
def ritardi():
    azienda = get_azienda_corrente()
    return render_template("approvvigionamento/ritardi.html", **ap.ritardi(azienda), pagella=ap.pagella(azienda))


@api_bp.route("/api/ordini-aperti")
def ordini_aperti():
    """Per MasterLogistic: la merce ancora da ricevere destinata al suo magazzino."""
    atteso = current_app.config["ORDINI_API_TOKEN"]
    if not atteso:
        return jsonify(errore="Chiave non impostata: ORDINI_API_TOKEN."), 503
    dato = request.headers.get("Authorization", "")
    dato = dato[7:].strip() if dato.startswith("Bearer ") else ""
    if not hmac.compare_digest(dato.encode(), atteso.encode()):
        return jsonify(errore="Non autorizzato."), 401
    azienda = Company.query.filter_by(code=current_app.config["MASTERLOGISTIC_AZIENDA"]).first_or_404()
    return jsonify(righe=[{
        "numero": r.po.doc_number, "fornitore": r.po.party.name if r.po.party else "", "codice": r.material.code,
        "qta": str(r.qty - r.qty_received), "confermato": r.po.confirmed,
        "data_consegna": r.po.delivery_due_date.strftime("%d/%m/%Y") if r.po.delivery_due_date else ""}
        for r in ap.righe_aperte(azienda, solo_magazzino=True)])
