import os

import click
from flask import Flask, render_template, request
from markupsafe import Markup, escape
from sqlalchemy import delete, func, select
from werkzeug.exceptions import NotFound
from werkzeug.middleware.proxy_fix import ProxyFix

from .config import Config
from .extensions import csrf, db, limiter, login_manager, migrate
from .login_sessions import validate_login
from .security import admin_area_gate, admin_prefix, admin_session_active, log_event, setup_security_logger
from .storage import LocalStorage


def create_app(config_class=Config):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_class)
    if not app.config["SECRET_KEY"] or not app.config["SQLALCHEMY_DATABASE_URI"]:
        raise RuntimeError("Brak SECRET_KEY lub DATABASE_URL. Skopiuj .env.example do .env i uzupełnij.")

    proxies = app.config["TRUSTED_PROXIES"]
    if proxies:
        # Za load balancerem prawdziwe IP klienta jest w X-Forwarded-For.
        forwarded_for = int(app.config["TRUSTED_FOR_PROXIES"] or proxies)
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=forwarded_for, x_proto=proxies)

    app.config["ADMIN_PREFIX"] = admin_prefix(app)
    app.before_request(validate_login)
    # Bramka panelu musi być przed csrf.init_app, żeby obcy dostawali 404, a nie 400 z CSRF.
    app.before_request(admin_area_gate)

    @app.after_request
    def security_headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'none'; style-src 'self'; img-src 'self'; "
            "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if request.endpoint not in {"static", "movies.poster"} or response.status_code >= 400:
            response.headers["Cache-Control"] = "no-store"
        if app.config["SESSION_COOKIE_SECURE"] and request.is_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)
    limiter.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Zaloguj się, żeby zobaczyć tę stronę."
    # Flask-Login uwzględnia zmianę przeglądarki/IP przy ocenie świeżości logowania.
    login_manager.session_protection = "strong"

    setup_security_logger()
    upload_folder = app.config["UPLOAD_FOLDER"] or os.path.join(app.instance_path, "uploads")
    app.extensions["storage"] = LocalStorage(upload_folder)

    from . import admin, auth, main, models, movies  # noqa: F401

    app.register_blueprint(main.bp)
    app.register_blueprint(auth.bp)
    app.register_blueprint(movies.bp)
    app.register_blueprint(admin.bp, url_prefix=app.config["ADMIN_PREFIX"])

    app.add_template_filter(nl2br)
    app.add_template_filter(format_dt, "dt")
    app.add_template_global(admin_session_active)
    _register_error_handlers(app)
    _register_cli(app)
    return app


def nl2br(text):
    """Zamienia nowe linie na <br>, escapując całą resztę tekstu."""
    if not text:
        return ""
    return Markup("<br>\n").join(escape(line) for line in text.splitlines())


def format_dt(value):
    return value.strftime("%Y-%m-%d %H:%M") if value else ""


ERROR_MESSAGES = {
    400: "Niepoprawne żądanie (np. wygasł formularz, odśwież stronę).",
    403: "Brak uprawnień.",
    404: "Nie znaleziono strony.",
    413: "Plik jest za duży (max 2 MB).",
    429: "Za dużo prób. Odczekaj chwilę i spróbuj ponownie.",
    500: "Błąd serwera.",
}


def _is_admin_path(app, path):
    prefix = app.config["ADMIN_PREFIX"]
    return path == prefix or path.startswith(prefix + "/")


def _register_error_handlers(app):
    def handler(error):
        code = getattr(error, "code", 500) or 500
        if code == 500:
            db.session.rollback()
        elif code == 429:
            log_event("rate_limited")
        return render_template("errors.html", code=code, message=ERROR_MESSAGES.get(code, "Błąd.")), code

    def hidden_admin_area(error):
        # Metoda niedozwolona w panelu też wygląda jak brak strony.
        if _is_admin_path(app, request.path):
            return handler(NotFound())
        return handler(error)

    for code in ERROR_MESSAGES:
        app.register_error_handler(code, handler)
    app.register_error_handler(405, hidden_admin_area)


def _register_cli(app):
    from .models import LoginSession, User

    @app.cli.command("admin-url")
    def admin_url():
        """Wypisuje ukrytą ścieżkę panelu admina."""
        click.echo(app.config["ADMIN_PREFIX"] + "/")

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.argument("email")
    @click.password_option()
    def create_admin(username, email, password):
        """Tworzy konto administratora albo nadaje rolę admina istniejącemu kontu."""
        user = db.session.scalar(select(User).where(func.lower(User.username) == username.lower()))
        if user is None:
            if len(password) < 8:
                raise click.ClickException("Hasło musi mieć co najmniej 8 znaków.")
            user = User(username=username, email=email.strip().lower())
            user.set_password(password)
            db.session.add(user)
        elif not user.is_admin:
            db.session.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
        user.role = "admin"
        db.session.commit()
        click.echo(f"Admin: {user.username}")
