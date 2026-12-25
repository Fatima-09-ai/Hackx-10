"""AquaGuard Pakistan: Report. Donate. Volunteer. Transform.

An agentic, AI-assisted environmental welfare platform connecting citizens, NGOs,
donors, volunteers and government authorities. Water is the flagship use case.
"""
import os
import secrets
from datetime import datetime, timedelta
from pathlib import Path

from flask import Flask, g, render_template, request, session
from werkzeug.security import generate_password_hash

from . import db as dbm
from . import security
from .categories import CATEGORIES, GROUP_ICONS, group_of
from .i18n import DEFAULT, LANGS, translate

ROOT = Path(__file__).resolve().parent.parent


def create_app(data_dir=None):
    app = Flask(__name__)
    data = Path(data_dir or os.environ.get("AQUAGUARD_DATA") or ROOT / "instance")
    uploads = data / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    (data / "reports").mkdir(exist_ok=True)

    keyfile = data / "secret.key"
    if not keyfile.exists():
        keyfile.write_text(secrets.token_hex(32))
        try:
            keyfile.chmod(0o600)
        except OSError:
            pass

    app.config.update(
        SECRET_KEY=keyfile.read_text().strip(),
        MAX_CONTENT_LENGTH=16 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(days=7),
        DATA_DIR=data, UPLOADS=uploads, DB_PATH=data / "aquaguard.db",
        DUMMY_HASH=generate_password_hash(secrets.token_hex(8)),
        # AI engine: "local", "claude" or "auto" (Claude when ANTHROPIC_API_KEY is set).
        AI_ENGINE=os.environ.get("AQUAGUARD_AI", "auto"),
        # Run the AI workflow inline instead of in a background thread (tests).
        AGENT_SYNC=False,
    )
    hosting(app)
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
        # PDFs are shown by the browser's own viewer: the page policy below is for HTML only.
        if resp.mimetype != "application/pdf":
            resp.headers["Content-Security-Policy"] = (
                # blob: is the photo the visitor just picked (preview, shrinking before upload).
                "default-src 'self'; img-src 'self' data: blob: https://tile.openstreetmap.org; "
                "script-src 'self'; style-src 'self'; font-src 'self'; connect-src 'self'; object-src 'none'; "
                "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
        resp.headers["X-Content-Type-Options"] = "nosniff"
        # OpenStreetMap asks for the site origin as referrer when serving tiles.
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return resp

    @app.context_processor
    def common():
        lang = g.get("lang", DEFAULT)
        user = g.get("user")
        unseen = False
        if user is not None:
            try:
                from .social import unseen_updates
                unseen = unseen_updates(user)
            except Exception:  # never break a page over the notification dot
                unseen = False
        return {
            "t": lambda key, **kw: translate(lang, key, **kw),
            "lang": lang, "dir": LANGS[lang]["dir"], "LANGS": LANGS,
            "user": user, "csrf": security.csrf_token(),
            "is_staff": security.is_staff(), "endpoint": request.endpoint or "",
            "unseen": unseen, "CATEGORY_LIST": CATEGORIES, "GROUP_ICONS": GROUP_ICONS,
            "group_of": group_of, "initials": initials,
            "cat_icon": lambda c: CATEGORIES.get(c, {}).get("icon", "heart"),
            "status_text": lambda r: status_text(lang, r),
        }

    @app.template_filter("day")
    def day(value, with_time=False):
        if not value:
            return ""
        d = datetime.fromisoformat(value)
        if g.get("lang", DEFAULT) == "en":
            return d.strftime("%d %b %Y, %H:%M" if with_time else "%d %b %Y")
        return d.strftime("%Y-%m-%d %H:%M" if with_time else "%Y-%m-%d")

    @app.template_filter("eventday")
    def eventday(value):
        """'Sun, 19 Jan' style date for events."""
        if not value:
            return ""
        try:
            d = datetime.fromisoformat(value)
        except ValueError:
            return value
        return d.strftime("%a, %d %b") if g.get("lang", DEFAULT) == "en" else d.strftime("%Y-%m-%d")

    @app.template_filter("ago")
    def ago(value):
        lang = g.get("lang", DEFAULT)
        try:
            seconds = (datetime.now() - datetime.fromisoformat(value)).total_seconds()
        except (TypeError, ValueError):
            return ""
        if seconds < 60:
            return translate(lang, "time.now")
        if seconds < 3600:
            return translate(lang, "time.m", n=int(seconds // 60))
        if seconds < 86400:
            return translate(lang, "time.h", n=int(seconds // 3600))
        if seconds < 86400 * 30:
            return translate(lang, "time.d", n=int(seconds // 86400))
        return day(value)

    @app.template_filter("rs")
    def rs(value):
        return f"{int(value or 0):,}"

    @app.template_filter("num")
    def num(value):
        return "" if value is None else f"{value:g}"

    @app.template_filter("fromjson")
    def fromjson(value):
        import json
        try:
            return json.loads(value or "null") or []
        except ValueError:
            return []

    @app.template_filter("compact")
    def compact(value):
        value = int(value or 0)
        if value >= 1000:
            return f"{value / 1000:.1f}k".replace(".0k", "k")
        return str(value)

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(409)
    @app.errorhandler(413)
    @app.errorhandler(429)
    def problem(err):
        limit = app.config["MAX_CONTENT_LENGTH"] / (1024 * 1024)
        words = {403: "Your account does not have access to this page.",
                 404: "That page was not found.",
                 413: f"That file is too large. The limit is {limit:g} MB per upload."}
        return render_template("error.html", message=words.get(err.code, err.description)), err.code

    from .views import bp
    app.register_blueprint(bp)
    return app


def hosting(app):
    """Settings for running online. All are off unless their environment variable is set.

    AQUAGUARD_PROXY_HOPS     how many proxies sit in front (Vercel + Render = 2), so rate
                             limits see each visitor's address and links use the public host
    AQUAGUARD_SECURE_COOKIES send the sign-in cookie over HTTPS only
    AQUAGUARD_FRESH_SESSIONS the host restores the demo data on every restart: sign everyone
                             out on restart too
    AQUAGUARD_PUBLIC_HOST    the address visitors use (e.g. a Vercel frontend that forwards
                             here), for links and same-site checks
    AQUAGUARD_AGENT_SYNC     run the AI workflow inside the request: serverless hosts stop
                             background threads once the response is sent
    AQUAGUARD_MAX_UPLOAD_MB  largest request the host accepts (Vercel: 4.5). Browsers shrink
                             big photos to fit before uploading (app.js)
    """
    max_mb = os.environ.get("AQUAGUARD_MAX_UPLOAD_MB")
    if max_mb:
        app.config["MAX_CONTENT_LENGTH"] = int(float(max_mb) * 1024 * 1024)
    hops = int(os.environ.get("AQUAGUARD_PROXY_HOPS") or 0)
    if hops:
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=1, x_host=1)
    public = os.environ.get("AQUAGUARD_PUBLIC_HOST")
    if public:
        inner = app.wsgi_app

        def as_public(environ, start_response):
            environ.update(HTTP_HOST=public, SERVER_NAME=public, SERVER_PORT="443")
            environ["wsgi.url_scheme"] = "https"
            return inner(environ, start_response)
        app.wsgi_app = as_public
    if os.environ.get("AQUAGUARD_AGENT_SYNC"):
        app.config["AGENT_SYNC"] = True
    if os.environ.get("AQUAGUARD_SECURE_COOKIES"):
        app.config["SESSION_COOKIE_SECURE"] = True
    if os.environ.get("AQUAGUARD_FRESH_SESSIONS"):
        app.config["SESSION_COOKIE_NAME"] = "session_" + secrets.token_hex(4)


def status_text(lang, r):
    """Status label in the words of the case's pathway (e.g. a government case 'with the authority')."""
    from .i18n import T
    keys = r.keys() if hasattr(r, "keys") else []
    pathway = r["pathway"] if "pathway" in keys else None
    key = f"status.{pathway}.{r['status']}"
    return translate(lang, key if pathway and key in T else f"status.{r['status']}")


def initials(name):
    parts = [p for p in (name or "?").replace("(", " ").split() if p[:1].isalnum()]
    return ("".join(p[0] for p in parts[:2]) or "?").upper()
