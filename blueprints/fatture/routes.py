"""Fatture in arrivo dai fornitori: carico, verifica, approvazione, invio."""
import io

from flask import Blueprint, abort, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user, login_required

from extensions import db
from models import SupplierInvoice
from services import fatture as sf
from services import ledger_client as ledger
from services.azienda_corrente import get_azienda_corrente, set_azienda_corrente

fatture_bp = Blueprint("fatture", __name__)


@fatture_bp.route("/")
@login_required
def lista():
    stato = request.args.get("stato", "da_verificare")
    if stato not in SupplierInvoice.STATI:
        abort(404)
    fatture = SupplierInvoice.query.filter_by(stato=stato).order_by(
        SupplierInvoice.data.desc(), SupplierInvoice.id.desc()).limit(500).all()
    conteggi = {s: SupplierInvoice.query.filter_by(stato=s).count() for s in SupplierInvoice.STATI}
    return render_template("fatture/lista.html", fatture=fatture, stato=stato, conteggi=conteggi, tipi=sf.TIPI,
                           differenze={f.id: len(sf.differenze(f)) for f in fatture} if stato == "da_verificare" else {},
                           da_inviare=SupplierInvoice.query.filter_by(stato="approvata", ledger_stato="").count(),
                           ledger_attivo=ledger.configurato())


@fatture_bp.route("/carica", methods=["POST"])
@login_required
def carica():
    file = [f for f in request.files.getlist("xml_file") if f.filename]
    if not file:
        flash("Scegli uno o più file XML.", "warning")
    corrente, nuove = get_azienda_corrente(), []
    for f in file:
        try:
            inv, nuova = sf.importa(f.read(), f.filename)
        except sf.FatturaError as e:
            db.session.rollback()
            flash(f"{f.filename}: {e}", "danger")
            continue
        if nuova:
            nuove.append(inv.id)
        nome = f"La fattura {inv.numero} di {inv.party.name}"
        if not nuova:
            flash(f"{nome} c'era già: non è stata duplicata.", "warning")
        if corrente and inv.company_id != corrente.id:
            if len(file) == 1:
                set_azienda_corrente(inv.company_id)
                flash(f"{nome} è di {inv.company.name}: ti ho spostato lì.", "warning")
            else:
                flash(f"{nome} è di {inv.company.name}: la trovi in quell'azienda.", "warning")
        if len(file) == 1:
            return redirect(url_for(".dettaglio", invoice_id=inv.id))
    if nuove:
        flash(f"Fatture caricate: {len(nuove)}.", "success")
    return redirect(url_for(".lista"))


@fatture_bp.route("/<int:invoice_id>")
@login_required
def dettaglio(invoice_id):
    inv = db.first_or_404(db.select(SupplierInvoice).filter_by(id=invoice_id))
    return render_template("fatture/dettaglio.html", inv=inv, tipi=sf.TIPI,
                           differenze=sf.differenze(inv) if inv.stato == "da_verificare" else (inv.differenze or "").split("\n"),
                           ordini=sf.candidate(inv.economic_subject_id, inv.company_id) if inv.stato == "da_verificare" else [],
                           ledger_attivo=ledger.configurato())


def _scelte():
    """{riga fattura: riga ordine} dal modulo; None = senza ordine."""
    return {int(k[4:]): int(v) if v.isdigit() else None for k, v in request.form.items()
            if k.startswith("riga") and k[4:].isdigit()}


@fatture_bp.route("/<int:invoice_id>/collega", methods=["POST"])
@login_required
def collega(invoice_id):
    return _esegui(invoice_id, lambda: sf.collega(invoice_id, _scelte()), "Collegamenti salvati.")


@fatture_bp.route("/<int:invoice_id>/approva", methods=["POST"])
@login_required
def approva(invoice_id):
    def azione():
        inv = sf.approva(invoice_id, current_user, request.form.get("motivo"))
        if ledger.invia(inv):
            flash("È già in ragioneria, da registrare.", "success")
        elif not ledger.configurato():
            flash("L'invio in ragioneria non è ancora collegato: la fattura resta qui, da inviare.", "warning")
        else:
            flash(f"Non è ancora in ragioneria. {inv.ledger_errore}", "warning")
    return _esegui(invoice_id, azione, "Fattura approvata.")


@fatture_bp.route("/<int:invoice_id>/respingi", methods=["POST"])
@login_required
def respingi(invoice_id):
    return _esegui(invoice_id, lambda: sf.respingi(invoice_id, current_user, request.form.get("motivo")),
                   "Fattura respinta: non passa in ragioneria.")


@fatture_bp.route("/<int:invoice_id>/riapri", methods=["POST"])
@login_required
def riapri(invoice_id):
    def azione():
        inv = db.first_or_404(db.select(SupplierInvoice).filter_by(id=invoice_id))
        if inv.stato == "approvata":  # la ragioneria potrebbe averla già presa
            if inv.ledger_stato == "da_registrare":
                ledger.aggiorna(inv)
            elif not inv.ledger_stato and ledger.NON_RISPONDE == inv.ledger_errore and not ledger.invia(inv) \
                    and ledger.NON_RISPONDE == inv.ledger_errore:
                raise sf.FatturaError("MasterLedger non risponde: non so se ha già preso la fattura. Riprova più tardi.")
        sf.riapri(invoice_id)
    return _esegui(invoice_id, azione, "Fattura riaperta: è di nuovo da verificare.")


def _esegui(invoice_id, azione, messaggio):
    try:
        azione()
        flash(messaggio, "success")
    except sf.FatturaError as e:
        db.session.rollback()
        flash(str(e), "danger")
    return redirect(url_for(".dettaglio", invoice_id=invoice_id))


@fatture_bp.route("/ragioneria", methods=["POST"])
@login_required
def ragioneria():
    """Manda le approvate non ancora inviate e aggiorna lo stato delle altre."""
    if not ledger.configurato():
        flash("L'invio in ragioneria non è ancora collegato: mancano LEDGER_URL e LEDGER_API_TOKEN.", "warning")
        return redirect(url_for(".lista", stato="approvata"))
    q = SupplierInvoice.query.filter_by(stato="approvata")
    inviate = errori = 0
    for inv in q.filter_by(ledger_stato="").order_by(SupplierInvoice.id).limit(50).all():
        if ledger.invia(inv):
            inviate += 1
            continue
        errori += 1
        if inv.ledger_errore == ledger.NON_RISPONDE:
            break
    if not errori:
        for inv in q.filter_by(ledger_stato="da_registrare").order_by(SupplierInvoice.id).limit(50).all():
            if not ledger.aggiorna(inv):
                errori += 1
                break
    flash(f"Inviate in ragioneria: {inviate}." + (f" Non riuscite: {errori}, il motivo è scritto sulla fattura." if errori else ""),
          "warning" if errori else "success")
    return redirect(url_for(".lista", stato="approvata"))


@fatture_bp.route("/<int:invoice_id>/xml")
@login_required
def xml(invoice_id):
    inv = db.first_or_404(db.select(SupplierInvoice).filter_by(id=invoice_id))
    nome = inv.file_name[:-4] if inv.file_name.lower().endswith(".p7m") else inv.file_name
    return send_file(io.BytesIO(inv.xml), mimetype="application/xml", as_attachment=True, download_name=nome)
