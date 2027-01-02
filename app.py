"""app.py — Punto di ingresso di MasterBuy (ciclo passivo: dalla richiesta
di offerta fino all'approvazione della fattura fornitore)."""
from flask import Flask, flash, redirect, render_template, request, url_for
from flask_login import current_user
from werkzeug.middleware.proxy_fix import ProxyFix

from config import Config
from extensions import db, migrate, login_manager, csrf


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)  # dietro Railway

    # ── Estensioni ──────────────────────────────────────────────
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)

    # ── Modelli (import qui per evitare cicli di import) ───────
    from models import Company, User
    from services import archivio
    from services.azienda_corrente import get_azienda_corrente

    @login_manager.user_loader
    def load_user(user_id):
        numero = str(user_id).split(":")[0]
        user = db.session.get(User, int(numero)) if numero.isdigit() else None
        # Utente disattivato o password cambiata: la sessione non vale più.
        return user if user and user.is_active_flag and user.get_id() == user_id else None

    # ── Blueprint — un modulo per area funzionale ───────────────
    from blueprints.auth.routes import auth_bp
    from blueprints.dashboard.routes import dashboard_bp
    from blueprints.mm.routes import mm_bp
    from blueprints.fatture.routes import fatture_bp
    from blueprints.approvvigionamento.routes import api_bp, approvvigionamento_bp
    from blueprints.aziende.routes import aziende_bp
    from blueprints.utenti.routes import utenti_bp
    from blueprints.materials.routes import materials_bp
    from blueprints.logistics.routes import logistics_bp
    from blueprints.parties.routes import parties_bp

    app.register_blueprint(auth_bp, url_prefix="/auth")
    app.register_blueprint(dashboard_bp, url_prefix="/")
    app.register_blueprint(mm_bp, url_prefix="/mm")
    app.register_blueprint(fatture_bp, url_prefix="/fatture")
    app.register_blueprint(approvvigionamento_bp, url_prefix="/acquisti")
    app.register_blueprint(api_bp)
    app.register_blueprint(aziende_bp, url_prefix="/aziende")
    app.register_blueprint(utenti_bp, url_prefix="/utenti")
    app.register_blueprint(materials_bp, url_prefix="/materials")
    app.register_blueprint(logistics_bp, url_prefix="/logistics")
    app.register_blueprint(parties_bp, url_prefix="/soggetti-economici")

    @app.context_processor
    def inject_globals():
        dati = {"app_name": app.config["APP_NAME"], "sigla": "".join(c for c in app.config["APP_NAME"] if c.isupper())[:2]}
        if current_user.is_authenticated:
            dati["azienda_corrente"] = get_azienda_corrente()
            dati["aziende_attive"] = Company.query.filter_by(active=True).order_by(Company.name).all()
        return dati

    @app.template_filter("qta")
    def qta(valore):
        from services.fatture import numero_it
        return numero_it(valore or 0)

    @app.template_filter("euro")
    def euro(valore, decimali=2):
        return f"{valore or 0:,.{decimali}f}".replace(",", " ").replace(".", ",").replace(" ", ".")

    @app.before_request
    def _controlli():
        """Password provvisoria da cambiare, poi azienda da scegliere: sempre, prima di tutto."""
        if not current_user.is_authenticated or request.endpoint in (None, "static", "auth.logout", "auth.cambia_password"):
            return
        if current_user.must_change_password:
            return redirect(url_for("auth.cambia_password"))
        if request.blueprint in ("aziende", "utenti") or get_azienda_corrente() is not None:
            return
        if Company.query.filter_by(active=True).first() is None:
            if current_user.is_commercialista:
                flash("Per cominciare aggiungi la tua azienda.", "info")
                return redirect(url_for("aziende.nuova"))
            return render_template("errors/senza_azienda.html"), 403
        return redirect(url_for("aziende.scegli", next=request.path if request.method == "GET" else None))

    @app.before_request
    def _archivio_unico():
        """Prima delle pagine in cui si sceglie un fornitore: la copia dell'archivio è vecchia al massimo di un minuto."""
        if request.method == "GET" and current_user.is_authenticated and request.blueprint in ("parties", "mm", "approvvigionamento", "fatture") and get_azienda_corrente() is not None:
            archivio.aggiorna()

    @app.cli.command("seed")
    def seed():
        """Dati di partenza. Uso: flask --app app seed"""
        from seed import run_seed
        run_seed()

    @app.errorhandler(413)
    def troppo_grande(e):
        flash("File troppo grandi: al massimo 16 MB per volta.", "danger")
        return redirect(url_for("fatture.lista"))

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("errors/404.html"), 404

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True)
