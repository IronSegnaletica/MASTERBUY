"""Aziende: scelta di quella in cui lavorare (tutti) e anagrafica (amministratore)."""
import re

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import login_required

from blueprints.decorators import commercialista_required
from extensions import db
from models import Company, DocumentSequence, GoodsReceipt, PurchaseOrder, RequestForQuotation, SupplierInvoice
from services.azienda_corrente import set_azienda_corrente

aziende_bp = Blueprint("aziende", __name__)

CAMPI = ("name", "piva", "codice_fiscale", "regime_fiscale", "indirizzo", "cap", "comune", "provincia",
         "codice_destinatario", "pec_destinatario", "iban")


def percorso_interno(url):
    """Solo pagine di quest'app, e non un singolo documento: cambiando
    azienda quel documento non si vedrebbe più."""
    ok = url and re.fullmatch(r"/(?![/\\])[^\\\s]*", url) and not re.search(r"/\d+(/|\?|$)", url)
    return url if ok else None


@aziende_bp.route("/scegli", methods=["GET", "POST"])
@login_required
def scegli():
    aziende = Company.query.filter_by(active=True).order_by(Company.name).all()
    destinazione = percorso_interno(request.values.get("next")) or url_for("dashboard.home")
    if request.method == "POST":
        scelta = request.form.get("company_id", type=int)
        if scelta not in {a.id for a in aziende}:
            flash("Azienda non trovata.", "danger")
            return redirect(url_for(".scegli"))
        set_azienda_corrente(scelta)
        return redirect(destinazione)
    da_verificare = dict(db.session.query(SupplierInvoice.company_id, db.func.count(SupplierInvoice.id))
                         .filter(SupplierInvoice.stato == "da_verificare").group_by(SupplierInvoice.company_id)
                         .execution_options(tutte_le_aziende=True).all())
    return render_template("aziende/scegli.html", aziende=aziende, da_verificare=da_verificare,
                           destinazione=destinazione)


@aziende_bp.route("/")
@login_required
@commercialista_required
def lista():
    return render_template("aziende/lista.html", senza_azienda=_senza_azienda(),
                           aziende=Company.query.order_by(Company.active.desc(), Company.name).all())


CON_AZIENDA = (PurchaseOrder, GoodsReceipt, RequestForQuotation)


def _senza_azienda():
    """Documenti arrivati da MasterLedger senza un'azienda: finché non si assegnano non si vedono."""
    return sum(m.query.filter(m.company_id.is_(None)).execution_options(tutte_le_aziende=True).count() for m in CON_AZIENDA)


def _doppi(azienda_id):
    """Numeri che nell'azienda scelta esistono già."""
    trovati = []
    for m, campo in ((PurchaseOrder, PurchaseOrder.doc_number), (GoodsReceipt, GoodsReceipt.doc_number),
                     (RequestForQuotation, RequestForQuotation.rfq_number)):
        usati = db.select(campo).filter(m.company_id == azienda_id)
        trovati += [n for (n,) in db.session.query(campo).filter(m.company_id.is_(None), campo.in_(usati))
                    .execution_options(tutte_le_aziende=True)]
    return trovati


@aziende_bp.route("/assegna", methods=["POST"])
@login_required
@commercialista_required
def assegna():
    azienda = db.get_or_404(Company, request.form.get("company_id", type=int) or 0)
    doppi = _doppi(azienda.id)
    if doppi:
        flash(f"In {azienda.name} ci sono già documenti con lo stesso numero: {', '.join(doppi[:5])}.", "danger")
        return redirect(url_for(".lista"))
    n = sum(m.query.filter(m.company_id.is_(None)).execution_options(tutte_le_aziende=True)
            .update({"company_id": azienda.id}) for m in CON_AZIENDA)
    for m, campo, tipo, prefisso in ((PurchaseOrder, PurchaseOrder.doc_number, "OA", "33"),
                                     (GoodsReceipt, GoodsReceipt.doc_number, "GR", "34"),
                                     (RequestForQuotation, RequestForQuotation.rfq_number, "RFQ", "35")):
        numeri = [x for (x,) in db.session.query(campo).filter(m.company_id == azienda.id).execution_options(tutte_le_aziende=True)]
        DocumentSequence.non_prima_di(tipo, prefisso, azienda.id, numeri)
    db.session.commit()
    flash(f"{n} documenti assegnati a {azienda.name}.", "success")
    return redirect(url_for(".lista"))


def _piva_valida(piva):
    if not re.fullmatch(r"\d{11}", piva):
        return False
    cifre = [int(c) for c in piva]
    somma = sum(cifre[0:10:2]) + sum((2 * c) - 9 if c > 4 else 2 * c for c in cifre[1:10:2])
    return (10 - somma % 10) % 10 == cifre[10]


def _compila(azienda):
    """Riempie l'azienda dal modulo. Ritorna il primo errore, o None."""
    v = {c: request.form.get(c, "").strip() for c in CAMPI}
    for c in ("codice_fiscale", "regime_fiscale", "provincia", "codice_destinatario"):
        v[c] = v[c].upper()
    v["piva"] = v["piva"].upper().removeprefix("IT").replace(" ", "")
    v["iban"] = v["iban"].upper().replace(" ", "")
    if not v["name"]:
        return "Scrivi il nome dell'azienda."
    if not _piva_valida(v["piva"]):
        return "La partita IVA non è corretta: controlla le 11 cifre."
    doppia = Company.query.filter(Company.piva == v["piva"], Company.id != azienda.id).first() if azienda.id \
        else Company.query.filter_by(piva=v["piva"]).first()
    if doppia:
        return f"Questa partita IVA è già di {doppia.name}."
    if v["cap"] and not re.fullmatch(r"\d{5}", v["cap"]):
        return "Il CAP deve avere 5 cifre."
    if v["provincia"] and not re.fullmatch(r"[A-Z]{2}", v["provincia"]):
        return "La provincia si scrive con la sigla, per esempio PG."
    for campo, valore in v.items():
        limite = Company.__table__.c[campo].type.length
        if len(valore) > limite:
            return f"Un dato è troppo lungo ({campo}: massimo {limite} caratteri)."
        setattr(azienda, campo, valore or None)
    azienda.regime_fiscale = azienda.regime_fiscale or "RF01"
    azienda.codice_fiscale = azienda.codice_fiscale or azienda.piva
    return None


@aziende_bp.route("/nuova", methods=["GET", "POST"])
@login_required
@commercialista_required
def nuova():
    azienda = Company(nazione="IT")
    if request.method == "POST":
        with db.session.no_autoflush:
            codice = request.form.get("code", "").strip().upper()
            errore = _compila(azienda)
            if errore is None and not re.fullmatch(r"[A-Z0-9]{2,10}", codice):
                errore = "Il codice va da 2 a 10 lettere o numeri, senza spazi."
            if errore is None and Company.query.filter_by(code=codice).first():
                errore = f"Il codice {codice} è già usato."
        if errore is None:
            azienda.code = codice
            db.session.add(azienda)
            db.session.commit()
            flash(f"{azienda.name} aggiunta.", "success")
            return redirect(url_for(".lista"))
        flash(errore, "danger")
    return render_template("aziende/scheda.html", azienda=azienda, nuova=True)


@aziende_bp.route("/<int:company_id>", methods=["GET", "POST"])
@login_required
@commercialista_required
def scheda(company_id):
    azienda = db.get_or_404(Company, company_id)
    if request.method == "POST":
        with db.session.no_autoflush:
            errore = _compila(azienda)
        attiva = request.form.get("active") == "1"
        if errore is None and not attiva and Company.query.filter(
                Company.active.is_(True), Company.id != azienda.id).first() is None:
            errore = "Deve restare almeno un'azienda attiva."
        if errore is None:
            azienda.active = attiva
            db.session.commit()
            flash(f"{azienda.name}: dati salvati.", "success")
            return redirect(url_for(".lista"))
        db.session.rollback()
        flash(errore, "danger")
    return render_template("aziende/scheda.html", azienda=azienda, nuova=False)
