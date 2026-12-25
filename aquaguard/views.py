"""Core pages: reporting, case pages, the case workflow, sign-in.

The social feed, campaigns, donations and volunteering are in social.py; the NGO
portal, authority actions and admin dashboard are in portal.py. All register on
the same blueprint ("main").
"""
import io
import json
import math
import re
import secrets
import sqlite3
from datetime import date, datetime, timedelta

from flask import (Blueprint, abort, current_app, flash, g, jsonify, redirect,
                   render_template, request, send_from_directory, session, url_for)
from PIL import Image
from werkzeug.security import check_password_hash, generate_password_hash

from . import agent, ai, pdfgen, risk, vision
from .categories import AUTHORITIES, CATEGORIES
from .db import get_db, now, setting
from .i18n import LANGS, translate
from .security import (ACTIONS, PUBLIC_ACTIONS, account_key, is_staff, is_verified_ngo,
                       limiter, log, need, voter_id)

bp = Blueprint("main", __name__)

OPEN = ("new", "analyzed", "reviewed", "matched", "accepted", "funding", "authority", "assigned", "fixed")
PUBLIC_STATUSES = ("reviewed", "matched", "accepted", "funding", "authority", "assigned", "fixed", "confirmed")
IN_PROGRESS = ("reviewed", "matched", "accepted", "funding", "authority", "assigned", "fixed")
# Lifecycle shown on a case page, by route. "campaign" is complete once a campaign is approved.
LIFECYCLES = {
    "ngo": ("new", "analyzed", "reviewed", "matched", "accepted", "campaign", "funding",
            "assigned", "fixed", "confirmed"),
    "gov": ("new", "analyzed", "reviewed", "authority", "assigned", "fixed", "confirmed"),
    "open": ("new", "analyzed", "reviewed", "assigned", "fixed", "confirmed"),
}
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


def wants_json():
    return request.headers.get("X-Requested-With") == "fetch"


def back_to(default):
    """Redirect target from a form's 'next' field, if it is a local path."""
    nxt = request.form.get("next") or request.args.get("next") or ""
    if nxt.startswith("/") and not nxt.startswith("//"):
        return nxt
    return default


# ----------------------------------------------------------- form input
def number(name, low, high, label, cast=float, required=False):
    raw = request.form.get(name, "").strip().replace(",", "")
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


def readings(prefix="", required=True):
    """Read pH, TDS, turbidity and field test from the form (optionally prefixed)."""
    ph = number(prefix + "ph", 0, 14, "pH")
    tds = number(prefix + "tds", 0, 100_000, "TDS")
    turbidity = number(prefix + "turbidity", 0, 10_000, t("report.turbidity"))
    field_test = request.form.get(prefix + "field_test", "none") or "none"
    if field_test not in risk.FIELD_TESTS:
        raise FormError(t("err.choice"))
    if required and field_test == "none" and ph is None and tds is None and turbidity is None:
        raise FormError(t("err.need_reading"))
    return ph, tds, turbidity, field_test


def read_photo(field):
    file = request.files.get(field)
    return file.read() if file and file.filename else b""


def save_photo(blob, lat=None, lng=None):
    try:
        return vision.save_upload(blob, current_app.config["UPLOADS"], lat, lng)
    except vision.BadImage:
        raise FormError(t("err.bad_photo")) from None


def unique_code(prefix, table):
    db = get_db()
    for _ in range(20):
        code = prefix + secrets.token_hex(3).upper()
        if not db.execute(f"SELECT 1 FROM {table} WHERE code=?", (code,)).fetchone():
            return code
    raise RuntimeError("could not make a unique code")


# ------------------------------------------------------------- reports
def get_report(code):
    r = get_db().execute(
        """SELECT r.*, u.org AS ngo_org, u.reg_no, u.authority, u.payment_info,
                  u.verified_at AS ngo_verified_at,
                  rep.display_name AS reporter_name, rep.username AS reporter_username
           FROM reports r LEFT JOIN users u ON u.id = r.ngo_id
           LEFT JOIN users rep ON rep.id = r.user_id WHERE r.code = ?""",
        (code.strip().upper(),)).fetchone()
    if r is None:
        abort(404)
    return r


def offered_to_me(r):
    if not (g.get("user") and g.user["role"] == "ngo"):
        return None
    return get_db().execute("SELECT * FROM offers WHERE report_id=? AND ngo_id=? AND status='offered'",
                            (r["id"], g.user["id"])).fetchone()


def responsible(r):
    """The NGO, authority account or citizen organiser that must act on this case now."""
    u = g.get("user")
    if not u:
        return False
    return bool((r["ngo_id"] and r["ngo_id"] == u["id"]) or (r["authority_id"] and r["authority_id"] == u["id"])
                or (r["organizer_id"] and r["organizer_id"] == u["id"]))


def privileged(r):
    """Staff, the assigned NGO or authority, and an NGO with a live offer see exact
    locations, private photos and the full AI analysis. A citizen organiser does not:
    they work from the public, face-blurred copy like everyone else."""
    u = g.get("user")
    org = bool(u and ((r["ngo_id"] and r["ngo_id"] == u["id"]) or (r["authority_id"] and r["authority_id"] == u["id"])))
    return is_staff() or org or bool(offered_to_me(r))


def is_reporter(r):
    """The signed-in person who submitted this report."""
    return bool(g.get("user") and r["user_id"] and r["user_id"] == g.user["id"])


def can_get_pdf(r):
    return privileged(r) or is_reporter(r)


def pdf_ready(r):
    return bool(r["pdf"]) and pdfgen.is_valid_pdf(current_app.config["DATA_DIR"] / "reports" / r["pdf"])


def spot(r):
    """Public pins are rounded: ~100 m for leaks and street problems, ~1 km for water
    sources (often at homes)."""
    if privileged(r):
        return r["lat"], r["lng"]
    digits = 2 if r["kind"] == "quality" else 3
    return round(r["lat"], digits), round(r["lng"], digits)


def open_nearby(category, lat, lng, metres, exclude=None):
    """Open reports of this category within `metres`, nearest first, as (distance, row)."""
    rows = get_db().execute(
        f"SELECT * FROM reports WHERE category=? AND status IN ({','.join('?' * len(OPEN))})",
        (category, *OPEN)).fetchall()
    found = [(vision.distance_m(lat, lng, r["lat"], r["lng"]), r) for r in rows if r["id"] != exclude]
    return sorted([(d, r) for d, r in found if d <= metres], key=lambda x: x[0])


def show_reasons(raw):
    return [t(key, **params) for key, params in json.loads(raw)]


def filters():
    args = request.args
    f = {"category": args.get("category", ""), "level": args.get("level", ""),
         "status": args.get("status", ""), "kind": args.get("kind", "")}
    if f["category"] not in ("",) + tuple(CATEGORIES):
        f["category"] = ""
    if f["kind"] not in ("", "leak", "quality", "issue"):
        f["kind"] = ""
    if f["level"] not in ("",) + LEVELS:
        f["level"] = ""
    allowed = ("new", "analyzed") + PUBLIC_STATUSES if is_staff() else PUBLIC_STATUSES
    if f["status"] not in ("",) + allowed:
        f["status"] = ""
    return f, allowed


def visible_cases(f, allowed):
    sql = f"SELECT * FROM reports WHERE status IN ({','.join('?' * len(allowed))})"
    params = list(allowed)
    for col in ("category", "kind", "level", "status"):
        if f.get(col):
            sql += f" AND {col}=?"
            params.append(f[col])
    rows = get_db().execute(sql, params).fetchall()
    return sorted(rows, key=lambda r: (r["status"] == "confirmed", LEVEL_RANK[r["level"]],
                                       -datetime.fromisoformat(r["created"]).timestamp()))


def move(r, expected, action, detail="", **values):
    """Change a case only from the expected status(es), so two people cannot both act."""
    expected = (expected,) if isinstance(expected, str) else tuple(expected)
    cols = ",".join(f"{k}=?" for k in values)
    done = get_db().execute(
        f"UPDATE reports SET {cols} WHERE id=? AND status IN ({','.join('?' * len(expected))})",
        (*values.values(), r["id"], *expected)).rowcount
    if not done:
        abort(409, "This case has already moved on. Reload it to see the current status.")
    log(action, r["code"], detail)
    get_db().commit()


# Progress timelines by pathway. Each stage is complete only when its real event happened.
STAGES = {
    "citizen": ("reported", "analyzed", "campaign_published", "resources_gathered", "action_started", "resolved"),
    "ngo": ("reported", "analyzed", "ngo_matched", "ngo_accepted", "action_started", "resolved"),
    "government": ("reported", "analyzed", "pdf_generated", "authority_submitted", "in_progress", "resolved"),
}
AUTHORITY_CHANNELS = ("Pakistan Citizen Portal", "Authority helpline or phone", "Email", "Letter or office visit",
                      "Other")


def analysis_of(r):
    return json.loads(r["analysis"]) if r["analysis"] else {}


def pathway_of(r, analysis=None):
    """The case's pathway: confirmed by a person or the low-risk rule, else the AI recommendation."""
    if r["pathway"]:
        return r["pathway"]
    info = (analysis if analysis is not None else analysis_of(r)).get("pathway") or {}
    return info.get("pathway") or {"gov": "government"}.get(r["route"], "ngo")


def fallback_of(r, analysis=None):
    """For an NGO-led case with no eligible NGO: 'citizen' (safe for volunteers) or 'government'."""
    info = (analysis if analysis is not None else analysis_of(r)).get("pathway") or {}
    return info.get("fallback")


def stages(r, campaign=None):
    """[{key, done, at}] for the case's pathway, from the audit log and stored facts."""
    db = get_db()
    events = {e["action"]: e["at"] for e in db.execute(
        "SELECT action, MIN(at) AS at FROM audit WHERE code=? GROUP BY action", (r["code"],))}
    camp = {}
    if campaign:
        camp = {e["action"]: e["at"] for e in db.execute(
            "SELECT action, MIN(at) AS at FROM audit WHERE code=? GROUP BY action", (campaign["code"],))}
    pdf_at = None
    if pdf_ready(r):
        row = db.execute("SELECT MIN(finished) FROM agent_steps WHERE report_id=? AND step='pdf' AND status='done'",
                         (r["id"],)).fetchone()
        pdf_at = row[0] or r["created"]
    started = r["started_at"] if r["status"] in ("assigned", "fixed", "confirmed") or r["reopened"] else None
    when = {
        "reported": events.get("submitted") or r["created"],
        "analyzed": events.get("analyzed"),
        "campaign_published": camp.get("campaign_published"),
        "resources_gathered": campaign["resources_met_at"] if campaign else None,
        "action_started": started,
        "ngo_matched": events.get("offered") or events.get("claimed"),
        "ngo_accepted": events.get("offer_accepted") or events.get("claimed"),
        "pdf_generated": pdf_at,
        "authority_submitted": events.get("authority_submitted"),
        "in_progress": started,
        "resolved": r["confirmed_at"] if r["status"] == "confirmed" else None,
    }
    out = [{"key": k, "at": when[k], "done": bool(when[k])} for k in STAGES[pathway_of(r)]]
    current = next((s for s in out if not s["done"]), None)
    if current and r["status"] not in ("rejected", "merged"):
        current["current"] = True
    return out


def resolution_needs_review(r, campaign=None):
    """Who confirms a fix. A person checks it when money was involved, the report was flagged
    at intake, drinking water is concerned, or the fix was recorded on an authority's behalf.
    Otherwise the organiser's or organisation's photo evidence resolves it, and the community
    can still reopen it at follow-up."""
    analysis = analysis_of(r)
    if (analysis.get("review") or {}).get("required", True):
        return True
    db = get_db()
    money = bool(r["estimate"]) or bool(db.execute(
        "SELECT 1 FROM campaigns WHERE report_id=? AND funding_target > 0", (r["id"],)).fetchone()) or bool(
        db.execute("SELECT 1 FROM pledges WHERE report_id=?", (r["id"],)).fetchone())
    water = r["kind"] == "quality" or r["category"] in ("contamination", "hand_pump")
    for_authority = pathway_of(r, analysis) == "government" and not (
        g.get("user") and r["authority_id"] and g.user["id"] == r["authority_id"])
    return money or water or for_authority


def can_organize(r, campaign, pathway, fallback):
    """A citizen can become the community organiser of a safe, citizen-suited case: the
    reporter, or anyone when nobody signed the report."""
    u = g.get("user")
    if not u or u["role"] != "citizen" or r["status"] != "reviewed" or campaign:
        return False
    if not (pathway == "citizen" or (pathway == "ngo" and fallback == "citizen")):
        return False
    return is_reporter(r) or not r["user_id"]


def can_submit_authority(r, pathway, fallback):
    """Recording a real submission to the authority: the reporter or staff (anyone signed in
    when nobody signed the report)."""
    u = g.get("user")
    if not u or r["status"] != "reviewed" or r["authority_id"]:
        return False
    if not (pathway == "government" or (pathway == "ngo" and fallback == "government")):
        return False
    return is_reporter(r) or is_staff() or (not r["user_id"] and u["role"] == "citizen")


def lifecycle(r, campaign=None):
    """(route steps, index of the current step) for the progress bar."""
    route = r["route"] or ("open" if r["status"] not in ("new", "analyzed") else "ngo")
    steps = LIFECYCLES[route]
    status = r["status"]
    if status in ("rejected", "merged"):
        return steps, -1
    key = status
    if route == "ngo" and status == "accepted" and campaign and campaign["status"] in ("approved", "live", "closed"):
        key = "campaign"
    if key not in steps:
        # Legacy or skipped steps: show the nearest step reached.
        key = {"matched": "reviewed", "accepted": "reviewed", "funding": "reviewed",
               "authority": "reviewed"}.get(key, "reviewed")
    index = steps.index(key)
    if status == "confirmed":
        index = len(steps)          # everything done
    return steps, index


# --------------------------------------------------------------- report
def category_from_form():
    cat = request.form.get("category", "")
    if cat in CATEGORIES:
        return cat
    kind = request.form.get("kind")
    if kind == "quality":
        return "contamination"
    if kind == "leak":
        return "water_leak"
    if cat:
        raise FormError(t("err.kind"))
    scores = ai.text_scores(request.form.get("description", ""))
    return max(scores, key=scores.get) if scores else "water_leak"


@bp.route("/report", methods=["GET", "POST"])
def report():
    if request.method == "GET":
        return render_template("report.html", form={}, categories=CATEGORIES,
                               chosen=request.args.get("category", ""))
    key = ("report", request.remote_addr)
    if limiter().blocked(key, 3600, 20):
        flash(t("err.too_many"), "bad")
        return render_template("report.html", form=request.form, categories=CATEGORIES, chosen=""), 429
    db = get_db()
    try:
        category = category_from_form()
        info = CATEGORIES[category]
        try:
            lat = number("latitude", *PAKISTAN["lat"], "lat", required=True)
            lng = number("longitude", *PAKISTAN["lng"], "lng", required=True)
        except FormError:
            raise FormError(t("err.location")) from None
        place = text("place", 80, t("err.place"), required=True)
        description = text("description", 500, t("err.description"))
        blob = read_photo("photo")
        ph, tds, turbidity, field_test = readings(required=False)
        has_reading = field_test != "none" or any(v is not None for v in (ph, tds, turbidity))
        kind = info["kind"]
        if category == "hand_pump" and has_reading:
            kind = "quality"
        values = dict(source_type=None, ph=None, tds=None, turbidity=None, field_test=None,
                      spread=None, blocked=None)
        nearby = open_nearby(category, lat, lng, DUPLICATE_METRES)
        if kind == "quality":
            source_type = request.form.get("source_type") or ("hand_pump" if category == "hand_pump" else "other")
            if source_type not in risk.SOURCE_TYPES:
                raise FormError(t("err.choice"))
            if not has_reading and not blob:
                raise FormError(t("err.need_reading"))
            level, reasons = risk.screen_water(ph, tds, turbidity, field_test)
            values.update(source_type=source_type, ph=ph, tds=tds, turbidity=turbidity, field_test=field_test)
        else:
            if not blob:
                raise FormError(t("err.photo_needed"))
            spread = number("spread", 1, 3, t("report.spread"), int) or 1
            blocked = int(request.form.get("blocked") == "1")
            if kind == "leak":
                level, reasons, _score = risk.score_leak(spread, blocked, len(nearby))
            else:
                level, reasons, _score = risk.score_issue(spread, blocked, len(nearby),
                                                          ai.hazards_in(description))
            values.update(spread=spread, blocked=blocked)
        photo, clues = {}, []
        ai_label = ai_conf = None
        if blob:
            photo = save_photo(blob, lat, lng)
            clues = photo["clues"]
            for other in db.execute("SELECT code, photo_hash FROM reports WHERE photo_hash IS NOT NULL"):
                if vision.hash_gap(photo["hash"], other["photo_hash"]) <= vision.SAME_PHOTO_GAP:
                    clues.append(f"Looks like the same photo as report {other['code']}.")
            if kind == "leak":
                ai_label, ai_conf = vision.detect_water(current_app.config["UPLOADS"] / photo["name"])
        dup_of = nearby[0][1]["id"] if nearby else None
        if nearby:
            clues.append(f"Possible duplicate: report {nearby[0][1]['code']} is {nearby[0][0]:.0f} m away.")
    except FormError as err:
        flash(str(err), "bad")
        return render_template("report.html", form=request.form, categories=CATEGORIES, chosen=""), 400

    code = unique_code("AG-", "reports")
    user_id = g.user["id"] if g.get("user") else None
    anonymous = int(bool(user_id) and request.form.get("anonymous") == "1")
    cur = db.execute(
        """INSERT INTO reports(code, created, kind, category, lat, lng, place, description, source_type,
             photo, photo_pub, photo_hash, faces, clues, ai_label, ai_conf, ph, tds, turbidity,
             field_test, spread, blocked, level, reasons, dup_of, user_id, anonymous)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (code, now(), kind, category, lat, lng, place, description, values["source_type"],
         photo.get("name"), photo.get("pub_name"), photo.get("hash"), photo.get("faces"),
         json.dumps(clues), ai_label, ai_conf, values["ph"], values["tds"], values["turbidity"],
         values["field_test"], values["spread"], values["blocked"], level,
         json.dumps(reasons), dup_of, user_id, anonymous))
    log("submitted", code, f"{category}, {level}")
    db.commit()
    limiter().add(key)
    agent.start("intake", report_id=cur.lastrowid)
    flash(t("ok.received", code=code), "good")
    return redirect(url_for("main.detail", code=code))


@bp.post("/api/suggest")
def api_suggest():
    """AI category suggestion while the citizen fills in the form (local engine, fast)."""
    key = ("suggest", request.remote_addr)
    if limiter().blocked(key, 3600, 120):
        return jsonify({"error": "too many"}), 429
    limiter().add(key)
    text_in = request.form.get("description", "")[:500]
    scores = {k: float(v) for k, v in ai.text_scores(text_in).items()}
    notes = []
    blob = read_photo("photo")
    if blob:
        try:
            with Image.open(io.BytesIO(blob), formats=("JPEG", "PNG", "WEBP")) as img:
                tmp = io.BytesIO()
                vision.to_rgb(img).save(tmp, "JPEG")
            tmp.seek(0)
            cues, boosts = ai.photo_cues(tmp)
            for k, v in boosts.items():
                scores[k] = scores.get(k, 0) + v
            notes = cues
        except Exception:  # a bad photo just means no photo cues
            pass
    if not scores:
        return jsonify({"category": None})
    best = max(scores, key=scores.get)
    confidence = round(min(0.9, 0.35 + 0.12 * scores[best]), 2)
    return jsonify({"category": best, "label": t("cat." + best), "confidence": confidence,
                    "text": t("report.ai_suggests", category=t("cat." + best), pct=f"{confidence:.0%}"),
                    "notes": notes[:2]})


@bp.get("/api/reports")
def api_reports():
    f, allowed = filters()
    out = []
    for r in visible_cases(f, allowed):
        lat, lng = spot(r)
        out.append({"code": r["code"], "kind": r["kind"], "category": r["category"],
                    "kind_text": t("cat." + r["category"]), "place": r["place"], "level": r["level"],
                    "level_text": t("level." + r["level"]), "status": r["status"],
                    "status_text": t("status." + r["status"]), "lat": lat, "lng": lng,
                    "url": url_for("main.detail", code=r["code"])})
    return jsonify(out)


@bp.get("/api/r/<code>/agent")
def api_agent(code):
    """Real workflow progress for the case page (polled while steps are running)."""
    r = get_report(code)
    priv = privileged(r)
    phases = []
    for phase, steps in agent.steps_for(get_db(), report_id=r["id"]):
        phases.append({"phase": phase, "steps": [
            {"step": s["step"], "status": s["status"], "label": t("agent." + s["step"]),
             "status_text": t("agent.s_" + s["status"]), "summary": s["summary"] if priv else None}
            for s in steps]})
    running = any(s["status"] in ("pending", "running") for p in phases for s in p["steps"])
    return jsonify({"status": r["status"], "running": running, "phases": phases})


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


# ---------------------------------------------------------- case page
@bp.get("/r/<code>")
def detail(code):
    from .social import comments_for, counts_for, my_reactions
    r = get_report(code)
    db = get_db()
    priv = privileged(r)
    followup_days = setting("followup_days")
    analysis = json.loads(r["analysis"]) if r["analysis"] else {}
    campaign = db.execute("SELECT * FROM campaigns WHERE report_id=? ORDER BY id DESC LIMIT 1",
                          (r["id"],)).fetchone()
    pathway = pathway_of(r, analysis)
    fallback = fallback_of(r, analysis)
    data = {
        "r": r, "priv": priv, "spot": spot(r), "reasons": show_reasons(r["reasons"]),
        "steps": [t(k) for k in risk.NEXT_STEPS.get(r["level"], [])] if r["kind"] == "quality" else [],
        "stages": stages(r, campaign), "pathway": pathway, "fallback": fallback,
        "causes": CAUSES, "analysis": analysis,
        "campaign": campaign, "categories": CATEGORIES, "AUTHORITIES": AUTHORITIES,
        "public_states": PUBLIC_STATUSES, "channels": AUTHORITY_CHANNELS, "today": date.today().isoformat(),
        "reporter": is_reporter(r),
    }
    if campaign:
        from .social import campaign_gap
        data["gap"] = campaign_gap(db.execute(
            "SELECT c.*, (SELECT COALESCE(SUM(amount),0) FROM donations d WHERE d.campaign_id=c.id) AS raised, "
            "(SELECT COUNT(*) FROM volunteer_signups s WHERE s.campaign_id=c.id AND s.status IN "
            "('applied','approved','attended')) AS volunteers FROM campaigns c WHERE c.id=?",
            (campaign["id"],)).fetchone())
    data["organizer_name"] = None
    if r["organizer_id"]:
        o = db.execute("SELECT display_name, username FROM users WHERE id=?", (r["organizer_id"],)).fetchone()
        data["organizer_name"] = o["display_name"] or o["username"]
    # The recommendation is public once the case is public; the reporter and staff see it at once.
    data["show_ai"] = bool(analysis.get("pathway")) and (priv or is_reporter(r) or r["status"] in PUBLIC_STATUSES)
    retest = json.loads(r["retest"]) if r["retest"] else None
    if retest:
        retest["reasons_text"] = [t(k, **p) for k, p in retest["reasons"]]
    data["retest"] = retest
    p = db.execute("SELECT COUNT(*) AS n, COALESCE(SUM(amount),0) AS total FROM pledges "
                   "WHERE report_id=?", (r["id"],)).fetchone()
    data["pledges"] = {"n": p["n"], "total": p["total"]}
    opens = None
    if r["confirmed_at"]:
        opens = datetime.fromisoformat(r["confirmed_at"]) + timedelta(days=followup_days)
    votes = {v["verdict"]: v["n"] for v in db.execute(
        "SELECT verdict, COUNT(*) AS n FROM followups WHERE report_id=? AND round=? GROUP BY verdict",
        (r["id"], r["reopened"]))}
    data["followup"] = {"opens": opens.isoformat(timespec="seconds") if opens else None,
                        "open": bool(r["status"] == "confirmed" and opens and datetime.now() >= opens),
                        "working": votes.get("working", 0), "returned": votes.get("returned", 0)}
    shown = PUBLIC_ACTIONS if not priv else tuple(ACTIONS)
    data["timeline"] = db.execute(
        f"SELECT * FROM audit WHERE code=? AND action IN ({','.join('?' * len(shown))}) ORDER BY id",
        (r["code"], *shown)).fetchall()
    data["ACTIONS"], data["PUBLIC_ACTIONS"] = ACTIONS, PUBLIC_ACTIONS
    data["merged_into"] = None
    if r["merged_into"]:
        data["merged_into"] = db.execute("SELECT code FROM reports WHERE id=?",
                                         (r["merged_into"],)).fetchone()["code"]
    data["agent"] = agent.steps_for(db, report_id=r["id"])
    data["agent_running"] = any(s["status"] in ("pending", "running") for _, ss in data["agent"] for s in ss)
    # The Preview / Download buttons sit under the most recent completed PDF step.
    done_pdf = [s["id"] for _, ss in data["agent"] for s in ss if s["step"] == "pdf" and s["status"] == "done"]
    data["pdf_step_id"] = done_pdf[-1] if done_pdf else None
    data["offers"] = db.execute("SELECT o.*, u.org FROM offers o JOIN users u ON u.id=o.ngo_id "
                                "WHERE o.report_id=? ORDER BY o.id", (r["id"],)).fetchall() if priv else []
    data["my_offer"] = offered_to_me(r)
    data["updates"] = db.execute(
        "SELECT up.*, COALESCE(u.org, u.display_name, u.username) AS org FROM updates up JOIN users u ON u.id=up.author_id WHERE up.report_id=? "
        "OR (up.campaign_id IS NOT NULL AND up.campaign_id=?) ORDER BY up.id DESC",
        (r["id"], campaign["id"] if campaign else -1)).fetchall()
    if priv:
        data["clues"] = json.loads(r["clues"])
        data["card"] = vision.model_card()
        data["model_ready"] = vision.model_ready()
        data["blur_ready"] = vision.face_blur_available()
        data["candidates"] = open_nearby(r["category"], r["lat"], r["lng"], MERGE_SEARCH_METRES,
                                         exclude=r["id"]) if r["status"] in ("new", "analyzed") else []
    role = g.user["role"] if g.user else None
    act = acting_for(r)
    waiting_ngo = r["status"] == "reviewed" and pathway == "ngo"
    data["can"] = {
        "review": role == "reviewer" and r["status"] in ("new", "analyzed"),
        "claim": is_verified_ngo() and r["status"] == "reviewed" and pathway != "government",
        "claim_blocked": role == "ngo" and not is_verified_ngo() and r["status"] == "reviewed",
        "organize": can_organize(r, campaign, pathway, fallback),
        "organize_signin": not g.user and r["status"] == "reviewed" and not campaign and (
            pathway == "citizen" or (waiting_ngo and fallback == "citizen")),
        "submit_authority": can_submit_authority(r, pathway, fallback),
        "start": r["status"] in ("accepted", "funding", "authority") and act and not (
            pathway == "citizen" and (not campaign or campaign["status"] not in ("live", "closed"))),
        "fix": r["status"] == "assigned" and act,
        "fix_direct": r["status"] == "assigned" and act and not resolution_needs_review(r, campaign),
        "recheck": role == "reviewer" and r["status"] == "fixed",
        "vote": data["followup"]["open"],
        "pdf": pdf_ready(r) and can_get_pdf(r),
        "pledge": r["status"] == "assigned" and bool(r["ngo_id"]) and not campaign,
    }
    data["counts"] = counts_for("report", [r["id"]]).get(r["id"], {})
    data["mine"] = my_reactions("report", [r["id"]]).get(r["id"], set())
    data["comments"] = comments_for("report", r["id"]) if r["status"] in PUBLIC_STATUSES else []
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
    """Simulated pledge on a claimed case that has no campaign (the original flow)."""
    r = get_report(code)
    key = ("pledge", request.remote_addr)
    has_campaign = get_db().execute("SELECT 1 FROM campaigns WHERE report_id=?", (r["id"],)).fetchone()
    if r["status"] != "assigned" or not r["ngo_id"] or has_campaign:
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
def home_for(user):
    return {"admin": "main.admin", "reviewer": "main.work", "authority": "main.work",
            "ngo": "main.ngo_portal"}.get(user["role"], "main.home")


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
            start_session(user)
            log("signin", actor=user["username"])
            db.commit()
            nxt = request.args.get("next", "")
            if nxt.startswith("/") and not nxt.startswith("//"):
                return redirect(nxt)
            return redirect(url_for(home_for(user)))
        for k in keys:
            limiter().add(k)
        log("signin_failed", detail=name, actor="public")
        db.commit()
        flash(t("err.signin"), "bad")
    return render_template("login.html")


def start_session(user):
    lang = session.get("lang")
    session.clear()
    if lang:
        session["lang"] = lang
    session.permanent = True
    session["uid"] = user["id"]
    session["acct"] = account_key(user)


@bp.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        db = get_db()
        key = ("signup", request.remote_addr)
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        display = request.form.get("display_name", "").strip()[:60]
        city = request.form.get("city", "").strip()[:60]
        problem = None
        if limiter().blocked(key, 3600, 10):
            problem = t("err.too_many")
        elif not USERNAME.match(username):
            problem = t("err.username")
        elif len(password) < 10:
            problem = t("err.password")
        elif not display:
            problem = t("err.display_name")
        elif db.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            problem = t("err.username_taken")
        if problem:
            flash(problem, "bad")
            return render_template("signup.html", form=request.form), 400
        cur = db.execute("INSERT INTO users(username, pw, role, display_name, city, created) "
                         "VALUES(?,?,?,?,?,?)",
                         (username, generate_password_hash(password), "citizen", display, city or None, now()))
        log("signup", detail=username, actor=username)
        db.commit()
        limiter().add(key)
        start_session(db.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone())
        flash(t("ok.signup", name=display), "good")
        nxt = request.args.get("next", "")
        return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("main.home"))
    return render_template("signup.html", form={})


@bp.post("/logout")
def logout():
    lang = session.get("lang")
    session.clear()
    if lang:
        session["lang"] = lang
    return redirect(url_for("main.home"))


@bp.get("/work")
@need("reviewer", "ngo", "authority")
def work():
    if g.user["role"] == "ngo":
        return redirect(url_for("main.ngo_portal"))
    q = get_db().execute
    if g.user["role"] == "reviewer":
        groups = [
            ("New reports to review", q("SELECT * FROM reports WHERE status IN ('new','analyzed') "
                                        "ORDER BY CASE level WHEN 'high' THEN 0 ELSE 1 END, created").fetchall()),
            ("Resolutions to verify", q("SELECT * FROM reports WHERE status='fixed' ORDER BY fixed_at").fetchall()),
            ("Government-route cases to follow up",
             q("SELECT * FROM reports WHERE route='gov' AND status IN ('authority','assigned') "
               "ORDER BY created").fetchall()),
        ]
        campaigns = q("SELECT c.*, u.org FROM campaigns c JOIN users u ON u.id=c.ngo_id "
                      "WHERE c.status='submitted' ORDER BY c.submitted_at").fetchall()
    else:
        groups = [("Cases assigned to your office",
                   q("SELECT * FROM reports WHERE authority_id=? ORDER BY CASE status WHEN 'authority' THEN 0 "
                     "WHEN 'assigned' THEN 1 WHEN 'fixed' THEN 2 ELSE 3 END, created",
                     (g.user["id"],)).fetchall())]
        campaigns = []
    return render_template("work.html", groups=groups, campaigns=campaigns)


# ------------------------------------------------------- case workflow
@bp.post("/r/<code>/review")
@need("reviewer")
def review(code):
    r = get_report(code)
    if request.form.get("decision") == "reject":
        move(r, ("new", "analyzed"), "rejected", request.form.get("note", "").strip()[:300], status="rejected")
        flash(f"{r['code']} rejected and kept off the public map.", "good")
        return redirect(url_for("main.work"))
    category = request.form.get("category") or r["category"]
    if category not in CATEGORIES:
        flash("Choose a valid category.", "bad")
        return redirect(url_for("main.detail", code=r["code"]))
    kind = r["kind"]
    cause = request.form.get("cause") if kind == "leak" else None
    if kind == "leak" and cause not in CAUSES:
        flash("Choose the cause before approving.", "bad")
        return redirect(url_for("main.detail", code=r["code"]))
    route = request.form.get("route") or "open"
    if route not in ("ngo", "gov", "open", "citizen"):
        flash("Choose a route.", "bad")
        return redirect(url_for("main.detail", code=r["code"]))
    pathway = {"ngo": "ngo", "gov": "government", "open": "ngo", "citizen": "citizen"}[route]
    if route == "citizen":
        route = "open"                     # NGOs may still help; the community organiser leads
    authority = request.form.get("authority_name", "").strip()[:160] or None
    public = int(request.form.get("photo_public") == "1" and bool(r["photo"]))
    move(r, ("new", "analyzed"), "approved", f"{category}, {pathway}-led, route {route}" + (f", {cause}" if cause else ""),
         status="reviewed", cause=cause, photo_public=public, category=category, route=route, pathway=pathway,
         authority_name=authority if route == "gov" else None)
    if pathway == "citizen":
        flash("Approved as citizen-led. The reporter can now launch a community campaign.", "good")
    elif route == "ngo":
        agent.start("match", report_id=r["id"])
        flash("Approved. The agent is ranking verified NGOs and will offer the case to the best match.", "good")
    elif route == "gov":
        agent.start("authority", report_id=r["id"])
        flash("Approved as government-led. No public fundraiser is created. If the authority has no AquaGuard "
              "account, record the real submission on the case.", "good")
    else:
        flash("Approved. It is now public and open for any verified NGO to claim.", "good")
    return redirect(url_for("main.detail", code=r["code"]))


@bp.post("/r/<code>/merge")
@need("reviewer")
def merge(code):
    r = get_report(code)
    target_code = request.form.get("target", "").strip().upper()
    target = get_db().execute("SELECT * FROM reports WHERE code=?", (target_code,)).fetchone()
    if (not target or target["id"] == r["id"] or target["category"] != r["category"]
            or target["status"] not in OPEN):
        flash("Choose an open case of the same category to merge into.", "bad")
        return redirect(url_for("main.detail", code=r["code"]))
    db = get_db()
    done = db.execute("UPDATE reports SET status='merged', merged_into=? WHERE id=? AND status IN ('new','analyzed')",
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
    """Claim a case that is open to all verified NGOs (no offer needed)."""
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
         ngo_id=g.user["id"], estimate=estimate, plan=plan, claimed_at=now(), started_at=now())
    flash("Case claimed. Your plan, estimate and payment channel are now public.", "good")
    return redirect(url_for("main.detail", code=r["code"]))


def acting_for(r):
    """Who may move this case forward: its NGO, authority account or citizen organiser; or,
    for an authority with no account, an admin or the person who submitted the case to it."""
    if responsible(r):
        return True
    u = g.get("user")
    if not u or r["route"] != "gov" or r["authority_id"]:
        return False
    return u["role"] == "admin" or bool(r["authority_submitted_by"] and r["authority_submitted_by"] == u["id"])


@bp.post("/r/<code>/authority")
def authority_submission(code):
    """Record a real submission of the case to a government authority (portal, helpline, letter).
    AquaGuard cannot submit to offices without an account, so a person does it and records it."""
    r = get_report(code)
    analysis = analysis_of(r)
    if not can_submit_authority(r, pathway_of(r, analysis), fallback_of(r, analysis)):
        abort(403)
    try:
        channel = request.form.get("channel", "")
        if channel not in AUTHORITY_CHANNELS:
            raise FormError("Choose how you submitted the case.")
        ref = text("reference", 80, "Enter the complaint or reference number (up to 80 characters).", required=True)
        if len(ref) < 3:
            raise FormError("Enter the complaint or reference number you were given.")
        name = text("authority_name", 160, "Enter the authority's name.", required=True)
        when = request.form.get("submitted_on", "").strip() or date.today().isoformat()
        try:
            if date.fromisoformat(when) > date.today():
                raise ValueError
        except ValueError:
            raise FormError("The submission date must be today or earlier.") from None
        if request.form.get("confirm") != "1":
            raise FormError("Confirm that you really submitted the case.")
    except FormError as err:
        flash(str(err), "bad")
        return redirect(url_for("main.detail", code=r["code"]) + "#authority")
    move(r, "reviewed", "authority_submitted",
         f"Submitted to {name} via {channel} on {when}, reference {ref} (recorded by {g.user['username']})",
         status="authority", pathway="government", route="gov", authority_name=name, authority_channel=channel,
         authority_ref=ref, authority_submitted_at=when, authority_submitted_by=g.user["id"])
    flash("Submission recorded. Record progress here when the authority starts work.", "good")
    return redirect(url_for("main.detail", code=r["code"]))


@bp.post("/r/<code>/start")
@need("ngo", "authority", "admin", "citizen")
def start_work(code):
    r = get_report(code)
    if not acting_for(r):
        abort(403)
    note = request.form.get("note", "").strip()[:300]
    move(r, ("accepted", "funding", "authority"), "work_started", note, status="assigned", started_at=now())
    flash("Marked as in progress.", "good")
    return redirect(back_to(url_for("main.detail", code=r["code"])))


@bp.post("/r/<code>/fix")
@need("ngo", "authority", "admin", "citizen")
def fix(code):
    r = get_report(code)
    if not acting_for(r):
        abort(403)
    if r["status"] != "assigned":
        abort(409, "This case is not waiting for a fix.")
    try:
        spent = number("spent", 0, 100_000_000, "Spending", int, required=g.user["role"] == "ngo") or 0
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
    by = "" if responsible(r) else f" Recorded by {g.user['username']} for {r['authority_name']}."
    db = get_db()
    campaign = db.execute("SELECT * FROM campaigns WHERE report_id=? ORDER BY id DESC LIMIT 1", (r["id"],)).fetchone()
    detail = f"Spent Rs {spent:,}. " + " ".join(up["clues"]) + by
    if resolution_needs_review(r, campaign):
        move(r, "assigned", "fixed", detail, status="fixed",
             spent=spent, retest=retest, proof=up["name"], proof_pub=up["pub_name"], fixed_at=now())
        flash("Resolution submitted. A reviewer will verify it independently.", "good")
        return redirect(url_for("main.detail", code=r["code"]))
    # Routine, no money, not flagged: the responsible party's photo evidence resolves it.
    note = ("Resolved with an after photo by the " + ("community organiser" if g.user["role"] == "citizen" else
            "responsible organisation") + ". Routine case with no money involved, so no central verification; "
            "the community can reopen it at follow-up.")
    move(r, "assigned", "fixed", detail, status="confirmed", spent=spent, retest=retest, proof=up["name"],
         proof_pub=up["pub_name"], fixed_at=now(), confirmed_at=now(), recheck_note=note)
    log("confirmed", r["code"], note)
    for c in db.execute("SELECT id, code FROM campaigns WHERE report_id=? AND status='live'", (r["id"],)).fetchall():
        db.execute("UPDATE campaigns SET status='closed', closed_at=? WHERE id=?", (now(), c["id"]))
        log("campaign_closed", c["code"], "Problem resolved")
    db.commit()
    flash("Resolved. Thank you! The community can reopen it if the problem comes back.", "good")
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
        db = get_db()
        for c in db.execute("SELECT id, code FROM campaigns WHERE report_id=? AND status='live'", (r["id"],)):
            db.execute("UPDATE campaigns SET status='closed', closed_at=? WHERE id=?", (now(), c["id"]))
            log("campaign_closed", c["code"], "Resolution verified")
        db.commit()
        flash("Resolution verified. Community follow-up opens after the set period.", "good")
    else:
        move(r, "fixed", "sent_back", note, status="assigned", recheck_note=note)
        flash("Sent back with your note.", "good")
    return redirect(url_for("main.detail", code=r["code"]))


from . import portal, social  # noqa: E402,F401  (register their routes on bp)
