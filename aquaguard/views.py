"""All pages and the case workflow."""
import json
import math
import re
import secrets
import sqlite3
from datetime import datetime, timedelta

from flask import (Blueprint, abort, current_app, flash, g, jsonify, redirect,
                   render_template, request, send_from_directory, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from . import risk, vision
from .db import get_db, now, setting
from .i18n import LANGS, translate
from .security import (ACTIONS, PUBLIC_ACTIONS, broken_at, is_staff, is_verified_ngo,
                       limiter, log, need, voter_id)

bp = Blueprint("main", __name__)

OPEN = ("new", "reviewed", "assigned", "fixed")
PUBLIC_STATUSES = ("reviewed", "assigned", "fixed", "confirmed")
STEPS = ("new", "reviewed", "assigned", "fixed", "confirmed")
CAUSES = ("pipe", "rain", "sewage", "unclear")
LEVELS = ("high", "medium", "low", "unflagged", "unknown")
LEVEL_RANK = {"high": 0, "medium": 1, "low": 2, "unflagged": 2, "unknown": 3}
PAKISTAN = {"lat": (23.5, 37.2), "lng": (60.8, 77.9)}   # bounding box
DUPLICATE_METRES = 100
MERGE_SEARCH_METRES = 300
PLEDGE_MIN, PLEDGE_MAX = 100, 1_000_000
USERNAME = re.compile(r"^[A-Za-z0-9_.-]{3,40}$")


class FormError(ValueError):
    pass


def t(key, **params):
    return translate(g.get("lang", "en"), key, **params)


# ----------------------------------------------------------- form input
def number(name, low, high, label, cast=float, required=False):
    raw = request.form.get(name, "").strip()
    if not raw:
        if required:
            raise FormError(t("err.number", name=label, low=f"{low:,}", high=f"{high:,}"))
        return None
    try:
        value = cast(raw)
        if not math.isfinite(value) or not low <= value <= high:
            raise ValueError
    except (ValueError, OverflowError):
        raise FormError(t("err.number", name=label, low=f"{low:,}", high=f"{high:,}")) from None
    return value


def text(name, limit, error, required=False):
    value = request.form.get(name, "").strip()
    if (required and not value) or len(value) > limit:
        raise FormError(error)
    return value


def readings(prefix=""):
    """Read pH, TDS, turbidity and field test from the form (optionally prefixed)."""
    ph = number(prefix + "ph", 0, 14, "pH")
    tds = number(prefix + "tds", 0, 100_000, "TDS")
    turbidity = number(prefix + "turbidity", 0, 10_000, t("report.turbidity"))
    field_test = request.form.get(prefix + "field_test", "none")
    if field_test not in risk.FIELD_TESTS:
        raise FormError(t("err.choice"))
    if field_test == "none" and ph is None and tds is None and turbidity is None:
        raise FormError(t("err.need_reading"))
    return ph, tds, turbidity, field_test


def read_photo(field):
    file = request.files.get(field)
    return file.read() if file and file.filename else b""


# ------------------------------------------------------------- reports
def get_report(code):
    r = get_db().execute(
        """SELECT r.*, u.org AS ngo_org, u.reg_no, u.authority, u.payment_info,
                  u.verified_at AS ngo_verified_at
           FROM reports r LEFT JOIN users u ON u.id = r.ngo_id WHERE r.code = ?""",
        (code.strip().upper(),)).fetchone()
    if r is None:
        abort(404)
    return r


def privileged(r):
    """Staff and the assigned NGO see exact locations and private photos."""
    return is_staff() or bool(g.user and r["ngo_id"] and r["ngo_id"] == g.user["id"])


def spot(r):
    """Public pins are rounded: ~100 m for leaks, ~1 km for water sources (homes)."""
    if privileged(r):
        return r["lat"], r["lng"]
    digits = 3 if r["kind"] == "leak" else 2
    return round(r["lat"], digits), round(r["lng"], digits)


def open_nearby(kind, lat, lng, metres, exclude=None):
    """Open reports of this kind within `metres`, nearest first, as (distance, row)."""
    rows = get_db().execute(
        f"SELECT * FROM reports WHERE kind=? AND status IN ({','.join('?' * len(OPEN))})",
        (kind, *OPEN)).fetchall()
    found = [(vision.distance_m(lat, lng, r["lat"], r["lng"]), r) for r in rows
             if r["id"] != exclude]
    return sorted([(d, r) for d, r in found if d <= metres], key=lambda x: x[0])


def show_reasons(raw):
    return [t(key, **params) for key, params in json.loads(raw)]


def filters():
    args = request.args
    f = {"kind": args.get("kind", ""), "level": args.get("level", ""),
         "status": args.get("status", "")}
    if f["kind"] not in ("", "leak", "quality"):
        f["kind"] = ""
    if f["level"] not in ("",) + LEVELS:
        f["level"] = ""
    allowed = ("new",) + PUBLIC_STATUSES if is_staff() else PUBLIC_STATUSES
    if f["status"] not in ("",) + allowed:
        f["status"] = ""
    return f, allowed


def visible_cases(f, allowed):
    sql = f"SELECT * FROM reports WHERE status IN ({','.join('?' * len(allowed))})"
    params = list(allowed)
    for col in ("kind", "level", "status"):
        if f[col]:
            sql += f" AND {col}=?"
            params.append(f[col])
    rows = get_db().execute(sql, params).fetchall()
    return sorted(rows, key=lambda r: (r["status"] == "confirmed", LEVEL_RANK[r["level"]],
                                       -datetime.fromisoformat(r["created"]).timestamp()))


def move(r, expected, action, detail="", **values):
    """Change a case only from the expected status, so two people cannot both act."""
    cols = ",".join(f"{k}=?" for k in values)
    done = get_db().execute(f"UPDATE reports SET {cols} WHERE id=? AND status=?",
                            (*values.values(), r["id"], expected)).rowcount
    if not done:
        abort(409, "This case has already moved on. Reload it to see the current status.")
    log(action, r["code"], detail)
    get_db().commit()


# ------------------------------------------------------------ public
@bp.get("/")
def home():
    f, allowed = filters()
    rows = visible_cases(f, allowed)
    counts = get_db().execute(
        """SELECT SUM(status IN ('reviewed','assigned','fixed')) AS open,
                  SUM(status IN ('reviewed','assigned','fixed') AND level='high') AS high,
                  SUM(status='new') AS review,
                  SUM(status='confirmed') AS done FROM reports""").fetchone()
    stats = {k: counts[k] or 0 for k in ("open", "high", "review", "done")}
    return render_template("home.html", rows=rows, stats=stats, f=f, allowed=allowed,
                           levels=LEVELS, query=request.query_string.decode())


@bp.get("/api/reports")
def api_reports():
    f, allowed = filters()
    out = []
    for r in visible_cases(f, allowed):
        lat, lng = spot(r)
        out.append({"code": r["code"], "kind": r["kind"], "kind_text": t("kind." + r["kind"]),
                    "place": r["place"], "level": r["level"],
                    "level_text": t("level." + r["level"]), "status": r["status"],
                    "status_text": t("status." + r["status"]), "lat": lat, "lng": lng,
                    "url": url_for("main.detail", code=r["code"])})
    return jsonify(out)


@bp.route("/report", methods=["GET", "POST"])
def report():
    if request.method == "GET":
        return render_template("report.html", form={})
    key = ("report", request.remote_addr)
    if limiter().blocked(key, 3600, 20):
        flash(t("err.too_many"), "bad")
        return render_template("report.html", form=request.form), 429
    db = get_db()
    try:
        kind = request.form.get("kind")
        if kind not in ("leak", "quality"):
            raise FormError(t("err.kind"))
        try:
            lat = number("latitude", *PAKISTAN["lat"], "lat", required=True)
            lng = number("longitude", *PAKISTAN["lng"], "lng", required=True)
        except FormError:
            raise FormError(t("err.location")) from None
        place = text("place", 80, t("err.place"), required=True)
        description = text("description", 500, t("err.description"))
        blob = read_photo("photo")
        values = dict(source_type=None, ph=None, tds=None, turbidity=None, field_test=None,
                      spread=None, blocked=None)
        nearby = open_nearby(kind, lat, lng, DUPLICATE_METRES)
        if kind == "quality":
            source_type = request.form.get("source_type", "")
            if source_type not in risk.SOURCE_TYPES:
                raise FormError(t("err.choice"))
            ph, tds, turbidity, field_test = readings()
            level, reasons = risk.screen_water(ph, tds, turbidity, field_test)
            values.update(source_type=source_type, ph=ph, tds=tds, turbidity=turbidity,
                          field_test=field_test)
        else:
            if not blob:
                raise FormError(t("err.photo_needed"))
            spread = number("spread", 1, 3, t("report.spread"), int, required=True)
            blocked = int(request.form.get("blocked") == "1")
            level, reasons, _score = risk.score_leak(spread, blocked, len(nearby))
            values.update(spread=spread, blocked=blocked)
        photo = {}
        clues = []
        ai_label = ai_conf = None
        if blob:
            try:
                photo = vision.save_upload(blob, current_app.config["UPLOADS"], lat, lng)
            except vision.BadImage:
                raise FormError(t("err.bad_photo")) from None
            clues = photo["clues"]
            for other in db.execute("SELECT code, photo_hash FROM reports WHERE photo_hash IS NOT NULL"):
                if vision.hash_gap(photo["hash"], other["photo_hash"]) <= vision.SAME_PHOTO_GAP:
                    clues.append(f"Looks like the same photo as report {other['code']}.")
            if kind == "leak":
                ai_label, ai_conf = vision.detect_water(current_app.config["UPLOADS"] / photo["name"])
        dup_of = nearby[0][1]["id"] if nearby else None
        if nearby:
            clues.append(f"Possible duplicate: report {nearby[0][1]['code']} is "
                         f"{nearby[0][0]:.0f} m away.")
    except FormError as err:
        flash(str(err), "bad")
        return render_template("report.html", form=request.form), 400

    for _ in range(10):
        code = "AG-" + secrets.token_hex(3).upper()
        if not db.execute("SELECT 1 FROM reports WHERE code=?", (code,)).fetchone():
            break
    db.execute(
        """INSERT INTO reports(code, created, kind, lat, lng, place, description, source_type,
             photo, photo_pub, photo_hash, faces, clues, ai_label, ai_conf, ph, tds, turbidity,
             field_test, spread, blocked, level, reasons, dup_of)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (code, now(), kind, lat, lng, place, description, values["source_type"],
         photo.get("name"), photo.get("pub_name"), photo.get("hash"), photo.get("faces"),
         json.dumps(clues), ai_label, ai_conf, values["ph"], values["tds"], values["turbidity"],
         values["field_test"], values["spread"], values["blocked"], level,
         json.dumps(reasons), dup_of))
    log("submitted", code, f"{kind}, {level}")
    db.commit()
    limiter().add(key)
    flash(t("ok.received", code=code), "good")
    return redirect(url_for("main.detail", code=code))


@bp.get("/track")
def track():
    code = request.args.get("code", "").strip().upper()
    if code:
        if get_db().execute("SELECT 1 FROM reports WHERE code=?", (code,)).fetchone():
            return redirect(url_for("main.detail", code=code))
        flash(t("err.code_not_found"), "bad")
    return render_template("track.html", code=code)


@bp.get("/lang/<code>")
def set_lang(code):
    if code in LANGS:
        session["lang"] = code
    back = request.referrer or ""
    if not back.startswith(request.host_url):
        back = url_for("main.home")
    return redirect(back)


@bp.get("/r/<code>")
def detail(code):
    r = get_report(code)
    db = get_db()
    priv = privileged(r)
    followup_days = setting("followup_days")
    data = {
        "r": r, "priv": priv, "spot": spot(r), "reasons": show_reasons(r["reasons"]),
        "steps": [t(k) for k in risk.NEXT_STEPS.get(r["level"], [])] if r["kind"] == "quality" else [],
        "step_index": STEPS.index(r["status"]) if r["status"] in STEPS else -1,
        "STEPS": STEPS, "causes": CAUSES,
    }
    # Retest after a fix (water sources)
    retest = json.loads(r["retest"]) if r["retest"] else None
    if retest:
        retest["reasons_text"] = [t(k, **p) for k, p in retest["reasons"]]
    data["retest"] = retest
    # Pledges
    p = db.execute("SELECT COUNT(*) AS n, COALESCE(SUM(amount),0) AS total FROM pledges "
                   "WHERE report_id=?", (r["id"],)).fetchone()
    data["pledges"] = {"n": p["n"], "total": p["total"]}
    # Follow-up
    opens = None
    if r["confirmed_at"]:
        opens = datetime.fromisoformat(r["confirmed_at"]) + timedelta(days=followup_days)
    votes = {v["verdict"]: v["n"] for v in db.execute(
        "SELECT verdict, COUNT(*) AS n FROM followups WHERE report_id=? AND round=? GROUP BY verdict",
        (r["id"], r["reopened"]))}
    data["followup"] = {"opens": opens.isoformat(timespec="seconds") if opens else None,
                        "open": bool(r["status"] == "confirmed" and opens and datetime.now() >= opens),
                        "working": votes.get("working", 0), "returned": votes.get("returned", 0)}
    # Timeline
    shown = PUBLIC_ACTIONS if not priv else tuple(ACTIONS)
    data["timeline"] = db.execute(
        f"SELECT * FROM audit WHERE code=? AND action IN ({','.join('?' * len(shown))}) ORDER BY id",
        (r["code"], *shown)).fetchall()
    data["ACTIONS"], data["PUBLIC_ACTIONS"] = ACTIONS, PUBLIC_ACTIONS
    # Merge links
    data["merged_into"] = None
    if r["merged_into"]:
        data["merged_into"] = db.execute("SELECT code FROM reports WHERE id=?",
                                         (r["merged_into"],)).fetchone()["code"]
    # Staff-only information
    if priv:
        data["clues"] = json.loads(r["clues"])
        data["card"] = vision.model_card()
        data["model_ready"] = vision.model_ready()
        data["blur_ready"] = vision.face_blur_available()
        data["candidates"] = open_nearby(r["kind"], r["lat"], r["lng"], MERGE_SEARCH_METRES,
                                         exclude=r["id"]) if r["status"] == "new" else []
    role = g.user["role"] if g.user else None
    data["can"] = {
        "review": role == "reviewer" and r["status"] == "new",
        "claim": is_verified_ngo() and r["status"] == "reviewed",
        "claim_blocked": role == "ngo" and not is_verified_ngo() and r["status"] == "reviewed",
        "fix": role == "ngo" and r["ngo_id"] == g.user["id"] and r["status"] == "assigned",
        "recheck": role == "reviewer" and r["status"] == "fixed",
        "pledge": r["status"] == "assigned",
        "vote": data["followup"]["open"],
    }
    return render_template("detail.html", **data)


@bp.get("/photo/<code>/<which>")
def photo(code, which):
    r = get_report(code)
    if which == "before":
        private, public = r["photo"], r["photo_pub"]
        public_ok = bool(r["photo_public"]) and r["status"] in PUBLIC_STATUSES
    elif which == "after":
        private, public = r["proof"], r["proof_pub"]
        public_ok = r["status"] == "confirmed"
    else:
        abort(404)
    name = private if privileged(r) else public if public_ok else None
    if not name:
        abort(404)
    return send_from_directory(current_app.config["UPLOADS"], name, mimetype="image/jpeg", max_age=0)


@bp.post("/r/<code>/pledge")
def pledge(code):
    r = get_report(code)
    key = ("pledge", request.remote_addr)
    if r["status"] != "assigned":
        flash(t("err.pledge_closed"), "bad")
    elif limiter().blocked(key, 3600, 30):
        flash(t("err.too_many"), "bad")
    else:
        try:
            amount = number("amount", PLEDGE_MIN, PLEDGE_MAX, t("case.pledge_amount"), int, True)
        except FormError as err:
            flash(str(err), "bad")
        else:
            get_db().execute("INSERT INTO pledges(report_id, amount, at) VALUES(?,?,?)",
                             (r["id"], amount, now()))
            log("pledge", r["code"], f"Rs {amount}")
            get_db().commit()
            limiter().add(key)
            flash(t("ok.pledge"), "good")
    return redirect(url_for("main.detail", code=r["code"]) + "#ngo")


@bp.post("/r/<code>/followup")
def followup(code):
    r = get_report(code)
    db = get_db()
    verdict = request.form.get("verdict")
    key = ("vote", request.remote_addr)
    opens = (datetime.fromisoformat(r["confirmed_at"]) + timedelta(days=setting("followup_days"))
             if r["confirmed_at"] else None)
    if r["status"] != "confirmed" or not opens or datetime.now() < opens:
        flash(t("err.vote_closed"), "bad")
    elif verdict not in ("working", "returned"):
        flash(t("err.choice"), "bad")
    elif limiter().blocked(key, 3600, 20):
        flash(t("err.too_many"), "bad")
    else:
        try:
            db.execute("INSERT INTO followups(report_id, round, verdict, voter, at) VALUES(?,?,?,?,?)",
                       (r["id"], r["reopened"], verdict, voter_id(r["code"]), now()))
        except sqlite3.IntegrityError:
            flash(t("err.voted"), "bad")
            return redirect(url_for("main.detail", code=r["code"]) + "#followup")
        log("vote", r["code"], verdict)
        limiter().add(key)
        returned = db.execute("SELECT COUNT(*) FROM followups WHERE report_id=? AND round=? "
                              "AND verdict='returned'", (r["id"], r["reopened"])).fetchone()[0]
        if returned >= setting("reopen_votes"):
            done = db.execute("UPDATE reports SET status='assigned', reopened=reopened+1 "
                              "WHERE id=? AND status='confirmed'", (r["id"],)).rowcount
            if done:
                log("reopened", r["code"], f"{returned} 'problem returned' votes", actor="community")
        db.commit()
        flash(t("ok.vote"), "good")
    return redirect(url_for("main.detail", code=r["code"]) + "#followup")


# ------------------------------------------------------------ accounts
@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        name = request.form.get("username", "").strip()[:80]
        keys = [("login-ip", request.remote_addr), ("login-user", name.lower())]
        if any(limiter().blocked(k, 300, 5) for k in keys):
            abort(429, "Too many failed sign-ins. Wait five minutes and try again.")
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE username=?", (name,)).fetchone()
        # Always check a hash, so response time does not reveal which usernames exist.
        ok = check_password_hash(user["pw"] if user else current_app.config["DUMMY_HASH"],
                                 request.form.get("password", ""))
        if user and ok:
            lang = session.get("lang")
            session.clear()
            if lang:
                session["lang"] = lang
            session.permanent = True
            session["uid"] = user["id"]
            log("signin", actor=user["username"])
            db.commit()
            nxt = request.args.get("next", "")
            if nxt.startswith("/") and not nxt.startswith("//"):
                return redirect(nxt)
            return redirect(url_for("main.admin" if user["role"] == "admin" else "main.work"))
        for k in keys:
            limiter().add(k)
        log("signin_failed", detail=name, actor="public")
        db.commit()
        flash("Username or password is wrong.", "bad")
    return render_template("login.html")


@bp.post("/logout")
def logout():
    lang = session.get("lang")
    session.clear()
    if lang:
        session["lang"] = lang
    return redirect(url_for("main.home"))


@bp.get("/work")
@need("reviewer", "ngo")
def work():
    q = get_db().execute
    if g.user["role"] == "reviewer":
        groups = [
            ("New reports to review", q("SELECT * FROM reports WHERE status='new' ORDER BY created").fetchall()),
            ("Reported fixes to check", q("SELECT * FROM reports WHERE status='fixed' ORDER BY fixed_at").fetchall()),
        ]
    else:
        groups = [("Your cases", q("SELECT * FROM reports WHERE ngo_id=? ORDER BY "
                                   "CASE status WHEN 'assigned' THEN 0 WHEN 'fixed' THEN 1 ELSE 2 END, created",
                                   (g.user["id"],)).fetchall())]
        if is_verified_ngo():
            groups.append(("Approved cases open for an NGO",
                           q("SELECT * FROM reports WHERE status='reviewed' ORDER BY created").fetchall()))
    return render_template("work.html", groups=groups, verified=is_verified_ngo())


# ------------------------------------------------------- case workflow
@bp.post("/r/<code>/review")
@need("reviewer")
def review(code):
    r = get_report(code)
    if request.form.get("decision") == "reject":
        move(r, "new", "rejected", request.form.get("note", "").strip()[:300], status="rejected")
        flash(f"{r['code']} rejected and kept off the public map.", "good")
        return redirect(url_for("main.work"))
    cause = request.form.get("cause") if r["kind"] == "leak" else None
    if r["kind"] == "leak" and cause not in CAUSES:
        flash("Choose the cause before approving.", "bad")
        return redirect(url_for("main.detail", code=r["code"]))
    public = int(request.form.get("photo_public") == "1" and bool(r["photo"]))
    move(r, "new", "approved", cause or "", status="reviewed", cause=cause, photo_public=public)
    flash("Approved. It is now on the public map and open for verified NGOs.", "good")
    return redirect(url_for("main.detail", code=r["code"]))


@bp.post("/r/<code>/merge")
@need("reviewer")
def merge(code):
    r = get_report(code)
    target_code = request.form.get("target", "").strip().upper()
    target = get_db().execute("SELECT * FROM reports WHERE code=?", (target_code,)).fetchone()
    if (not target or target["id"] == r["id"] or target["kind"] != r["kind"]
            or target["status"] not in OPEN):
        flash("Choose an open case of the same kind to merge into.", "bad")
        return redirect(url_for("main.detail", code=r["code"]))
    db = get_db()
    done = db.execute("UPDATE reports SET status='merged', merged_into=? WHERE id=? AND status='new'",
                      (target["id"], r["id"])).rowcount
    if not done:
        abort(409, "This case has already moved on. Reload it to see the current status.")
    db.execute("UPDATE reports SET reporters = reporters + ? WHERE id=?", (r["reporters"], target["id"]))
    log("merged", r["code"], target["code"])
    log("merge_target", target["code"], r["code"])
    db.commit()
    flash(f"{r['code']} merged into {target['code']}.", "good")
    return redirect(url_for("main.detail", code=target["code"]))


@bp.post("/r/<code>/claim")
@need("ngo")
def claim(code):
    r = get_report(code)
    if not is_verified_ngo():
        abort(403)
    try:
        estimate = number("estimate", 1, 100_000_000, "Estimate", int, True)
        plan = text("plan", 500, "Describe the plan in up to 500 characters.", required=True)
    except FormError as err:
        flash(str(err), "bad")
        return redirect(url_for("main.detail", code=r["code"]))
    move(r, "reviewed", "claimed", f"Estimate Rs {estimate:,}", status="assigned",
         ngo_id=g.user["id"], estimate=estimate, plan=plan, claimed_at=now())
    flash("Case claimed. Your plan, estimate and payment channel are now public.", "good")
    return redirect(url_for("main.detail", code=r["code"]))


@bp.post("/r/<code>/fix")
@need("ngo")
def fix(code):
    r = get_report(code)
    if r["ngo_id"] != g.user["id"]:
        abort(403)
    if r["status"] != "assigned":
        abort(409, "This case is not waiting for a fix.")
    try:
        spent = number("spent", 0, 100_000_000, "Spending", int, True)
        retest = None
        if r["kind"] == "quality":
            ph, tds, turbidity, field_test = readings("retest_")
            level, reasons = risk.screen_water(ph, tds, turbidity, field_test)
            retest = json.dumps({"ph": ph, "tds": tds, "turbidity": turbidity,
                                 "field_test": field_test, "level": level, "reasons": reasons})
        blob = read_photo("proof")
        if not blob:
            raise FormError("Add an after photo.")
        try:
            up = vision.save_upload(blob, current_app.config["UPLOADS"], r["lat"], r["lng"])
        except vision.BadImage:
            raise FormError("That file is not a readable JPG, PNG or WebP photo.") from None
    except FormError as err:
        flash(str(err), "bad")
        return redirect(url_for("main.detail", code=r["code"]))
    move(r, "assigned", "fixed", f"Spent Rs {spent:,}. " + " ".join(up["clues"]), status="fixed",
         spent=spent, retest=retest, proof=up["name"], proof_pub=up["pub_name"], fixed_at=now())
    flash("Fix reported. A reviewer will check it independently.", "good")
    return redirect(url_for("main.detail", code=r["code"]))


@bp.post("/r/<code>/recheck")
@need("reviewer")
def recheck(code):
    r = get_report(code)
    try:
        note = text("note", 300, "Write a note of up to 300 characters on what you checked.", required=True)
    except FormError as err:
        flash(str(err), "bad")
        return redirect(url_for("main.detail", code=r["code"]))
    if request.form.get("decision") == "pass":
        move(r, "fixed", "confirmed", note, status="confirmed", recheck_note=note, confirmed_at=now())
        flash("Fix confirmed. Community follow-up opens after the set period.", "good")
    else:
        move(r, "fixed", "sent_back", note, status="assigned", recheck_note=note)
        flash("Sent back to the NGO with your note.", "good")
    return redirect(url_for("main.detail", code=r["code"]))


# ---------------------------------------------------------------- admin
@bp.get("/admin")
@need("admin")
def admin():
    db = get_db()
    rows = db.execute("SELECT * FROM audit ORDER BY id").fetchall()
    return render_template(
        "admin.html", rows=list(reversed(rows))[:200], total=len(rows), broken=broken_at(rows),
        ngos=db.execute("SELECT * FROM users WHERE role='ngo' ORDER BY org").fetchall(),
        users=db.execute("SELECT * FROM users ORDER BY role, username").fetchall(),
        ACTIONS=ACTIONS, followup_days=setting("followup_days"),
        reopen_votes=setting("reopen_votes"))


@bp.post("/admin/ngo/<int:uid>")
@need("admin")
def verify_ngo(uid):
    db = get_db()
    ngo = db.execute("SELECT * FROM users WHERE id=? AND role='ngo'", (uid,)).fetchone() or abort(404)
    if request.form.get("action") == "unverify":
        db.execute("UPDATE users SET verified_at=NULL, verified_by=NULL WHERE id=?", (uid,))
        log("ngo_unverified", detail=ngo["org"])
        flash(f"Verification removed for {ngo['org']}.", "good")
    else:
        try:
            reg_no = text("reg_no", 60, "Enter the registration number.", required=True)
            authority = text("authority", 120, "Enter the authority that registered the NGO.", required=True)
            payment = text("payment_info", 300, "Enter the NGO's official payment channel.", required=True)
        except FormError as err:
            flash(str(err), "bad")
            return redirect(url_for("main.admin"))
        db.execute("UPDATE users SET reg_no=?, authority=?, payment_info=?, verified_at=?, verified_by=? "
                   "WHERE id=?", (reg_no, authority, payment, now(), g.user["username"], uid))
        log("ngo_verified", detail=f"{ngo['org']}: {reg_no}, {authority}")
        flash(f"{ngo['org']} verified.", "good")
    db.commit()
    return redirect(url_for("main.admin"))


@bp.post("/admin/users")
@need("admin")
def create_user():
    db = get_db()
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    role = request.form.get("role", "")
    org = request.form.get("org", "").strip()[:120] or None
    problem = None
    if not USERNAME.match(username):
        problem = "Usernames are 3 to 40 letters, digits, dots, dashes or underscores."
    elif len(password) < 10:
        problem = "Passwords must be at least 10 characters."
    elif role not in ("reviewer", "ngo", "admin"):
        problem = "Choose a role."
    elif role == "ngo" and not org:
        problem = "Enter the NGO's name."
    elif db.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
        problem = "That username is taken."
    if problem:
        flash(problem, "bad")
    else:
        db.execute("INSERT INTO users(username, pw, role, org, created) VALUES(?,?,?,?,?)",
                   (username, generate_password_hash(password), role, org, now()))
        log("user_created", detail=f"{username} ({role})")
        db.commit()
        flash(f"Account {username} created." + (" Verify the NGO before it can claim cases."
                                                 if role == "ngo" else ""), "good")
    return redirect(url_for("main.admin"))


@bp.post("/admin/settings")
@need("admin")
def settings():
    try:
        days = number("followup_days", 0, 365, "Follow-up delay", int, True)
        votes = number("reopen_votes", 1, 50, "Votes to reopen", int, True)
    except FormError as err:
        flash(str(err), "bad")
    else:
        db = get_db()
        db.execute("UPDATE meta SET value=? WHERE key='followup_days'", (str(days),))
        db.execute("UPDATE meta SET value=? WHERE key='reopen_votes'", (str(votes),))
        log("settings", detail=f"follow-up after {days} day(s), reopen at {votes} vote(s)")
        db.commit()
        flash("Settings saved.", "good")
    return redirect(url_for("main.admin"))
