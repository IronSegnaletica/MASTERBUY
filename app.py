"""app.py — Punto di ingresso di MasterBuy (ciclo passivo: dalla richiesta
di offerta fino all'approvazione della fattura fornitore)."""
from flask import Flask, render_template

from config import Config
from extensions import db, migrate, login_manager, csrf


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    # ── Estensioni ──────────────────────────────────────────────
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)

    # ── Modelli (import qui per evitare cicli di import) ───────
    from models import User

    @login_manager.user_loader
    def load_user(user_id):
        return User.query.get(int(user_id))

    # ── Blueprint — un modulo per area funzionale ───────────────
    from blueprints.auth.routes import auth_bp
    from blueprints.dashboard.routes import dashboard_bp
    from blueprints.mm.routes import mm_bp
    from blueprints.materials.routes import materials_bp
    from blueprints.logistics.routes import logistics_bp
    from blueprints.parties.routes import parties_bp

    app.register_blueprint(auth_bp, url_prefix="/auth")
    app.register_blueprint(dashboard_bp, url_prefix="/")
    app.register_blueprint(mm_bp, url_prefix="/mm")
    app.register_blueprint(materials_bp, url_prefix="/materials")
    app.register_blueprint(logistics_bp, url_prefix="/logistics")
    app.register_blueprint(parties_bp, url_prefix="/soggetti-economici")

    # ── Variabili disponibili in ogni template ──────────────────
    @app.context_processor
    def inject_globals():
        return {"company_name": app.config["COMPANY_NAME"]}

    # ── Comando CLI per popolare il database con dati di partenza ──
    @app.cli.command("seed")
    def seed():
        """Popola il database con Piano dei Conti, utenti demo.
        Uso: flask --app app seed
        """
        from seed import run_seed
        run_seed()
        print("Database popolato con dati di partenza.")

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
