"""AquaGuard Pakistan: AI-assisted water problem reporting, risk screening and NGO action."""
import secrets
from datetime import datetime, timedelta
from pathlib import Path

from flask import Flask, g, render_template, session
from werkzeug.security import generate_password_hash

from . import db as dbm
from . import security
from .i18n import DEFAULT, LANGS, translate

ROOT = Path(__file__).resolve().parent.parent


def create_app(data_dir=None):
    app = Flask(__name__)
    data = Path(data_dir or ROOT / "instance")
    uploads = data / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)

    keyfile = data / "secret.key"
    if not keyfile.exists():
        keyfile.write_text(secrets.token_hex(32))
        try:
            keyfile.chmod(0o600)
        except OSError:
            pass

    app.config.update(
        SECRET_KEY=keyfile.read_text().strip(),
        MAX_CONTENT_LENGTH=8 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=2),
        DATA_DIR=data, UPLOADS=uploads, DB_PATH=data / "aquaguard.db",
        DUMMY_HASH=generate_password_hash(secrets.token_hex(8)),
    )
    dbm.init_db(app.config["DB_PATH"])
    app.extensions["aquaguard_limiter"] = security.Limiter()
    app.teardown_appcontext(dbm.close_db)

    @app.before_request
    def before():
        security.load_user()
        lang = session.get("lang", DEFAULT)
        g.lang = lang if lang in LANGS else DEFAULT
        security.check_csrf()

    @app.after_request
    def headers(resp):
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data: https://tile.openstreetmap.org; "
            "script-src 'self'; style-src 'self'; connect-src 'self'; object-src 'none'; "
            "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
        resp.headers["X-Content-Type-Options"] = "nosniff"
        # OpenStreetMap asks for the site origin as referrer when serving tiles.
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return resp

    @app.context_processor
    def common():
        lang = g.get("lang", DEFAULT)
        return {
            "t": lambda key, **kw: translate(lang, key, **kw),
            "lang": lang, "dir": LANGS[lang]["dir"], "LANGS": LANGS,
            "user": g.get("user"), "csrf": security.csrf_token(),
            "is_staff": security.is_staff(),
        }

    @app.template_filter("day")
    def day(value, with_time=False):
        if not value:
            return ""
        d = datetime.fromisoformat(value)
        if g.get("lang", DEFAULT) == "en":
            return d.strftime("%d %b %Y, %H:%M" if with_time else "%d %b %Y")
        return d.strftime("%Y-%m-%d %H:%M" if with_time else "%Y-%m-%d")

    @app.template_filter("rs")
    def rs(value):
        return f"{int(value or 0):,}"

    @app.template_filter("num")
    def num(value):
        return "" if value is None else f"{value:g}"

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(409)
    @app.errorhandler(413)
    @app.errorhandler(429)
    def problem(err):
        words = {403: "Your account does not have access to this page.",
                 404: "That page was not found.",
                 413: "That file is too large. The limit is 8 MB."}
        return render_template("error.html", message=words.get(err.code, err.description)), err.code

    from .views import bp
    app.register_blueprint(bp)
    return app
