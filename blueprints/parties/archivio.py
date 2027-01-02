"""Pagine dell'archivio unico. File uguale in MasterLedger e MasterBuy: si aggancia al blueprint dei soggetti."""
from decimal import Decimal

from flask import abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import login_required

from blueprints.decorators import commercialista_required
from extensions import db
from models import EconomicSubject, PaymentTerm, SubjectLink
from services import archivio
from services.azienda_corrente import get_azienda_corrente


def pagina(soggetti, **extra):
    """L'elenco quando l'archivio è collegato: si legge qui, si crea e si modifica là."""
    azienda, codici = get_azienda_corrente(), {}
    for l in SubjectLink.query.filter(SubjectLink.economic_subject_id.isnot(None)):
        if l.company_id == azienda.id:
            codici[l.economic_subject_id] = l
    return render_template("parties/archivio.html", parties=soggetti, legami=codici, stato=archivio.stato(), dubbi=archivio.dubbi(), doppioni=archivio.doppioni(), solo_qui=archivio.solo_qui(), **extra)


def dati_contabili(party, torna):
    """Le poche cose che restano di questo programma e nell'archivio non ci sono."""
    if request.method == "POST":
        try:
            fido = (request.form.get("credit_limit") or "").strip()
            fido = fido.replace(".", "").replace(",", ".") if "," in fido else fido
            party.credit_limit = Decimal(fido) if fido else None
            if party.credit_limit is not None and not (party.credit_limit.is_finite() and 0 <= party.credit_limit < 10 ** 11):
                raise ValueError
        except (ArithmeticError, ValueError):
            db.session.rollback()
            flash("Castelletto non valido: scrivi un numero, es. 5000,50.", "danger")
        else:
            t = request.form.get("payment_term_id", type=int)
            party.payment_term_id = t if t and db.session.get(PaymentTerm, t) else None
            party.split_payment = request.form.get("split_payment") == "on"
            db.session.commit()
            flash("Dati contabili salvati.", "success")
            return redirect(torna)
    return render_template("parties/contabili.html", party=party, torna=torna, payment_terms=PaymentTerm.query.filter_by(active=True).order_by(PaymentTerm.code).all())


def monta(bp, elenco_json):
    lista = lambda: redirect(url_for("parties.party_list"))

    def azione(fai):
        """Esegue, dice com'è andata e torna all'elenco."""
        try:
            flash(fai(), "success")
        except ValueError as e:
            db.session.rollback()
            flash(str(e), "danger")
        return lista()

    @bp.route("/archivio")
    @login_required
    def apri_archivio():
        """Apre SalesFlow sulla scheda chiesta, o su una nuova: ?vai=supplier · ?soggetto=12"""
        azienda = get_azienda_corrente()
        if not archivio.attivo() or azienda is None:
            return lista()
        vai = request.args.get("vai") if request.args.get("vai") in ("si", "customer", "supplier", "other") else ""
        if request.args.get("soggetto", type=int):
            l = SubjectLink.query.filter_by(economic_subject_id=request.args.get("soggetto", type=int), company_id=azienda.id).order_by(SubjectLink.partner_id).first()
            if l is None:
                flash(f"Questo soggetto non ha ancora una scheda nell'archivio per {azienda.name}: usa «Manda nell'archivio».", "warning")
                return lista()
            vai = l.partner_id
        return redirect(archivio.biglietto(azienda, vai))

    @bp.route("/elenco.json")
    @login_required
    def elenco_aggiornato():
        """Per le pagine aperte: dopo aver creato una scheda in SalesFlow il nome compare senza ricaricare."""
        archivio.aggiorna(forza=True)
        return jsonify(soggetti=elenco_json())

    @bp.route("/archivio/aggiorna", methods=["POST"])
    @login_required
    def aggiorna_archivio():
        archivio.aggiorna(forza=True)
        e = archivio.stato().error
        flash(f"Non aggiornato: {e}." if e else "Archivio aggiornato.", "danger" if e else "success")
        return lista()

    @bp.route("/archivio/manda", methods=["POST"])
    @login_required
    def manda_in_archivio():
        ids, azienda = request.form.getlist("soggetto", type=int), get_azienda_corrente()

        def fai():
            usi, fatti = archivio.usati(), 0
            for s in EconomicSubject.query.filter(EconomicSubject.id.in_(ids)).all():
                archivio.manda(s, usi.get(s.id) or {azienda.id})
                fatti += 1
            if not fatti:
                raise ValueError("Scegli almeno un nome.")
            return f"{fatti} nell'archivio unico."
        return azione(fai)

    @bp.route("/archivio/dubbio/<int:partner_id>", methods=["POST"])
    @login_required
    def dubbio(partner_id):
        stesso = request.form.get("stesso") == "1"
        return azione(lambda: archivio.sciogli_dubbio(partner_id, stesso) or ("Abbinato alla scheda dell'archivio." if stesso else "Creato come soggetto diverso."))

    @bp.route("/archivio/unisci", methods=["POST"])
    @login_required
    @commercialista_required
    def unisci():
        def fai():
            s, tolto = archivio.unisci(request.form.get("tieni", type=int), request.form.get("togli", type=int))
            return f"{tolto} unito a {s.code} {s.name}: i suoi documenti sono passati lì."
        return azione(fai)
