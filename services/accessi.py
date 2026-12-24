"""services/accessi.py — regole di accesso: password e blocco tentativi."""
from datetime import datetime, timedelta

from sqlalchemy.exc import IntegrityError

from extensions import db
from models import User

LUNGHEZZA_MINIMA = 10
TENTATIVI = 5
BLOCCO = timedelta(minutes=5)


def controlla_nuova(user, nuova, ripetuta):
    """Ritorna il motivo per cui la password non va bene, o None."""
    if nuova != ripetuta:
        return "Le due password non sono uguali."
    if len(nuova) < LUNGHEZZA_MINIMA:
        return f"La password deve avere almeno {LUNGHEZZA_MINIMA} caratteri."
    if user.username.lower() in nuova.lower():
        return "La password non può contenere il nome utente."
    if len(set(nuova)) < 5:
        return "La password è troppo semplice."
    if user.password_hash and user.check_password(nuova):
        return "Scegli una password diversa da quella attuale."
    return None


def bloccato(user):
    return user.locked_until is not None and user.locked_until > datetime.utcnow()


def tentativo_fallito(user):
    user.failed_logins = (user.failed_logins or 0) + 1
    if user.failed_logins >= TENTATIVI:
        user.locked_until, user.failed_logins = datetime.utcnow() + BLOCCO, 0


def accesso_riuscito(user):
    user.failed_logins, user.locked_until, user.last_login_at = 0, None, datetime.utcnow()


# Variabili di Railway: il nome è l'utente, il valore la password iniziale.
# {variabile: (nome utente, ruolo)}
UTENTI_DA_VARIABILI = {
    "ADMIN": ("admin", "commercialista"),
    "ANGELO": ("Angelo", "direzione"),
}


def prepara_utenti(variabili):
    """Crea gli utenti indicati nelle variabili. Chi ha già una password non
    viene toccato, altrimenti ogni riavvio annullerebbe i cambi fatti qui."""
    valori = {k.strip().upper(): v for k, v in variabili.items()}
    for variabile, (username, ruolo) in UTENTI_DA_VARIABILI.items():
        password = valori.get(variabile, "").strip()
        if not password:
            continue
        user = User.query.filter(db.func.lower(User.username) == username.lower()).first()
        if user is None:
            user = User(username=username, full_name=username.capitalize(), role=ruolo,
                        password_hash=User.PASSWORD_ASSENTE)
            db.session.add(user)
        if not user.ha_password:
            # Debole = si entra lo stesso, ma va cambiata subito.
            user.set_password(password, provvisoria=controlla_nuova(user, password, password) is not None)
            user.is_active_flag = True
    db.session.flush()


def ritira(user):
    """Elimina l'utente. Se ha firmato delle registrazioni resta solo il nome,
    senza accesso: chi ha registrato cosa non si perde."""
    try:
        with db.session.begin_nested():
            db.session.delete(user)
        return True
    except IntegrityError:
        user.password_hash, user.is_active_flag = User.PASSWORD_ASSENTE, False
        return False
