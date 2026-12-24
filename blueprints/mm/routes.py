"""Acquisti: richieste di offerta → ordini ai fornitori → entrate merci.

Qui contano quantità e prezzi concordati. La fattura si verifica in
blueprints/fatture; la contabilità si fa in MasterLedger.
"""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from extensions import db
from models import (DocumentSequence, EconomicSubject, GoodsReceipt, GoodsReceiptLine, Material, PurchaseOrder,
                    PurchaseOrderLine, RequestForQuotation, RfqDelivery, SupplierInvoice, SupplierInvoiceLine,
                    SupplierQuotation)
from services.azienda_corrente import get_azienda_corrente
from services.castelletto import esposizione_fornitore
from services.fatture import numero_it
from services.ironproduction_client import IronProductionError, carica_magazzino_produzione
from services.logistic_client import LogisticError, get_fabbisogni_acquisto
from services.rfq_delivery import RfqDeliveryError, send_rfq_email

mm_bp = Blueprint("mm", __name__, template_folder="../../templates/mm")

RIGHE_ORDINE = 40


def _data(nome, etichetta, obbligatoria=True):
    raw = (request.form.get(nome) or "").strip()
    if not raw and not obbligatoria:
        return None
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"{etichetta}: data mancante o non valida.")


def _numero(nome, etichetta, default=None, decimali=3):
    """Numero scritto con virgola o punto; il default vale solo a campo vuoto."""
    raw = (request.form.get(nome) or "").strip()
    if not raw:
        if default is None:
            raise ValueError(f"{etichetta}: valore obbligatorio.")
        return Decimal(default)
    try:
        valore = Decimal(raw.replace(",", "."))
    except InvalidOperation:
        raise ValueError(f"{etichetta}: numero non valido.")
    if not valore.is_finite() or abs(valore) >= 10**9:
        raise ValueError(f"{etichetta}: numero non valido.")
    return round(valore, decimali)


def _fornitori():
    return EconomicSubject.query.filter_by(active=True, is_supplier=True).order_by(EconomicSubject.name).all()


def _fornitore_scelto(nome="vendor_id"):
    v = db.session.get(EconomicSubject, request.form.get(nome, type=int) or 0)
    if v is None or not v.is_supplier or not v.active:
        raise ValueError("Scegli il fornitore.")
    return v


def _blocca_righe(ids):
    """Rilegge e blocca le righe d'ordine: niente doppie registrazioni."""
    return {r.id: r for r in db.session.execute(
        db.select(PurchaseOrderLine).filter(PurchaseOrderLine.id.in_(ids)).order_by(PurchaseOrderLine.id)
        .with_for_update(of=PurchaseOrderLine).execution_options(populate_existing=True)).scalars()}


# ── Ordini ai fornitori ─────────────────────────────────────────
@mm_bp.route("/purchase-orders", methods=["GET", "POST"])
@login_required
def purchase_orders():
    bozza, oltre = [], None
    if request.method == "POST":
        try:
            for i in range(1, RIGHE_ORDINE + 1):
                m = db.session.get(Material, request.form.get(f"material_id_{i}", type=int) or 0)
                if m is not None:
                    bozza.append({"m": m, "qty": request.form.get(f"qty_{i}", ""), "price": request.form.get(f"price_{i}", "")})
                elif (request.form.get(f"qty_{i}") or "").strip():
                    raise ValueError(f"Riga {i}: scegli l'articolo dall'elenco che compare mentre scrivi.")
            po, oltre = _crea_ordine()
            if po is not None:
                flash(f"Ordine {po.doc_number} creato.", "success")
                return redirect(url_for(".purchase_orders"))
        except ValueError as e:
            db.session.rollback()
            flash(str(e), "danger")
    return render_template("mm/purchase_orders.html", fornitori=_fornitori(), bozza=bozza, oltre=oltre,
                           righe_max=RIGHE_ORDINE, oggi=date.today().isoformat(),
                           pos=PurchaseOrder.query.order_by(PurchaseOrder.id.desc()).all())


def _crea_ordine():
    """(ordine, None), oppure (None, avviso) se supera il castelletto e manca la conferma."""
    fornitore = _fornitore_scelto()
    righe = []
    for i in range(1, RIGHE_ORDINE + 1):
        m = db.session.get(Material, request.form.get(f"material_id_{i}", type=int) or 0)
        if m is None:
            continue
        qty = _numero(f"qty_{i}", f"{m.code}, quantità")
        price = _numero(f"price_{i}", f"{m.code}, prezzo", default=m.standard_cost, decimali=4)
        if qty <= 0 or price < 0:
            raise ValueError(f"{m.code}: quantità e prezzo devono essere positivi.")
        righe.append(PurchaseOrderLine(material_id=m.id, qty=qty, price=price))
    if not righe:
        raise ValueError("Inserisci almeno un articolo.")
    azienda = get_azienda_corrente()
    valore = sum((r.qty * r.price for r in righe), Decimal("0"))
    if fornitore.credit_limit is not None and not request.form.get("conferma_castelletto"):
        aperto = esposizione_fornitore(fornitore.id, azienda.id)
        if aperto + valore > fornitore.credit_limit:
            return None, (f"Con {fornitore.name} hai già ordini aperti per {aperto:.2f} €: con questo arrivi a "
                          f"{aperto + valore:.2f} €, oltre il limite di {fornitore.credit_limit:.2f} €.")
    po = PurchaseOrder(doc_number=DocumentSequence.next_number("OA", "33", company_id=azienda.id),
                       doc_date=_data("doc_date", "Data ordine"), economic_subject_id=fornitore.id,
                       company_id=azienda.id, delivery_due_date=_data("delivery_due_date", "Consegna prevista", False),
                       note=request.form.get("note", "").strip()[:255], created_by_id=current_user.id, lines=righe)
    db.session.add(po)
    db.session.commit()
    return po, None


@mm_bp.route("/purchase-orders/<int:po_id>")
@login_required
def purchase_order(po_id):
    po = db.first_or_404(db.select(PurchaseOrder).filter_by(id=po_id))
    ids = [r.id for r in po.lines]
    return render_template(
        "mm/purchase_order.html", po=po,
        entrate=GoodsReceipt.query.filter(GoodsReceipt.lines.any(GoodsReceiptLine.po_line_id.in_(ids))).order_by(GoodsReceipt.id).all(),
        fatture=SupplierInvoice.query.filter(SupplierInvoice.lines.any(SupplierInvoiceLine.po_line_id.in_(ids))).order_by(SupplierInvoice.id).all())


@mm_bp.route("/purchase-orders/<int:po_id>/elimina", methods=["POST"])
@login_required
def purchase_order_elimina(po_id):
    po = db.first_or_404(db.select(PurchaseOrder).filter_by(id=po_id))
    ids = [r.id for r in po.lines]
    _blocca_righe(ids)
    if GoodsReceiptLine.query.filter(GoodsReceiptLine.po_line_id.in_(ids)).first() or any(r.qty_invoiced for r in po.lines) \
            or SupplierInvoiceLine.query.filter(SupplierInvoiceLine.po_line_id.in_(ids)).first():
        db.session.rollback()
        flash(f"L'ordine {po.doc_number} ha già entrate merci o fatture collegate: non si può eliminare.", "danger")
        return redirect(url_for(".purchase_order", po_id=po_id))
    numero = po.doc_number
    SupplierQuotation.query.filter_by(purchase_order_id=po.id).update({"purchase_order_id": None})
    db.session.delete(po)
    db.session.commit()
    flash(f"Ordine {numero} eliminato.", "success")
    return redirect(url_for(".purchase_orders"))


# ── Entrate merci ───────────────────────────────────────────────
@mm_bp.route("/goods-receipts", methods=["GET", "POST"])
@login_required
def goods_receipts():
    if request.method == "POST":
        try:
            _ricevi()
        except ValueError as e:
            db.session.rollback()
            flash(str(e), "danger")
        return redirect(url_for(".goods_receipts"))
    aperti = [p for p in PurchaseOrder.query.order_by(PurchaseOrder.id.desc()).all()
              if any(r.qty > (r.qty_received or 0) for r in p.lines)]
    return render_template("mm/goods_receipts.html", aperti=aperti, oggi=date.today().isoformat(),
                           scelto=request.args.get("ordine", type=int),
                           entrate=GoodsReceipt.query.order_by(GoodsReceipt.id.desc()).limit(300).all())


def _ricevi():
    ids = request.form.getlist("po_ids[]", type=int)
    ordini = PurchaseOrder.query.filter(PurchaseOrder.id.in_(ids)).order_by(PurchaseOrder.id).all()
    if not ordini:
        raise ValueError("Scegli almeno un ordine.")
    if len({p.economic_subject_id for p in ordini}) > 1:
        raise ValueError("Gli ordini scelti sono di fornitori diversi: un DDT è di un fornitore solo.")
    azienda = get_azienda_corrente()
    righe = _blocca_righe([r.id for p in ordini for r in p.lines])
    gr = GoodsReceipt(doc_date=_data("ddt_date", "Data del DDT"), po_id=ordini[0].id, company_id=azienda.id,
                      ddt_vendor_ref=request.form.get("ddt_vendor_ref", "").strip()[:60], created_by_id=current_user.id)
    officina = []
    for r in righe.values():
        residuo = r.qty - (r.qty_received or 0)
        qty = _numero(f"recv_qty_{r.id}", f"{r.material.code}, quantità ricevuta", default=0)
        if qty < 0:
            raise ValueError(f"{r.material.code}: la quantità non può essere negativa.")
        if not qty:
            continue
        if qty > residuo:
            raise ValueError(f"{r.material.code}: arrivati {numero_it(qty)}, ma dell'ordine ne mancano solo {numero_it(residuo)}.")
        if r.material.purchase_destination not in Material.PURCHASE_DESTINATIONS:
            raise ValueError(f"{r.material.code}: in Articoli manca dove va la merce (magazzino, officina o nessuno).")
        gr.lines.append(GoodsReceiptLine(po_line_id=r.id, qty=qty))
        r.qty_received = (r.qty_received or 0) + qty
        if r.material.purchase_destination == "iron_production":
            officina.append((r.material.code, qty))
    if not gr.lines:
        raise ValueError("Scrivi almeno una quantità arrivata.")
    gr.doc_number = DocumentSequence.next_number("GR", "34", company_id=azienda.id)
    db.session.add(gr)
    db.session.commit()
    flash(f"Entrata merci {gr.doc_number} registrata.", "success")
    # Dopo il salvataggio: se IronProduction non risponde l'entrata resta. Niente
    # tentativi automatici, perché di là un secondo invio caricherebbe il doppio.
    errori = []
    for codice, qty in officina:
        try:
            carica_magazzino_produzione(sku=codice, quantita=float(qty), doc_riferimento=gr.doc_number,
                                        note=f"Entrata merci {gr.doc_number}")
        except IronProductionError as e:
            errori.append(f"{codice}: {e}")
    if errori:
        flash("Il carico in officina (IronProduction) non è andato a buon fine, va fatto a mano lì. " + "; ".join(errori), "warning")


@mm_bp.route("/goods-receipts/<int:receipt_id>/annulla", methods=["POST"])
@login_required
def goods_receipt_annulla(receipt_id):
    motivo = (request.form.get("reason") or "").strip()
    gr = GoodsReceipt.query.filter_by(id=receipt_id).populate_existing().with_for_update().first_or_404()
    try:
        if gr.is_reversed:
            raise ValueError("Questa entrata merci è già annullata.")
        if not motivo:
            raise ValueError("Scrivi perché la annulli.")
        righe = _blocca_righe([l.po_line_id for l in gr.lines])
        tolte = {}
        for l in gr.lines:
            tolte[l.po_line_id] = tolte.get(l.po_line_id, 0) + l.qty
        for i, qty in tolte.items():
            r = righe[i]
            if r.qty_received - qty < r.qty_invoiced:
                raise ValueError(f"{r.material.code}: la fattura di questa merce è già approvata, l'entrata non si annulla.")
            r.qty_received -= qty
        gr.is_reversed, gr.reversal_reason = True, motivo[:255]
        gr.reversed_at, gr.reversed_by_id = datetime.utcnow(), current_user.id
        db.session.commit()
        flash(f"Entrata merci {gr.doc_number} annullata: la merce torna da ricevere.", "success")
        if any(righe[i].material.purchase_destination == "iron_production" for i in tolte):
            flash("Attenzione: il carico in officina (IronProduction) va tolto a mano lì.", "warning")
    except ValueError as e:
        db.session.rollback()
        flash(str(e), "danger")
    return redirect(url_for(".goods_receipts"))


# ── Richieste di offerta ────────────────────────────────────────
def _usa_wms():
    """Il fabbisogno del WMS riguarda una sola azienda."""
    azienda = get_azienda_corrente()
    return bool(current_app.config["MASTERLOGISTIC_URL"] and azienda
                and azienda.code == current_app.config["MASTERLOGISTIC_AZIENDA"])


@mm_bp.route("/rfq", methods=["GET", "POST"])
@login_required
def rfqs():
    if request.method == "POST":
        try:
            m = db.session.get(Material, request.form.get("material_id", type=int) or 0)
            qty = _numero("qty", "Quantità")
            if m is None or qty <= 0:
                raise ValueError("Scegli un articolo e una quantità.")
            azienda = get_azienda_corrente()
            rfq = RequestForQuotation(
                rfq_number=DocumentSequence.next_number("RFQ", "35", company_id=azienda.id), material_id=m.id, qty=qty,
                company_id=azienda.id, required_date=_data("required_date", "Consegna richiesta", False),
                notes=request.form.get("notes", "").strip()[:300], created_by_id=current_user.id)
            db.session.add(rfq)
            db.session.commit()
            flash(f"Richiesta di offerta {rfq.rfq_number} creata.", "success")
        except ValueError as e:
            db.session.rollback()
            flash(str(e), "danger")
        return redirect(url_for(".rfqs"))
    fabbisogni, errore = [], None
    if _usa_wms():
        try:
            fabbisogni = get_fabbisogni_acquisto()
        except LogisticError as e:
            errore = str(e)
    articoli = {m.code.strip().upper(): m for m in Material.query.filter_by(active=True)}
    for riga in fabbisogni:
        riga["material"] = articoli.get(str(riga["sku"]).strip().upper())
    return render_template("mm/rfqs.html", rfqs=RequestForQuotation.query.order_by(RequestForQuotation.id.desc()).all(),
                           vendors=_fornitori(), usa_wms=_usa_wms(), wms_needs=fabbisogni, wms_error=errore)


@mm_bp.route('/rfq/<int:rfq_id>/elimina', methods=['POST'])
@login_required
def rfq_elimina(rfq_id):
    """Elimina una Richiesta di Preventivo — blocca se una delle offerte
    ricevute è già stata trasformata in Ordine d'acquisto: elimina prima
    quell'ordine (le altre offerte non selezionate si eliminano insieme
    alla RFQ, in automatico)."""
    rfq = db.first_or_404(db.select(RequestForQuotation).filter_by(id=rfq_id))
    if any(o.purchase_order_id is not None for o in rfq.offers):
        flash(f"La RFQ {rfq.rfq_number} ha già un'offerta trasformata in Ordine d'acquisto — "
              f"elimina prima quell'ordine.", "danger")
        return redirect(url_for('mm.rfqs'))
    rfq_number = rfq.rfq_number
    db.session.delete(rfq)  # le offerte (SupplierQuotation) cascade
    db.session.commit()
    flash(f"Richiesta d'offerta {rfq_number} eliminata.", "success")
    return redirect(url_for('mm.rfqs'))

@mm_bp.route('/rfq/da-fabbisogni', methods=['POST'])
@login_required
def rfq_from_wms_needs():
    """Crea RFQ dai fabbisogni correnti WMS e le inoltra ai fornitori selezionati."""
    if not _usa_wms():
        return redirect(url_for('mm.rfqs'))
    vendor_ids = request.form.getlist('vendor_ids', type=int)
    requested = request.form.getlist('sku')
    quantities = request.form
    if not requested:
        flash('Seleziona almeno un fabbisogno WMS.', 'danger'); return redirect(url_for('mm.rfqs'))
    if not vendor_ids:
        flash('Seleziona almeno un fornitore destinatario.', 'danger'); return redirect(url_for('mm.rfqs'))
    vendors = EconomicSubject.query.filter(EconomicSubject.id.in_(vendor_ids), EconomicSubject.active.is_(True), EconomicSubject.is_supplier.is_(True)).all()
    if not vendors:
        flash('I fornitori selezionati non sono validi.', 'danger'); return redirect(url_for('mm.rfqs'))
    try:
        current = {str(x['sku']): x for x in get_fabbisogni_acquisto()}
    except LogisticError as e:
        flash(f"MasterLogistic-WMS non raggiungibile: {e}", "danger")
        return redirect(url_for('mm.rfqs'))
    materials = {m.code.strip().upper(): m for m in Material.query.filter_by(active=True).all()}
    created, sent, failed, skipped = [], 0, [], []
    azienda = get_azienda_corrente()
    try:
        for sku in requested:
            row = current.get(sku)
            mat = materials.get(str(sku).strip().upper())
            if not row or not mat:
                skipped.append(sku); continue
            qty = Decimal(str(quantities.get('qty_' + sku, row['fabbisogno_netto'])).replace(',', '.'))
            if qty <= 0: continue
            rfq = RequestForQuotation(
                rfq_number=DocumentSequence.next_number('RFQ', '35', company_id=azienda.id),
                material_id=mat.id, qty=qty, company_id=azienda.id,
                notes=(f'Generata dal fabbisogno: giacenza {row.get("stock", 0)}, '
                      f'impegnato su ordini {row.get("impegnato", 0)}, in arrivo {row.get("in_arrivo", 0)}.'),
                created_by_id=current_user.id)
            db.session.add(rfq); db.session.flush(); created.append(rfq)
            successful = False
            for vendor in vendors:
                try:
                    recipient = send_rfq_email(rfq, vendor)
                    db.session.add(RfqDelivery(rfq_id=rfq.id, economic_subject_id=vendor.id, recipient_email=recipient, status='inviata', sent_by_id=current_user.id))
                    sent += 1; successful = True
                except RfqDeliveryError as exc:
                    db.session.add(RfqDelivery(rfq_id=rfq.id, economic_subject_id=vendor.id, recipient_email=(vendor.email or vendor.pec or ''), status='errore', error_message=str(exc)[:500], sent_by_id=current_user.id))
                    failed.append(f'{rfq.rfq_number}/{vendor.name}')
            rfq.status = 'inviata' if successful else 'da_inviare'
        db.session.commit()
    except (InvalidOperation, ValueError) as exc:
        db.session.rollback(); flash(f'RFQ non create: {exc}', 'danger'); return redirect(url_for('mm.rfqs'))
    if created: flash(f'Create {len(created)} RFQ dal fabbisogno WMS; inoltri riusciti: {sent}.', 'success')
    if skipped: flash('Articoli WMS che mancano in anagrafica: ' + ', '.join(skipped), 'warning')
    if failed: flash('Inoltro da riesaminare: ' + ', '.join(failed), 'warning')
    return redirect(url_for('mm.rfqs'))

@mm_bp.route('/rfq/<int:rfq_id>/offerta', methods=['POST'])
@login_required
def rfq_offer(rfq_id):
    r = db.first_or_404(db.select(RequestForQuotation).filter_by(id=rfq_id))
    try:
        vendor = db.session.get(EconomicSubject, request.form.get('vendor_id',type=int) or 0); price=Decimal(str(request.form.get('unit_price','0')).replace(',','.'))
        if not vendor or price < 0: raise ValueError('Fornitore e prezzo non negativo sono obbligatori.')
        valid=request.form.get('valid_until')
        db.session.add(SupplierQuotation(rfq_id=r.id,economic_subject_id=vendor.id,offer_ref=request.form.get('offer_ref','').strip(),unit_price=price,
            lead_days=request.form.get('lead_days',type=int),valid_until=datetime.strptime(valid,'%Y-%m-%d').date() if valid else None))
        db.session.commit(); flash('Offerta fornitore registrata.', 'success')
    except (ValueError,InvalidOperation) as e: db.session.rollback(); flash(str(e),'danger')
    return redirect(url_for('mm.rfqs'))

@mm_bp.route('/rfq/offerta/<int:offer_id>/seleziona', methods=['POST'])
@login_required
def rfq_select(offer_id):
    offer=db.first_or_404(db.select(SupplierQuotation).filter_by(id=offer_id)); r=offer.rfq
    if r.status == 'ordinata': flash('RFQ già convertita in ordine: non è più modificabile.','warning'); return redirect(url_for('mm.rfqs'))
    for other in r.offers: other.selected=False
    offer.selected=True; r.status='aggiudicata'; db.session.commit(); flash(f'Offerta {offer.supplier.name} selezionata: pronta per l’ordine.', 'success')
    return redirect(url_for('mm.rfqs'))

@mm_bp.route('/rfq/offerta/<int:offer_id>/ordine', methods=['POST'])
@login_required
def rfq_to_po(offer_id):
    offer=db.first_or_404(db.select(SupplierQuotation).filter_by(id=offer_id)); r=offer.rfq
    if not offer.selected: flash('Prima seleziona l’offerta con il flag di aggiudicazione.','danger'); return redirect(url_for('mm.rfqs'))
    if offer.purchase_order_id: flash('Questa offerta è già stata convertita in ordine.','warning'); return redirect(url_for('mm.rfqs'))
    po=PurchaseOrder(doc_number=DocumentSequence.next_number('OA','33',company_id=r.company_id),company_id=r.company_id,economic_subject_id=offer.economic_subject_id,
      note=f'Da RFQ {r.rfq_number}; offerta {offer.offer_ref or "s.n."}',created_by_id=current_user.id)
    db.session.add(po); db.session.flush(); db.session.add(PurchaseOrderLine(po_id=po.id,material_id=r.material_id,qty=r.qty,price=offer.unit_price))
    offer.purchase_order_id=po.id; r.status='ordinata'; db.session.commit(); flash(f'Ordine {po.doc_number} creato dall’offerta selezionata. ','success')
    return redirect(url_for('mm.purchase_orders'))
