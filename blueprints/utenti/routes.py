"""Utenti e accessi — per la direzione e l'amministratore.

La direzione non vede il profilo Amministratore tra quelli da assegnare e non
può toccare gli amministratori: altrimenti potrebbe diventarlo da sola.
"""
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from blueprints.decorators import gestione_utenti_required
from extensions import db
from models import User
from services.accessi import LUNGHEZZA_MINIMA, controlla_nuova, ritira

utenti_bp = Blueprint("utenti", __name__)

PROFILI = {
    "operatore": "Acquisti",
    "direzione": "Direzione",
    "commercialista": "Amministratore",
}


def _profili():
    return {k: v for k, v in PROFILI.items() if k != "commercialista" or current_user.is_commercialista}


def _utente(user_id):
    user = db.get_or_404(User, user_id)
    if not current_user.puo_gestire(user):
        abort(403)
    return user


def _dati_password(user):
    """Mette la password scritta nel modulo. Ritorna l'errore, o None."""
    password = request.form.get("password", "")
    errore = controlla_nuova(user, password, request.form.get("ripeti", ""))
    if errore is None:
        user.set_password(password, provvisoria=request.form.get("da_cambiare") == "1")
    return errore


@utenti_bp.route("/")
@login_required
@gestione_utenti_required
def lista():
    return render_template("utenti/lista.html", profili=PROFILI, assegnabili=_profili(), minimo=LUNGHEZZA_MINIMA,
                           utenti=User.query.order_by(User.is_active_flag.desc(), User.full_name).all())


@utenti_bp.route("/nuovo", methods=["POST"])
@login_required
@gestione_utenti_required
def nuovo():
    username = request.form.get("username", "").strip()
    nome = request.form.get("full_name", "").strip() or username
    profilo = request.form.get("profilo")
    if not username or " " in username or len(username) > 80 or len(nome) > 120 or profilo not in _profili():
        flash("Scrivi un nome utente senza spazi e scegli il profilo.", "danger")
        return redirect(url_for(".lista"))
    user = User.query.filter(db.func.lower(User.username) == username.lower()).first()
    if user is not None and user.ha_password:
        flash(f"L'utente {username} esiste già: usa Cambia password.", "danger")
        return redirect(url_for(".lista"))
    if user is not None and not current_user.puo_gestire(user):
        abort(403)
    if user is None:  # altrimenti era rimasto senza password: si riparte da lui
        user = User(password_hash=User.PASSWORD_ASSENTE)
    user.username, user.full_name, user.role = username, nome, profilo
    user.is_active_flag = True
    errore = _dati_password(user)
    if errore:
        db.session.rollback()
        flash(errore, "danger")
        return redirect(url_for(".lista"))
    db.session.add(user)
    db.session.commit()
    flash(f"{user.full_name} può entrare con utente {user.username} e la password che hai scritto.", "success")
    return redirect(url_for(".lista"))


@utenti_bp.route("/<int:user_id>/password", methods=["GET", "POST"])
@login_required
@gestione_utenti_required
def password(user_id):
    user = _utente(user_id)
    if user.id == current_user.id:
        return redirect(url_for("auth.cambia_password"))
    if request.method == "POST":
        errore = _dati_password(user)
        if errore is None:
            user.is_active_flag = True
            db.session.commit()
            flash(f"Password di {user.full_name} cambiata. Quella vecchia non vale più.", "success")
            return redirect(url_for(".lista"))
        db.session.rollback()
        flash(errore, "danger")
    return render_template("utenti/password.html", user=user, minimo=LUNGHEZZA_MINIMA)


@utenti_bp.route("/<int:user_id>/elimina", methods=["POST"])
@login_required
@gestione_utenti_required
def elimina(user_id):
    user = _utente(user_id)
    if user.id == current_user.id:
        flash("Non puoi eliminare il tuo stesso accesso.", "danger")
        return redirect(url_for(".lista"))
    nome = user.full_name
    if ritira(user):
        flash(f"{nome} eliminato.", "success")
    else:
        flash(f"{nome} ha firmato delle registrazioni: resta il nome, ma non può più entrare.", "warning")
    db.session.commit()
    return redirect(url_for(".lista"))


@utenti_bp.route("/<int:user_id>/stato", methods=["POST"])
@login_required
@gestione_utenti_required
def cambia_stato(user_id):
    user = _utente(user_id)
    if user.id == current_user.id:
        flash("Non puoi disattivare il tuo stesso accesso.", "danger")
        return redirect(url_for(".lista"))
    user.is_active_flag = not user.is_active_flag
    db.session.commit()
    flash(f"{user.full_name}: accesso {'riattivato' if user.is_active_flag else 'disattivato'}.", "success")
    return redirect(url_for(".lista"))
