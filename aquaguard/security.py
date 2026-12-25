"""Sign-in, roles, CSRF, rate limits and the tamper-evident audit log."""
import hashlib
import hmac
import json
import secrets
import time
from collections import defaultdict
from functools import wraps

from flask import abort, current_app, g, redirect, request, session, url_for

from .db import get_db, now

# Audit actions. Those in PUBLIC_ACTIONS appear on a case's public timeline.
ACTIONS = {
    "submitted": "Report submitted",
    "approved": "Report approved",
    "rejected": "Report rejected",
    "merged": "Merged into another case",
    "merge_target": "Another report merged in",
    "claimed": "Case claimed by NGO",
    "fixed": "Fix reported",
    "confirmed": "Fix confirmed",
    "sent_back": "Fix failed check, sent back",
    "reopened": "Reopened after follow-up",
    "pledge": "Simulated pledge",
    "vote": "Follow-up vote",
    "signin": "Signed in",
    "signin_failed": "Failed sign-in",
    "ngo_verified": "NGO verification granted",
    "ngo_unverified": "NGO verification removed",
    "user_created": "Account created",
    "settings": "Settings changed",
}
PUBLIC_ACTIONS = ("submitted", "approved", "merge_target", "claimed", "fixed",
                  "confirmed", "sent_back", "reopened")


# ------------------------------------------------------------ rate limits
class Limiter:
    """In-memory sliding-window counter. Resets when the server restarts."""

    def __init__(self):
        self.hits = defaultdict(list)

    def count(self, key, window):
        cutoff = time.time() - window
        self.hits[key] = [t for t in self.hits[key] if t > cutoff]
        return len(self.hits[key])

    def add(self, key):
        self.hits[key].append(time.time())

    def blocked(self, key, window, limit):
        return self.count(key, window) >= limit


def limiter():
    return current_app.extensions["aquaguard_limiter"]


# ---------------------------------------------------------------- users
def load_user():
    g.user = None
    uid = session.get("uid")
    if uid:
        g.user = get_db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if g.user is None:
            session.clear()


def role():
    return g.user["role"] if g.get("user") else None


def is_staff():
    return role() in ("reviewer", "admin")


def is_verified_ngo(user=None):
    user = user if user is not None else g.get("user")
    return bool(user and user["role"] == "ngo" and user["verified_at"])


def need(*roles):
    """Allow only signed-in users with one of these roles."""
    def wrap(fn):
        @wraps(fn)
        def inner(*args, **kwargs):
            if not g.get("user"):
                return redirect(url_for("main.login", next=request.path))
            if g.user["role"] not in roles:
                abort(403)
            return fn(*args, **kwargs)
        return inner
    return wrap


# ------------------------------------------------------------------ CSRF
def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


def check_csrf():
    if request.method == "POST":
        sent = request.form.get("csrf", "")
        if not hmac.compare_digest(sent.encode(), csrf_token().encode()):
            abort(400, "This form expired. Go back, reload the page and try again.")


# ------------------------------------------------------------ audit log
def _mac(prev, *parts):
    msg = json.dumps([prev, *parts], ensure_ascii=False).encode()
    return hmac.new(current_app.config["SECRET_KEY"].encode(), msg, hashlib.sha256).hexdigest()


def log(action, code="", detail="", actor=None, at=None, db=None):
    """Append an audit entry chained to the previous one. The caller commits."""
    db = db or get_db()
    if actor is None:
        actor = g.user["username"] if g.get("user") else "public"
    last = db.execute("SELECT mac FROM audit ORDER BY id DESC LIMIT 1").fetchone()
    row = (at or now(), actor, action, code, detail)
    db.execute("INSERT INTO audit(at,actor,action,code,detail,mac) VALUES(?,?,?,?,?,?)",
               (*row, _mac(last["mac"] if last else "", *row)))


def broken_at(rows):
    """Return the id of the first audit row whose chain does not check out, or None.

    Detects edited or deleted older rows. Deleting only the newest rows is not
    detected; a real deployment should copy signatures to a separate system.
    """
    prev = ""
    for r in rows:
        want = _mac(prev, r["at"], r["actor"], r["action"], r["code"], r["detail"])
        if not hmac.compare_digest(want, r["mac"]):
            return r["id"]
        prev = r["mac"]
    return None


def voter_id(code):
    """Anonymous, per-browser id for one vote per person per case."""
    if "voter" not in session:
        session["voter"] = secrets.token_hex(16)
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, f"{session['voter']}:{code}".encode(), hashlib.sha256).hexdigest()
