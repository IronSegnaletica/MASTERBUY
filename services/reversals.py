"""
services/reversals.py — storni completi di documenti MM/SD.

MasterLedgerLight non ha magazzino interno (la giacenza vive su
MasterLogistic-WMS e su IronProduction): ogni storno qui sotto tocca solo
la scrittura contabile e il ripristino di qty_received/qty_delivered sul
documento — stessa transazione, nessun contro-movimento di magazzino da
generare qui.
"""
from datetime import datetime

from extensions import db
from models import GoodsReceipt, PurchaseOrder, PurchaseOrderLine
from services.posting import _reverse_gl_only, PeriodClosedError
from services.mm_invoice_quantities import (
    reconcile_invoiced_qty, has_untracked_active_invoice, lock_po_lines,
)


class ReversalError(ValueError):
    """Violazione di un vincolo di storno: dipendenza a valle non stornata,
    documento già stornato, o quantità coinvolta incoerente."""


def reverse_goods_receipt(receipt_id, reason, created_by_id=None):
    """Storna un'Entrata Merci: contro-movimento GL (chiude Magazzino,
    riapre EM/RF) + ripristino di qty_received sulle righe ordine — stessa
    transazione, o tutto o niente.

    Bloccato se una qualsiasi riga ricevuta è già stata (anche solo in
    parte) verificata in fattura (MIRO): va prima stornata la Verifica
    Fattura corrispondente, nell'ordine inverso a come sono stati creati.
    """
    if not reason or not reason.strip():
        raise ReversalError("Il motivo dello storno è obbligatorio.")

    receipt = GoodsReceipt.query.get(receipt_id)
    if receipt is None:
        raise ReversalError("Entrata Merci non trovata.")
    if receipt.is_reversed:
        raise ReversalError("Questa Entrata Merci è già stata stornata.")
    if receipt.journal_entry_id is None:
        raise ReversalError("Entrata Merci senza scrittura contabile collegata — dato incoerente.")

    # Un'Entrata Merci può coprire righe di PIÙ Ordini d'Acquisto diversi
    # (stesso fornitore, DDT unico che copre più OA aperti): si blocca/lock
    # per ogni ordine coinvolto, non solo uno — stesso pattern già usato in
    # blueprints/mm/routes.py per l'eliminazione di una Verifica Fattura.
    po_ids_coinvolti = sorted({gr_line.po_line.po_id for gr_line in receipt.lines})
    locked_by_id = {}
    for po_id in po_ids_coinvolti:
        for line in lock_po_lines(po_id):
            locked_by_id[line.id] = line

    # Un KR MM legacy senza dettaglio per riga è reale, ma la quantità non è
    # ricostruibile con certezza: in questo caso il blocco resta conservativo.
    for po_id in po_ids_coinvolti:
        po = PurchaseOrder.query.get(po_id)
        if has_untracked_active_invoice(po):
            raise ReversalError(
                f"L'ordine {po.doc_number} ha una Verifica Fattura MM attiva non tracciata per riga: "
                "riconcilia prima il documento."
            )

    # Blocco a catena: nessuna riga di questa GR può risultare già fatturata
    # oltre la quantità che RESTEREBBE ricevuta dopo lo storno. qty_invoiced
    # è una cache e viene quindi riconciliata prima del confronto.
    blocked = []
    for gr_line in receipt.lines:
        po_line = locked_by_id[gr_line.po_line_id]
        actual_invoiced = reconcile_invoiced_qty(po_line)
        residual_after = po_line.qty_received - gr_line.qty
        if actual_invoiced > residual_after:
            blocked.append(
                f"{po_line.material.code}: già fatturati {float(actual_invoiced):.0f}, "
                f"ma dopo lo storno resterebbero ricevuti solo {float(residual_after):.0f} — "
                f"storna prima la Verifica Fattura collegata."
            )
    if blocked:
        raise ReversalError("Impossibile stornare — " + "; ".join(blocked))

    try:
        new_entry = _reverse_gl_only(receipt.journal_entry, created_by_id=created_by_id)
        for gr_line in receipt.lines:
            locked_by_id[gr_line.po_line_id].qty_received -= gr_line.qty
        receipt.is_reversed = True
        receipt.reversal_reason = reason.strip()
        receipt.reversed_at = datetime.utcnow()
        receipt.reversed_by_id = created_by_id
        db.session.commit()
        return new_entry
    except Exception:
        db.session.rollback()
        raise


