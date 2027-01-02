"""models.py — i dati degli acquisti: fornitori, articoli, richieste di
offerta, ordini, entrate merci e fatture in arrivo.

La contabilità non sta qui: una fattura approvata passa a MasterLedger, che la
registra. Ogni documento appartiene a un'azienda (vedi services/azienda_corrente.py).
"""
import hashlib
from datetime import date, datetime

from flask_login import UserMixin
from sqlalchemy import func, select
from sqlalchemy.orm import column_property
from werkzeug.security import generate_password_hash, check_password_hash

from extensions import db


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)

    # operatore = Acquisti: ordini, entrate merci, fatture che tornano con l'ordine
    # direzione = in più approva le fatture che NON tornano, scrivendo il motivo, e gestisce
    #             gli utenti (mai gli amministratori)
    # commercialista = amministratore: in più le aziende e gli altri amministratori
    role = db.Column(db.String(20), nullable=False, default="operatore")
    is_active_flag = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    # Password provvisoria: al primo accesso l'utente deve sceglierne una sua.
    must_change_password = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    failed_logins = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    locked_until = db.Column(db.DateTime)
    last_login_at = db.Column(db.DateTime)

    # Nessuna password valida: si entra solo dopo che un amministratore ne assegna una.
    PASSWORD_ASSENTE = "!"

    def set_password(self, raw_password, provvisoria=False):
        self.password_hash = generate_password_hash(raw_password)
        self.must_change_password = provvisoria
        self.failed_logins, self.locked_until = 0, None

    @property
    def ha_password(self):
        return self.password_hash != self.PASSWORD_ASSENTE

    def get_id(self):
        """Id di sessione legato alla password: cambiandola, le sessioni
        aperte altrove smettono subito di valere."""
        return f"{self.id}:{hashlib.sha256(self.password_hash.encode()).hexdigest()[:20]}"

    def check_password(self, raw_password):
        return check_password_hash(self.password_hash, raw_password)

    @property
    def is_commercialista(self):
        return self.role == "commercialista"

    @property
    def puo_forzare(self):
        return self.role in ("direzione", "commercialista")

    @property
    def gestisce_utenti(self):
        return self.role in ("direzione", "commercialista")

    def puo_gestire(self, altro):
        """La direzione gestisce tutti tranne gli amministratori."""
        return self.is_commercialista or (self.gestisce_utenti and not altro.is_commercialista)

    def __repr__(self):
        return f"<User {self.username} ({self.role})>"


class Company(db.Model):
    """Azienda — una riga per ogni P.IVA gestita in questo front-end
    (es. Iron Segnaletica, Iron Wood). code è lo slug interno breve usato
    nei riferimenti tecnici (numerazione documenti ecc.), non compare
    all'utente."""
    __tablename__ = "companies"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(10), unique=True, nullable=False)  # es. "IRSE", "IRWD"
    name = db.Column(db.String(120), nullable=False)
    piva = db.Column(db.String(20))
    codice_fiscale = db.Column(db.String(20))
    regime_fiscale = db.Column(db.String(10))  # es. RF01 — per XML FatturaPA (Fase 3)
    indirizzo = db.Column(db.String(200))
    cap = db.Column(db.String(10))
    comune = db.Column(db.String(100))
    provincia = db.Column(db.String(5))
    nazione = db.Column(db.String(5), default="IT")
    codice_destinatario = db.Column(db.String(10))
    pec_destinatario = db.Column(db.String(120))
    # Dati per il flusso Ri.Ba. CBI (services/riba_cbi.py) — banca presso cui
    # l'azienda presenta le distinte e codice SIA assegnato da quella banca
    # per l'invio del flusso (te lo comunica la banca quando attivi il
    # servizio Ri.Ba. CBI, insieme al manuale col tracciato tecnico).
    iban = db.Column(db.String(34))
    codice_sia_cbi = db.Column(db.String(10))
    active = db.Column(db.Boolean, default=True)

    def __repr__(self):
        return f"<Company {self.code} {self.name}>"


class DocumentSequence(db.Model):
    """
    Un contatore per ogni tipo di documento (SA=Prima Nota, KR=Fattura
    Fornitore, DR=Fattura Cliente, KZ=Pagamento, DZ=Incasso, Cespiti=Cespite).

    NOTA IMPORTANTE PER CHI ESTENDE QUESTO CODICE: l'incremento qui sotto
    (vedi next_number()) usa un semplice UPDATE all'interno della stessa
    transazione DB — sufficiente per un carico moderato, ma non è ancora
    "a prova di alta concorrenza". Prima di un vero go-live con più utenti
    contemporanei, sostituire con una SEQUENCE nativa Postgres o un
    SELECT ... FOR UPDATE esplicito, per eliminare ogni rischio di
    doppia assegnazione dello stesso numero.
    """
    __tablename__ = "document_sequences"

    id = db.Column(db.Integer, primary_key=True)
    doc_type = db.Column(db.String(10), nullable=False)
    # Fase 1 multi-azienda: nullable perché ogni sequenza esistente oggi
    # (una sola azienda) resta company_id=NULL — comportamento IDENTICO a
    # prima, zero rotture. Solo il codice nuovo, quando sceglie
    # esplicitamente un'azienda, passerà un company_id reale qui.
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id"), nullable=True)
    prefix = db.Column(db.String(10), nullable=False)
    current_number = db.Column(db.Integer, nullable=False, default=0)

    __table_args__ = (
        db.UniqueConstraint("doc_type", "company_id", name="uq_document_sequences_type_company"),
    )

    @classmethod
    def next_number(cls, doc_type, prefix, company_id=None):
        seq = cls.query.filter_by(doc_type=doc_type, company_id=company_id).with_for_update().first()
        if seq is None:
            seq = cls(doc_type=doc_type, prefix=prefix, current_number=0, company_id=company_id)
            db.session.add(seq)
        seq.current_number += 1
        db.session.flush()  # garantisce che current_number sia scritto prima del commit finale
        return f"{seq.prefix}{seq.current_number:08d}"

    @classmethod
    def non_prima_di(cls, doc_type, prefix, company_id, numeri):
        """I prossimi numeri vengono dopo questi: evita di ridare un numero già usato."""
        usati = [int(n[len(prefix):]) for n in numeri if n.startswith(prefix) and n[len(prefix):].isdigit()]
        seq = cls.query.filter_by(doc_type=doc_type, company_id=company_id).with_for_update().first()
        if seq is None:
            seq = cls(doc_type=doc_type, prefix=prefix, current_number=0, company_id=company_id)
            db.session.add(seq)
        seq.current_number = max([seq.current_number, *usati])


class PaymentTerm(db.Model):
    """
    Termine di pagamento strutturato (es. 'Ri.Ba. 60/90 gg df fm') — a
    differenza di EconomicSubject.payment_terms (testo libero, mai usato
    per calcolare davvero le scadenze), questo guida il calcolo REALE
    delle rate quando si registra una fattura: services/payments.py
    legge payment_term_id del cliente/fornitore e costruisce lo schedule
    da qui invece del fisso 'una rata a 30 giorni' di sempre.
    """
    __tablename__ = "payment_terms_master"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), unique=True, nullable=False)
    description = db.Column(db.String(80), nullable=False)
    payment_type = db.Column(db.String(30))  # libero: RIBA, BONIFICO, RID, CONTANTI... solo informativo
    active = db.Column(db.Boolean, default=True)

    installments = db.relationship("PaymentTermInstallment", backref="term",
                                   cascade="all, delete-orphan",
                                   order_by="PaymentTermInstallment.numero_rata")

    def __repr__(self):
        return f"<PaymentTerm {self.code} {self.description}>"


class PaymentTermInstallment(db.Model):
    """Una rata di un PaymentTerm — es. 'Ri.Ba. 60/90 gg df fm' ha 2 righe
    (50% a 60gg, 50% a 90gg, entrambe arrotondate a fine mese)."""
    __tablename__ = "payment_term_installments"
    id = db.Column(db.Integer, primary_key=True)
    payment_term_id = db.Column(db.Integer, db.ForeignKey("payment_terms_master.id"), nullable=False)
    numero_rata = db.Column(db.Integer, nullable=False)
    percentuale = db.Column(db.Numeric(5, 2), nullable=False)  # deve sommare a 100 su tutte le rate del termine
    giorni = db.Column(db.Integer, nullable=False, default=0)  # giorni dalla data fattura
    fine_mese = db.Column(db.Boolean, default=False)  # dopo aver aggiunto i giorni, arrotonda a fine mese


class EconomicSubject(db.Model):
    """Anagrafica unica: può operare contemporaneamente come cliente e fornitore."""
    __tablename__ = "economic_subjects"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)  # denominazione o nome completo
    subject_type = db.Column(db.String(12), nullable=False, default="azienda")  # azienda | persona
    is_customer = db.Column(db.Boolean, nullable=False, default=False)
    is_supplier = db.Column(db.Boolean, nullable=False, default=False)
    piva = db.Column(db.String(20), index=True)
    codice_fiscale = db.Column(db.String(16))
    indirizzo = db.Column(db.String(120))
    cap = db.Column(db.String(10))
    comune = db.Column(db.String(80))
    provincia = db.Column(db.String(2))
    nazione = db.Column(db.String(2), default="IT")
    email = db.Column(db.String(120))
    pec = db.Column(db.String(120))
    telefono = db.Column(db.String(40))
    codice_destinatario = db.Column(db.String(7), default="0000000")
    payment_terms = db.Column(db.String(40), default="Netto 30gg")
    # Termine di pagamento strutturato (opzionale): quando valorizzato,
    # guida DAVVERO il calcolo delle rate alla registrazione di una
    # fattura — payment_terms (sopra) resta solo per compatibilità/
    # visualizzazione, non calcola più nulla da solo. NULL = comportamento
    # di sempre (una rata unica a 30 giorni), nessuna rottura.
    payment_term_id = db.Column(db.Integer, db.ForeignKey("payment_terms_master.id"), nullable=True)
    payment_term = db.relationship("PaymentTerm", foreign_keys=[payment_term_id])
    iban = db.Column(db.String(34))
    active = db.Column(db.Boolean, default=True)
    # Castelletto (limite di esposizione) — dato dal fornitore/cliente stesso
    # o stimato internamente. Confrontato con l'esposizione TOTALE (fatture
    # non pagate/incassate + ordini aperti non ancora fatturati) alla
    # creazione di un nuovo Ordine Fornitore/Cliente: se lo supera, l'ordine
    # si blocca finché non si conferma esplicitamente di voler procedere
    # comunque (vedi services/castelletto.py). NULL = nessun limite impostato,
    # nessun controllo.
    credit_limit = db.Column(db.Numeric(14, 2), nullable=True)
    # Split Payment (scissione dei pagamenti, D.L. 50/2017) — obbligatorio
    # per le fatture verso Pubblica Amministrazione (Comuni, enti pubblici):
    # il cliente paga solo il netto, versa lui stesso l'IVA all'Erario.
    # Determina il codice EsigibilitaIVA nell'XML FatturaPA (vedi
    # services/fatturapa.py). Rilevante solo per i clienti (is_customer),
    # ma il campo resta generico come credit_limit qui sopra.
    split_payment = db.Column(db.Boolean, nullable=False, default=False, server_default="0")

    @property
    def role_label(self):
        if self.is_customer and self.is_supplier:
            return "Cliente e fornitore"
        if self.is_customer:
            return "Cliente"
        if self.is_supplier:
            return "Fornitore"
        return "Da qualificare"

    @property
    def pec_destinatario(self):
        return self.pec

    @pec_destinatario.setter
    def pec_destinatario(self, value):
        self.pec = value


class Material(db.Model):
    """Articolo che si compra. La giacenza non sta qui: la tengono
    MasterLogistic-WMS e IronProduction."""
    __tablename__ = "materials"

    TYPE_LABELS = {"ROH": "Materia Prima", "HALB": "Semilavorato", "FERT": "Prodotto Finito"}

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(30), unique=True, nullable=False)
    description = db.Column(db.String(200), nullable=False)
    material_type = db.Column(db.String(5), nullable=False, default="FERT")  # ROH|HALB|FERT
    uom = db.Column(db.String(10), default="PZ")
    standard_cost = db.Column(db.Numeric(14, 4), nullable=False, default=0)   # costo del venduto
    vat_rate = db.Column(db.Numeric(5, 2), nullable=False, default=22)
    # Scorta minima (reorder point) — soglia sotto la quale il cruscotto
    # Magazzino/Fabbisogno (stile MasterLogistic-WMS) segnala fabbisogno.
    # La giacenza vera (stock) non vive qui: MasterLedgerLight non ha
    # magazzino interno, la legge in tempo reale da MasterLogistic-WMS
    # (services/logistic_client.py) e da IronProduction.
    reorder_point = db.Column(db.Numeric(14, 3), nullable=False, default=0)
    active = db.Column(db.Boolean, default=True)
    # Dove finisce la merce quando arriva: in MasterLogistic-WMS (rivendita),
    # nell'officina interna (IronProduction) o da nessuna parte (servizi,
    # consumabili). Vuoto = da classificare: l'entrata merci si ferma e lo chiede.
    PURCHASE_DESTINATIONS = ("wms", "iron_production", "nessuno")
    purchase_destination = db.Column(db.String(20), nullable=True)
    @property
    def type_label(self):
        return self.TYPE_LABELS.get(self.material_type, self.material_type)


class PurchaseOrder(db.Model):
    """Ordine d'acquisto (ME21N)."""
    __tablename__ = "purchase_orders"
    __table_args__ = (db.UniqueConstraint("doc_number", "company_id", name="uq_purchase_orders_docnum_company"),)
    id = db.Column(db.Integer, primary_key=True)
    doc_number = db.Column(db.String(20), nullable=False)
    doc_date = db.Column(db.Date, nullable=False, default=date.today)
    economic_subject_id = db.Column(db.Integer, db.ForeignKey("economic_subjects.id"), nullable=True)  # FIX: allineato alla migrazione reale (nullable=True), che non ha imposto NOT NULL sulle righe storiche
    # Multi-azienda (Fase 2) — vedi Quotation.company_id
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id"), nullable=True)
    note = db.Column(db.String(255))
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    # Cruscotto Ordini Fornitore stile MasterLogistic (logistics_bp):
    delivery_due_date = db.Column(db.Date, nullable=True)   # data consegna/ritiro concordata col fornitore
    confirmed = db.Column(db.Boolean, nullable=False, default=False)  # confermato dal fornitore
    # La data promessa quando ha confermato: resta ferma anche se poi la consegna
    # si sposta, altrimenti ogni fornitore risulterebbe puntuale.
    promised_date = db.Column(db.Date, nullable=True)
    pickup_mode = db.Column(db.String(20), nullable=False, default="consegnano_loro")  # consegnano_loro | ritiriamo_noi
    priority = db.Column(db.Integer, nullable=False, default=0)  # ordine manuale (drag&drop) nel cruscotto

    party = db.relationship("EconomicSubject")
    company = db.relationship("Company")
    lines = db.relationship("PurchaseOrderLine", backref="po", cascade="all, delete-orphan")

    def segna_consegna(self, giorno):
        self.delivery_due_date = giorno
        if self.confirmed and self.promised_date is None:
            self.promised_date = giorno

    def segna_conferma(self, si):
        self.confirmed = si
        self.promised_date = self.delivery_due_date if si else None

    @property
    def total_net(self):
        return sum(float(l.qty) * float(l.price) for l in self.lines)

    @property
    def status(self):
        recv = sum(float(l.qty_received or 0) for l in self.lines)
        inv = sum(float(l.qty_invoiced or 0) for l in self.lines)
        tot = sum(float(l.qty) for l in self.lines)
        if inv >= tot and tot > 0:
            return "fatturato"
        if recv >= tot and tot > 0:
            return "ricevuto"
        if recv > 0:
            return "parz. ricevuto"
        return "aperto"


class PurchaseOrderLine(db.Model):
    __tablename__ = "purchase_order_lines"
    id = db.Column(db.Integer, primary_key=True)
    po_id = db.Column(db.Integer, db.ForeignKey("purchase_orders.id"), nullable=False)
    material_id = db.Column(db.Integer, db.ForeignKey("materials.id"), nullable=False)
    qty = db.Column(db.Numeric(14, 3), nullable=False)
    price = db.Column(db.Numeric(14, 4), nullable=False)          # prezzo ordine (base del match)
    qty_received = db.Column(db.Numeric(14, 3), nullable=False, default=0)
    # Già fatturato quando l'ordine è arrivato da MasterLedger: quelle fatture sono là.
    qty_invoiced_prior = db.Column(db.Numeric(14, 3), nullable=False, default=0, server_default="0")
    material = db.relationship("Material")


class GoodsReceipt(db.Model):
    """Entrata merci: quello che è arrivato con un DDT del fornitore. Qui
    contano solo le quantità; la contabilità si fa in MasterLedger."""
    __tablename__ = "goods_receipts"
    __table_args__ = (db.UniqueConstraint("doc_number", "company_id", name="uq_goods_receipts_docnum_company"),)
    id = db.Column(db.Integer, primary_key=True)
    doc_number = db.Column(db.String(20), nullable=False)
    doc_date = db.Column(db.Date, nullable=False, default=date.today)
    # Nullable: un'Entrata Merci può coprire righe di PIÙ Ordini d'Acquisto
    # diversi (stesso fornitore, un solo DDT ricevuto che evade 2+ OA
    # aperti). po_id resta valorizzato con il PRIMO ordine scelto per i
    # riferimenti legacy, ma la fonte di verità è sempre la property `pos`
    # qui sotto, ricavata dalle righe (GoodsReceiptLine.po_line).
    po_id = db.Column(db.Integer, db.ForeignKey("purchase_orders.id"), nullable=True)
    # Multi-azienda — vedi Quotation.company_id
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id"), nullable=True)
    ddt_vendor_ref = db.Column(db.String(60))  # n. DDT del fornitore
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    # Fase 4 (progettazione parti mancanti, punto 4) — storno di dominio
    is_reversed = db.Column(db.Boolean, default=False)
    reversal_reason = db.Column(db.String(255))
    reversed_at = db.Column(db.DateTime)
    reversed_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))

    po = db.relationship("PurchaseOrder", backref="receipts")
    company = db.relationship("Company")
    lines = db.relationship("GoodsReceiptLine", backref="receipt", cascade="all, delete-orphan")

    @property
    def pos(self):
        """Insieme (senza duplicati) degli Ordini d'Acquisto REALMENTE
        coperti da questa Entrata Merci, ricavati dalle righe."""
        seen, result = set(), []
        for l in self.lines:
            po = l.po_line.po if l.po_line else (self.po if self.po_id else None)
            if po and po.id not in seen:
                seen.add(po.id)
                result.append(po)
        return result

    @property
    def is_multi_order(self):
        return len(self.pos) > 1


class GoodsReceiptLine(db.Model):
    __tablename__ = "goods_receipt_lines"
    id = db.Column(db.Integer, primary_key=True)
    receipt_id = db.Column(db.Integer, db.ForeignKey("goods_receipts.id"), nullable=False)
    po_line_id = db.Column(db.Integer, db.ForeignKey("purchase_order_lines.id"), nullable=False)
    qty = db.Column(db.Numeric(14, 3), nullable=False)
    po_line = db.relationship("PurchaseOrderLine")


class RequestForQuotation(db.Model):
    __tablename__ = "requests_for_quotation"
    __table_args__ = (db.UniqueConstraint("rfq_number", "company_id", name="uq_rfq_docnum_company"),)
    id = db.Column(db.Integer, primary_key=True)
    rfq_number = db.Column(db.String(30), nullable=False)
    request_date = db.Column(db.Date, nullable=False, default=date.today)
    material_id = db.Column(db.Integer, db.ForeignKey("materials.id"), nullable=False)
    # Multi-azienda (Fase 2) — vedi Quotation.company_id
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id"), nullable=True)
    qty = db.Column(db.Numeric(14, 3), nullable=False)
    required_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="aperta")  # aperta|aggiudicata|ordinata
    notes = db.Column(db.String(300))
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    material = db.relationship("Material")
    company = db.relationship("Company")
    offers = db.relationship("SupplierQuotation", backref="rfq", cascade="all, delete-orphan")


class RfqDelivery(db.Model):
    """Traccia ogni inoltro di una RFQ a un fornitore selezionato."""
    __tablename__ = "rfq_deliveries"
    id = db.Column(db.Integer, primary_key=True)
    rfq_id = db.Column(db.Integer, db.ForeignKey("requests_for_quotation.id"), nullable=False, index=True)
    economic_subject_id = db.Column(db.Integer, db.ForeignKey("economic_subjects.id"), nullable=False)
    recipient_email = db.Column(db.String(120), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="inviata")  # inviata|errore
    error_message = db.Column(db.String(500))
    sent_at = db.Column(db.DateTime, default=datetime.utcnow)
    sent_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    rfq = db.relationship("RequestForQuotation", backref=db.backref("deliveries", cascade="all, delete-orphan"))
    supplier = db.relationship("EconomicSubject")
    sent_by = db.relationship("User")


class SupplierQuotation(db.Model):
    __tablename__ = "supplier_quotations"
    id = db.Column(db.Integer, primary_key=True)
    rfq_id = db.Column(db.Integer, db.ForeignKey("requests_for_quotation.id"), nullable=False)
    economic_subject_id = db.Column(db.Integer, db.ForeignKey("economic_subjects.id"), nullable=False)
    offer_ref = db.Column(db.String(60))
    unit_price = db.Column(db.Numeric(14, 4), nullable=False)
    lead_days = db.Column(db.Integer, nullable=True)
    valid_until = db.Column(db.Date, nullable=True)
    selected = db.Column(db.Boolean, nullable=False, default=False)
    purchase_order_id = db.Column(db.Integer, db.ForeignKey("purchase_orders.id"), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    supplier = db.relationship("EconomicSubject")
    purchase_order = db.relationship("PurchaseOrder")


class SupplierInvoice(db.Model):
    """Fattura in arrivo da un fornitore, letta dal suo XML.

    Qui si confronta con ordine e merce ricevuta e si approva; da lì passa a
    MasterLedger. I dati fiscali restano quelli dell'XML: non si modificano."""
    __tablename__ = "supplier_invoices"
    __table_args__ = (db.UniqueConstraint("emittente_id", "anno", "numero", "tipo_documento",
                                          name="uq_supplier_invoices_documento"),)

    STATI = {"da_verificare": "Da verificare", "approvata": "Approvate", "respinta": "Respinte"}

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id"), nullable=False, index=True)
    economic_subject_id = db.Column(db.Integer, db.ForeignKey("economic_subjects.id"), nullable=False)
    emittente_id = db.Column(db.String(30), nullable=False)
    tipo_documento = db.Column(db.String(4), nullable=False)
    numero = db.Column(db.String(30), nullable=False)
    data = db.Column(db.Date, nullable=False)
    anno = db.Column(db.Integer, nullable=False)
    imponibile = db.Column(db.Numeric(14, 2), nullable=False)
    imposta = db.Column(db.Numeric(14, 2), nullable=False)
    file_name = db.Column(db.String(120), nullable=False)
    xml = db.Column(db.LargeBinary, nullable=False)
    caricata_il = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    stato = db.Column(db.String(15), nullable=False, default="da_verificare", index=True)
    motivo = db.Column(db.String(500))            # perché approvata con differenze, o perché respinta
    differenze = db.Column(db.Text)               # le differenze viste da chi ha approvato
    decisa_da_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    decisa_il = db.Column(db.DateTime)

    # Passaggio in ragioneria: '' = non ancora inviata, poi lo stato che ha là.
    ledger_stato = db.Column(db.String(15), nullable=False, default="")
    ledger_id = db.Column(db.Integer)
    ledger_documento = db.Column(db.String(30))
    ledger_errore = db.Column(db.String(500))

    company = db.relationship("Company")
    party = db.relationship("EconomicSubject")
    decisa_da = db.relationship("User")
    lines = db.relationship("SupplierInvoiceLine", backref="invoice", cascade="all, delete-orphan",
                            order_by="SupplierInvoiceLine.numero")

    @property
    def totale(self):
        return self.imponibile + self.imposta

    @property
    def nota_credito(self):
        return self.tipo_documento == "TD04"


class SupplierInvoiceLine(db.Model):
    __tablename__ = "supplier_invoice_lines"
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("supplier_invoices.id"), nullable=False, index=True)
    numero = db.Column(db.Integer, nullable=False)
    codice = db.Column(db.String(60))
    descrizione = db.Column(db.Text, nullable=False)
    qty = db.Column(db.Numeric(18, 6), nullable=False)
    price = db.Column(db.Numeric(18, 6), nullable=False)      # netto sconti
    amount = db.Column(db.Numeric(14, 2), nullable=False)
    po_line_id = db.Column(db.Integer, db.ForeignKey("purchase_order_lines.id"), index=True)
    po_line = db.relationship("PurchaseOrderLine")


# Fatturato di una riga d'ordine: si ricava sempre dalle fatture approvate,
# non è un contatore da tenere allineato.
PurchaseOrderLine.qty_invoiced = column_property(
    PurchaseOrderLine.__table__.c.qty_invoiced_prior + select(func.coalesce(func.sum(SupplierInvoiceLine.__table__.c.qty), 0))
    .select_from(SupplierInvoiceLine.__table__.join(SupplierInvoice.__table__))
    .where(SupplierInvoiceLine.__table__.c.po_line_id == PurchaseOrderLine.id,
           SupplierInvoice.__table__.c.stato == "approvata",
           SupplierInvoice.__table__.c.tipo_documento != "TD04")
    .correlate(PurchaseOrderLine.__table__).scalar_subquery())


class SubjectLink(db.Model):
    """Una scheda dell'archivio unico (SalesFlow) e il soggetto che qui le corrisponde. Vedi services/archivio.py."""
    __tablename__ = "subject_links"
    partner_id = db.Column(db.Integer, primary_key=True, autoincrement=False)      # id della scheda in SalesFlow
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id"), index=True)
    economic_subject_id = db.Column(db.Integer, db.ForeignKey("economic_subjects.id"), index=True)      # vuoto = dubbio da sciogliere
    doubt_id = db.Column(db.Integer, db.ForeignKey("economic_subjects.id"))      # stesso nome, ma senza dati fiscali per esserne certi
    code = db.Column(db.String(60), nullable=False, default="")
    name = db.Column(db.String(300), nullable=False, default="")
    company = db.relationship("Company")
    economic_subject = db.relationship("EconomicSubject", foreign_keys=[economic_subject_id])
    doubt = db.relationship("EconomicSubject", foreign_keys=[doubt_id])


class ArchiveState(db.Model):
    """A che punto è la copia dell'archivio unico: una riga sola."""
    __tablename__ = "archive_state"
    id = db.Column(db.Integer, primary_key=True, autoincrement=False)
    version = db.Column(db.String(40))      # vuota finché SalesFlow non ha risposto la prima volta
    checked_at = db.Column(db.DateTime)
    error = db.Column(db.String(300))
    auto_from = db.Column(db.Integer)      # chi nasce dopo questo id va nell'archivio da solo
