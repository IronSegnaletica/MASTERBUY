from flask import Blueprint, render_template, redirect, url_for, request, flash, session
from flask_login import login_user, logout_user, login_required, current_user
from urllib.parse import urlsplit

from extensions import db
from models import User
from services.azienda_corrente import SESSION_KEY
from services.accessi import LUNGHEZZA_MINIMA, accesso_riuscito, bloccato, controlla_nuova, tentativo_fallito

auth_bp = Blueprint("auth", __name__, template_folder="../../templates/auth")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.home"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter(db.func.lower(User.username) == username.lower()).first()

        if user is not None and bloccato(user):
            flash("Troppi tentativi sbagliati: riprova tra 5 minuti.", "danger")
            return render_template("auth/login.html")
        if user is None or not user.check_password(password):
            if user is not None:
                tentativo_fallito(user)
                db.session.commit()
            flash("Utente o password non corretti.", "danger")
            return render_template("auth/login.html")

        if not user.is_active_flag:
            flash("Utenza disattivata. Contatta l'amministratore.", "danger")
            return render_template("auth/login.html")

        accesso_riuscito(user)
        db.session.commit()
        session.pop(SESSION_KEY, None)  # a ogni ingresso si sceglie l'azienda
        login_user(user, remember=True)
        flash(f"Benvenuto/a, {user.full_name}.", "success")
        next_page = request.args.get("next")
        # Accetta solo destinazioni relative locali: evita open redirect dopo il login.
        if next_page and (urlsplit(next_page).netloc or not next_page.startswith("/")):
            next_page = None
        return redirect(next_page or url_for("dashboard.home"))

    return render_template("auth/login.html")


@auth_bp.route("/password", methods=["GET", "POST"])
@login_required
def cambia_password():
    if request.method == "POST":
        nuova = request.form.get("nuova", "")
        errore = ("La password attuale non è corretta."
                  if not current_user.check_password(request.form.get("attuale", ""))
                  else controlla_nuova(current_user, nuova, request.form.get("ripeti", "")))
        if errore is None:
            user = current_user._get_current_object()
            user.set_password(nuova)
            db.session.commit()
            login_user(user, remember=True)  # questa sessione resta, le altre cadono
            flash("Password cambiata.", "success")
            return redirect(url_for("dashboard.home"))
        flash(errore, "danger")
    return render_template("auth/password.html", minimo=LUNGHEZZA_MINIMA)


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    session.pop(SESSION_KEY, None)
    flash("Sessione terminata.", "info")
    return redirect(url_for("auth.login"))
