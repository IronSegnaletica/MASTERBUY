import hashlib
import os
from datetime import timedelta

basedir = os.path.abspath(os.path.dirname(__file__))


class Config:
    """
    Configurazione dell'applicazione.

    In locale, senza nessuna variabile d'ambiente, gira su SQLite (file
    masterbuy.db nella cartella del progetto) — zero setup per provarla subito.

    Su Railway, basta collegare un plugin Postgres: Railway espone
    automaticamente la variabile DATABASE_URL, che questa configurazione
    legge da sola (con la piccola correzione "postgres://" -> "postgresql://"
    richiesta da SQLAlchemy 1.4+).
    """
    # Senza SECRET_KEY la chiave si ricava dall'indirizzo del database, che
    # contiene la sua password: mai una chiave fissa scritta nel codice, con cui
    # chiunque lo legga potrebbe costruirsi una sessione valida.
    SECRET_KEY = os.environ.get("SECRET_KEY") or hashlib.sha256(
        ("masterbuy:" + (os.environ.get("DATABASE_URL") or basedir)).encode()).hexdigest()

    _database_url = os.environ.get("DATABASE_URL", f"sqlite:///{os.path.join(basedir, 'masterbuy.db')}")
    if _database_url.startswith("postgres://"):
        _database_url = _database_url.replace("postgres://", "postgresql://", 1)
    # Driver esplicito: da SQLAlchemy 2.1 "postgresql://" cerca psycopg 3, che
    # qui non c'è (usiamo psycopg2) — senza questa riga l'app non parte.
    if _database_url.startswith("postgresql://"):
        _database_url = _database_url.replace("postgresql://", "postgresql+psycopg2://", 1)
    SQLALCHEMY_DATABASE_URI = _database_url
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Nome del programma: "MasterBuy" per Iron, "MasterProcurement" per la
    # versione a marchio proprio. Il codice è lo stesso.
    APP_NAME = os.environ.get("APP_NAME", "MasterBuy")
    COMPANY_NAME = os.environ.get("COMPANY_NAME", "Ufficio acquisti")  # firma delle e-mail ai fornitori

    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)
    REMEMBER_COOKIE_DURATION = timedelta(hours=8)
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get(
        "SESSION_COOKIE_SECURE", "true" if os.environ.get("RAILWAY_ENVIRONMENT") else "false").lower() in ("1", "true", "yes")
    # Un form di Prima Nota/Preventivo con molte righe può restare aperto a
    # lungo (interruzioni, dati da recuperare altrove) prima dell'invio. Il
    # default di Flask-WTF è 1 ora — troppo poco per un uso reale, causa
    # "CSRF token has expired" su form legittimi. Allineato alla durata
    # della sessione stessa (8 ore): il token resta valido finché resta
    # valida la sessione dell'utente, non prima.
    WTF_CSRF_TIME_LIMIT = 8 * 60 * 60
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024

    # MasterLedger: dove vanno le fatture approvate. LEDGER_API_TOKEN è lo
    # stesso valore di FATTURE_API_TOKEN in MasterLedger. Senza, le fatture
    # approvate restano qui in attesa di invio.
    LEDGER_URL = os.environ.get("LEDGER_URL", "").rstrip("/")
    LEDGER_API_TOKEN = os.environ.get("LEDGER_API_TOKEN", "")

    # SalesFlow: scorte, lotti e tempi degli articoli. SALESFLOW_API_TOKEN è lo
    # stesso valore di ACQUISTI_API_TOKEN in SalesFlow.
    SALESFLOW_URL = os.environ.get("SALESFLOW_URL", "").rstrip("/")
    SALESFLOW_API_TOKEN = os.environ.get("SALESFLOW_API_TOKEN", "").strip()
    # Archivio unico dei fornitori (services/archivio.py): sta in SalesFlow, stessa chiave.
    ARCHIVIO_TOKEN = SALESFLOW_API_TOKEN
    ARCHIVIO_SOLO_FORNITORI = True
    # Chiave con cui MasterLogistic legge gli ordini aperti (là MASTERBUY_API_TOKEN).
    ORDINI_API_TOKEN = os.environ.get("ORDINI_API_TOKEN", "").strip()

    # URL base del servizio MasterLogistic-WMS (fonte di verità per le giacenze).
    # Es. https://masterlogistic-wms-production.up.railway.app — SENZA slash finale.
    # Se assente, tutte le operazioni che leggono/scrivono giacenza restano bloccate
    # con un errore chiaro invece di proseguire silenziosamente con dati sbagliati.
    MASTERLOGISTIC_URL = os.environ.get("MASTERLOGISTIC_URL", "").rstrip("/")
    MASTERLOGISTIC_AZIENDA = os.environ.get("MASTERLOGISTIC_AZIENDA", "IRSE")  # l'azienda di quel magazzino

    # URL base del servizio IronProduction (magazzino officina interna —
    # ferro per lavorazioni, filo di saldatura, DPI, consumabili). Endpoint
    # non ancora costruiti lato IronProduction: finché non esistono, il
    # client (services/ironproduction_client.py) resta inerte e le rotte
    # che lo useranno daranno un errore chiaro invece di bloccarsi in modo
    # silenzioso. IRONPRODUCTION_API_KEY è la chiave condivisa da mettere
    # anche lato IronProduction (header X-API-Key) — a differenza di
    # MasterLogistic-WMS, qui l'autenticazione va prevista fin dall'inizio.
    IRONPRODUCTION_URL = os.environ.get("IRONPRODUCTION_URL", "").rstrip("/")
    IRONPRODUCTION_WOOD_AZIENDA = os.environ.get("IRONPRODUCTION_WOOD_AZIENDA", "IRWD")  # l'azienda del modulo Wood
    IRONPRODUCTION_API_KEY = os.environ.get("IRONPRODUCTION_API_KEY", "")

    # Canale di inoltro RFQ: configura questi valori nell'ambiente di produzione.
    RFQ_SMTP_HOST = os.environ.get("RFQ_SMTP_HOST", "")
    RFQ_SMTP_PORT = int(os.environ.get("RFQ_SMTP_PORT", "587"))
    RFQ_SMTP_USERNAME = os.environ.get("RFQ_SMTP_USERNAME", "")
    RFQ_SMTP_PASSWORD = os.environ.get("RFQ_SMTP_PASSWORD", "")
    RFQ_SMTP_USE_TLS = os.environ.get("RFQ_SMTP_USE_TLS", "true").lower() in ("1", "true", "yes")
    RFQ_FROM_EMAIL = os.environ.get("RFQ_FROM_EMAIL", "")
    RFQ_FROM_NAME = os.environ.get("RFQ_FROM_NAME", COMPANY_NAME)
