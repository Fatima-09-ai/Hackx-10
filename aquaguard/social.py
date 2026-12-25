"""Public social pages: the impact feed, campaigns, simulated donations, volunteering,
reactions and comments, profiles and My Impact."""
import json
import re
import secrets
import sqlite3
from datetime import date, datetime

from flask import abort, current_app, flash, g, jsonify, redirect, render_template, request, url_for

from . import vision
from .categories import CATEGORIES, CITIES, GROUP_ICONS, GROUPS, VOLUNTEER_ROLES, categories_in, group_of
from .db import get_db, now
from .security import is_staff, limiter, log
from .views import (PAKISTAN, PUBLIC_STATUSES, FormError, LEVELS, bp, back_to, filters, number,
                    t, visible_cases, wants_json)

DONATION_CHOICES = (100, 500, 1000)
DONATION_MIN, DONATION_MAX = 100, 1_000_000
PAGE = 10
ACTIVE_SIGNUP = ("applied", "approved", "attended")
CAMPAIGN_PUBLIC = ("live", "closed")


# ------------------------------------------------------------- helpers
def need_login():
    """Redirect (or 401 for fetch calls) when nobody is signed in."""
    if g.get("user"):
        return None
    if request.method == "GET":
        nxt = request.path
    else:
        ref = request.referrer or ""
        nxt = "/" + ref[len(request.host_url):] if ref.startswith(request.host_url) else "/"
    target = url_for("main.login", next=nxt)
    if wants_json():
        return jsonify({"login": target}), 401
    flash(t("err.login_needed"), "bad")
    return redirect(target)


def parse_near(raw):
    try:
        lat, lng = (float(x) for x in (raw or "").split(","))
    except ValueError:
        return None
    if PAKISTAN["lat"][0] <= lat <= PAKISTAN["lat"][1] and PAKISTAN["lng"][0] <= lng <= PAKISTAN["lng"][1]:
        return lat, lng
    return None


def user_near():
    """Location for 'Nearby': ?near=lat,lng from the browser, else the user's city."""
    near = parse_near(request.args.get("near"))
    if near:
        return near, "device"
    u = g.get("user")
    if u and u["city"]:
        for name, (lat, lng, _r) in CITIES.items():
            if name.lower() == u["city"].strip().lower():
                return (lat, lng), name
    return None, None


def counts_for(target, ids):
    """{id: {"like", "save", "support", "comments", "shares"}} for these posts."""
    ids = list(ids)
    out = {i: {"like": 0, "save": 0, "support": 0, "comments": 0, "shares": 0} for i in ids}
    if not ids:
        return out
    marks = ",".join("?" * len(ids))
    db = get_db()
    for row in db.execute(f"SELECT target_id, kind, COUNT(*) AS n FROM reactions WHERE target=? "
                          f"AND target_id IN ({marks}) GROUP BY target_id, kind", (target, *ids)):
        out[row["target_id"]][row["kind"]] = row["n"]
    for row in db.execute(f"SELECT target_id, COUNT(*) AS n FROM comments WHERE target=? AND hidden=0 "
                          f"AND target_id IN ({marks}) GROUP BY target_id", (target, *ids)):
        out[row["target_id"]]["comments"] = row["n"]
    for row in db.execute(f"SELECT target_id, n FROM shares WHERE target=? AND target_id IN ({marks})",
                          (target, *ids)):
        out[row["target_id"]]["shares"] = row["n"]
    return out


def my_reactions(target, ids):
    ids = list(ids)
    out = {i: set() for i in ids}
    if not ids or not g.get("user"):
        return out
    for row in get_db().execute(
            f"SELECT target_id, kind FROM reactions WHERE user_id=? AND target=? "
            f"AND target_id IN ({','.join('?' * len(ids))})", (g.user["id"], target, *ids)):
        out[row["target_id"]].add(row["kind"])
    return out


def comments_for(target, tid):
    return get_db().execute(
        "SELECT c.*, u.display_name, u.username, u.org, u.role FROM comments c JOIN users u ON u.id=c.user_id "
        "WHERE c.target=? AND c.target_id=? AND (c.hidden=0 OR ?) ORDER BY c.id",
        (target, tid, int(is_staff()))).fetchall()


CAMPAIGN_SQL = """
SELECT c.*, COALESCE(u.org, u.display_name, u.username) AS org, u.role AS organizer_role,
       u.username AS org_username, u.verified_at, u.payment_info, u.reg_no, u.authority,
       p.city AS org_city, p.demo AS org_demo, p.tagline,
       (SELECT COALESCE(SUM(amount),0) FROM donations d WHERE d.campaign_id=c.id) AS raised,
       (SELECT COUNT(DISTINCT user_id) FROM donations d WHERE d.campaign_id=c.id) AS donors,
       (SELECT COUNT(*) FROM volunteer_signups s WHERE s.campaign_id=c.id
          AND s.status IN ('applied','approved','attended')) AS volunteers
FROM campaigns c JOIN users u ON u.id=c.ngo_id LEFT JOIN org_profiles p ON p.user_id=u.id
"""

REPORT_SQL = """
SELECT r.*, u.display_name AS reporter_name, u.username AS reporter_username, n.org AS ngo_org
FROM reports r LEFT JOIN users u ON u.id=r.user_id LEFT JOIN users n ON n.id=r.ngo_id
"""


def get_campaign(code, public_only=False):
    c = get_db().execute(CAMPAIGN_SQL + " WHERE c.code=?", (code.strip().upper(),)).fetchone()
    if c is None:
        abort(404)
    if c["status"] not in CAMPAIGN_PUBLIC:
        mine = g.get("user") and g.user["id"] == c["ngo_id"]
        if public_only or not (mine or is_staff()):
            abort(404)
    return c


def pct(part, whole):
    return min(100, round(100 * part / whole)) if whole else 0


def pledged_supplies(campaign_id):
    """{item: quantity pledged or received} for a campaign."""
    return {row["item"]: row["n"] for row in get_db().execute(
        "SELECT item, SUM(qty) AS n FROM supply_pledges WHERE campaign_id=? AND status IN ('pledged','received') "
        "GROUP BY item", (campaign_id,))}


def campaign_gap(c):
    """Required minus available for volunteers, supplies and money. c needs raised and volunteers."""
    from .resources import gap
    return gap(json.loads(c["supplies"] or "[]"), pledged_supplies(c["id"]), c["volunteer_target"],
               c["volunteers"], c["funding_target"], c["raised"])


def check_resources(campaign_id):
    """Record the moment a live campaign first has everything it asked for (a timeline stage)."""
    db = get_db()
    c = db.execute(CAMPAIGN_SQL + " WHERE c.id=?", (campaign_id,)).fetchone()
    if not c or c["status"] != "live" or c["resources_met_at"]:
        return
    if not (json.loads(c["supplies"] or "[]") or c["volunteer_target"] or c["funding_target"]):
        return
    if campaign_gap(c)["complete"]:
        db.execute("UPDATE campaigns SET resources_met_at=? WHERE id=? AND resources_met_at IS NULL", (now(), c["id"]))
        code = c["code"]
        if c["report_id"]:
            code = db.execute("SELECT code FROM reports WHERE id=?", (c["report_id"],)).fetchone()["code"]
        log("resources_gathered", code, f"Campaign {c['code']}: volunteers, supplies and funding targets met",
            actor="AquaGuard AI")
        db.commit()


def donations_allowed(c):
    """Money only goes to verified organisations; citizen organisers ask for time and supplies."""
    return bool(c["funding_target"]) and c["organizer_kind"] != "citizen" and bool(c["verified_at"])


def campaign_card(c):
    photos = json.loads(c["photos"] or "[]")
    supplies = json.loads(c["supplies"] or "[]")
    return {"type": "campaign", "id": c["id"], "row": c, "photos": photos,
            "group": group_of(c["category"]), "when": c["published_at"] or c["created"],
            "fund_pct": pct(c["raised"], c["funding_target"]),
            "vol_pct": pct(c["volunteers"], c["volunteer_target"]),
            "supplies": supplies, "donate": donations_allowed(c), "citizen": c["organizer_kind"] == "citizen"}


def report_card(r):
    return {"type": "report", "id": r["id"], "row": r, "group": group_of(r["category"]),
            "when": r["created"], "reporter": (None if r["anonymous"] or not r["user_id"]
                                               else r["reporter_name"] or r["reporter_username"])}


def decorate(cards):
    """Attach reaction counts and the viewer's own reactions."""
    for target in ("campaign", "report"):
        ids = [c["id"] for c in cards if c["type"] == target]
        counts, mine = counts_for(target, ids), my_reactions(target, ids)
        for c in cards:
            if c["type"] == target:
                c["counts"], c["mine"] = counts[c["id"]], mine[c["id"]]
    return cards


def feed_items(group=None, near=None):
    db = get_db()
    cats = categories_in(group) if group else None
    sql, params = CAMPAIGN_SQL + " WHERE c.status IN ('live','closed')", []
    if cats:
        sql += f" AND c.category IN ({','.join('?' * len(cats))})"
        params += list(cats)
    cards = [campaign_card(c) for c in db.execute(sql, params)]
    sql = REPORT_SQL + f" WHERE r.status IN ({','.join('?' * len(PUBLIC_STATUSES))})"
    params = list(PUBLIC_STATUSES)
    if cats:
        sql += f" AND r.category IN ({','.join('?' * len(cats))})"
        params += list(cats)
    cards += [report_card(r) for r in db.execute(sql, params)]
    for c in cards:
        row = c["row"]
        c["distance_km"] = (vision.distance_m(near[0], near[1], row["lat"], row["lng"]) / 1000) if near else None
    return cards


def hours_since(stamp):
    try:
        return max(0.0, (datetime.now() - datetime.fromisoformat(stamp)).total_seconds() / 3600)
    except (TypeError, ValueError):
        return 1e6


def for_you_score(c, followed, interests):
    row = c["row"]
    score = 1 / (1 + hours_since(c["when"]) / 72)
    if c["type"] == "campaign":
        score += 0.6 if row["status"] == "live" else 0.1
        if row["ngo_id"] in followed:
            score += 0.5
    else:
        score += {"high": 0.3, "medium": 0.15}.get(row["level"], 0)
        if row["status"] == "confirmed":
            score += 0.05
        if row["ngo_id"] and row["ngo_id"] in followed:
            score += 0.3
    if c["group"] in interests:
        score += 0.3
    if c["distance_km"] is not None and c["distance_km"] < 30:
        score += 0.3
    return score


def followed_ids():
    if not g.get("user"):
        return set()
    return {row["org_id"] for row in get_db().execute("SELECT org_id FROM follows WHERE user_id=?",
                                                      (g.user["id"],))}


def suggestions():
    db = get_db()
    followed = followed_ids()
    orgs = [o for o in db.execute(
        "SELECT u.id, u.org, p.city, p.tagline, p.demo FROM users u JOIN org_profiles p ON p.user_id=u.id "
        "WHERE u.role='ngo' AND u.verified_at IS NOT NULL ORDER BY p.rating DESC, u.id") if o["id"] not in followed][:3]
    urgent = db.execute("SELECT * FROM reports WHERE level='high' AND status IN "
                        "('reviewed','matched','accepted','funding','authority','assigned') "
                        "ORDER BY created DESC LIMIT 3").fetchall()
    volunteer = db.execute(CAMPAIGN_SQL + " WHERE c.status='live' AND c.volunteer_target > 0 "
                           "ORDER BY COALESCE(c.event_date, '9999') LIMIT 3").fetchall()
    return {"orgs": orgs, "urgent": urgent, "volunteer": volunteer}


# ---------------------------------------------------------------- feed
@bp.get("/")
def home():
    tab = request.args.get("tab", "foryou")
    if tab not in ("foryou", "nearby", "following"):
        tab = "foryou"
    group = request.args.get("cat", "")
    if group not in GROUPS:
        group = ""
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    near, near_label = user_near()
    cards = feed_items(group or None, near)
    followed = followed_ids()
    need_location = need_follow = False
    if tab == "nearby":
        if near:
            cards = sorted([c for c in cards if c["distance_km"] is not None and c["distance_km"] <= 300],
                           key=lambda c: c["distance_km"])
        else:
            need_location, cards = True, []
    elif tab == "following":
        if not followed:
            need_follow, cards = True, []
        else:
            cards = [c for c in cards if c["row"]["ngo_id"] in followed]
            cards.sort(key=lambda c: c["when"], reverse=True)
    else:
        interests = set(json.loads(g.user["interests"] or "[]")) if g.get("user") else set()
        cards.sort(key=lambda c: for_you_score(c, followed, interests), reverse=True)
    total = len(cards)
    cards = decorate(cards[(page - 1) * PAGE: page * PAGE])
    return render_template("feed.html", cards=cards, tab=tab, group=group, groups=GROUPS,
                           group_icons=GROUP_ICONS, page=page, more=total > page * PAGE,
                           near=near, near_label=near_label, need_location=need_location,
                           need_follow=need_follow, side=suggestions(), followed=followed)


# ------------------------------------------------------------- explore
@bp.get("/explore")
def explore():
    tab = request.args.get("tab", "")
    if tab not in ("", "nearby", "urgent", "fundraising", "volunteer", "resolved"):
        tab = ""
    view = "map" if request.args.get("view") == "map" else "list"
    f, allowed = filters()
    near, near_label = user_near()
    db = get_db()
    cases, campaigns = [], []
    if tab in ("", "nearby", "urgent", "resolved"):
        statuses = {"urgent": [s for s in allowed if s not in ("confirmed",)],
                    "resolved": ["confirmed"]}.get(tab, allowed)
        cases = visible_cases(f, tuple(statuses))
        if tab == "urgent":
            cases = [r for r in cases if r["level"] in ("high", "medium")]
    if tab in ("", "nearby", "fundraising", "volunteer", "resolved"):
        where = {"fundraising": "c.status='live' AND c.funding_target > 0",
                 "volunteer": "c.status='live' AND c.volunteer_target > 0",
                 "resolved": "c.status='closed'"}.get(tab, "c.status IN ('live','closed')")
        campaigns = db.execute(CAMPAIGN_SQL + " WHERE " + where + " ORDER BY c.published_at DESC").fetchall()
        if f["category"]:
            campaigns = [c for c in campaigns if c["category"] == f["category"]]
    if tab == "nearby" and near:
        def dist(row):
            return vision.distance_m(near[0], near[1], row["lat"], row["lng"])
        cases = sorted([r for r in cases if dist(r) <= 50_000], key=dist)
        campaigns = sorted([c for c in campaigns if dist(c) <= 50_000], key=dist)
    camp_cards = decorate([campaign_card(c) for c in campaigns])
    query = request.query_string.decode()
    api_args = "&".join(f"{k}={v}" for k, v in f.items() if v)
    return render_template("explore.html", tab=tab, view=view, f=f, allowed=allowed, levels=LEVELS,
                           cases=cases, camp_cards=camp_cards, categories=CATEGORIES, near=near,
                           near_label=near_label, query=query, api_args=api_args)


@bp.get("/api/campaigns")
def api_campaigns():
    out = []
    for c in get_db().execute(CAMPAIGN_SQL + " WHERE c.status IN ('live','closed')"):
        out.append({"code": c["code"], "headline": c["headline"], "org": c["org"], "place": c["place"],
                    "category": c["category"], "status": c["status"],
                    "lat": round(c["lat"], 3), "lng": round(c["lng"], 3),
                    "url": url_for("main.campaign", code=c["code"])})
    return jsonify(out)


# ------------------------------------------------------------ campaign
def roles_for(campaign_id):
    db = get_db()
    roles = []
    for role in db.execute("SELECT * FROM volunteer_roles WHERE campaign_id=? ORDER BY id", (campaign_id,)):
        taken = db.execute("SELECT COUNT(*) FROM volunteer_signups WHERE role_id=? AND status IN "
                           "('applied','approved','attended')", (role["id"],)).fetchone()[0]
        roles.append({"row": role, "taken": taken, "left": max(0, role["slots"] - taken)})
    return roles


def event_open(c):
    if c["status"] != "live":
        return False
    if c["event_date"]:
        try:
            return date.fromisoformat(c["event_date"]) >= date.today()
        except ValueError:
            return True
    return True


@bp.get("/c/<code>")
def campaign(code):
    c = get_campaign(code)
    db = get_db()
    tab = request.args.get("tab", "about")
    if tab not in ("about", "updates", "impact"):
        tab = "about"
    report = db.execute("SELECT * FROM reports WHERE id=?", (c["report_id"],)).fetchone() if c["report_id"] else None
    updates = db.execute("SELECT up.*, COALESCE(u.org, u.display_name, u.username) AS org FROM updates up JOIN users u ON u.id=up.author_id "
                         "WHERE up.campaign_id=? OR (up.report_id IS NOT NULL AND up.report_id=?) "
                         "ORDER BY up.id DESC", (c["id"], c["report_id"] or -1)).fetchall()
    mine = {"donated": 0, "signup": None}
    if g.get("user"):
        mine["donated"] = db.execute("SELECT COALESCE(SUM(amount),0) FROM donations WHERE campaign_id=? AND user_id=?",
                                     (c["id"], g.user["id"])).fetchone()[0]
        mine["signup"] = db.execute("SELECT s.*, r.role FROM volunteer_signups s JOIN volunteer_roles r "
                                    "ON r.id=s.role_id WHERE s.campaign_id=? AND s.user_id=?",
                                    (c["id"], g.user["id"])).fetchone()
    card = decorate([campaign_card(c)])[0]
    spent = db.execute("SELECT COALESCE(SUM(amount),0) FROM updates WHERE campaign_id=? AND kind='receipt'",
                       (c["id"],)).fetchone()[0]
    mine["supplies"] = db.execute("SELECT * FROM supply_pledges WHERE campaign_id=? AND user_id=? AND status!='cancelled' "
                                  "ORDER BY id", (c["id"], g.user["id"])).fetchall() if g.get("user") else []
    organiser = bool(g.get("user") and g.user["id"] == c["ngo_id"])
    pledges = db.execute("SELECT p.*, u.display_name, u.username FROM supply_pledges p JOIN users u ON u.id=p.user_id "
                         "WHERE p.campaign_id=? AND p.status!='cancelled' ORDER BY p.id", (c["id"],)).fetchall() \
        if organiser or is_staff() else []
    helpers = db.execute("SELECT s.*, r.role, u.display_name, u.username FROM volunteer_signups s "
                         "JOIN volunteer_roles r ON r.id=s.role_id JOIN users u ON u.id=s.user_id "
                         "WHERE s.campaign_id=? AND s.status IN ('applied','approved','attended') ORDER BY s.id",
                         (c["id"],)).fetchall() if organiser else []
    return render_template(
        "campaign.html", c=c, card=card, tab=tab, report=report, updates=updates, helpers=helpers,
        budget=json.loads(c["budget"] or "[]"), timeline=json.loads(c["timeline"] or "[]"),
        roles=roles_for(c["id"]), mine=mine, comments=comments_for("campaign", c["id"]),
        followed=followed_ids(), event_open=event_open(c), spent=spent, gap=campaign_gap(c),
        organiser=organiser, pledges=pledges,
        evidence=[u for u in updates if u["kind"] == "evidence" and u["photo_pub"]])


# ------------------------------------------------------------ supplies
@bp.post("/c/<code>/supplies")
def pledge_supplies(code):
    """Pledge supplies or equipment to a live campaign (stored; the organiser marks them received)."""
    blocked = need_login()
    if blocked:
        return blocked
    c = get_campaign(code, public_only=True)
    db = get_db()
    gap = campaign_gap(c)
    target = url_for("main.campaign", code=c["code"]) + "#supplies"
    key = ("supplies", g.user["id"])
    try:
        if c["status"] != "live":
            raise FormError(t("err.supplies_closed"))
        if limiter().blocked(key, 3600, 30):
            raise FormError(t("err.too_many"))
        item = request.form.get("item", "")
        row = next((s for s in gap["supplies"] if s["item"] == item), None)
        if row is None:
            raise FormError(t("supplies.choose"))
        if row["missing"] <= 0:
            raise FormError(t("supplies.covered"))
        qty = number("qty", 1, row["missing"], t("supplies.qty"), int, True)
        note = request.form.get("note", "").strip()[:200] or None
    except FormError as err:
        flash(str(err), "bad")
        return redirect(target)
    db.execute("INSERT INTO supply_pledges(campaign_id, user_id, item, qty, note, created) VALUES(?,?,?,?,?,?)",
               (c["id"], g.user["id"], row["item"], qty, note, now()))
    log("supply_pledge", c["code"], f"{qty} x {row['item']}")
    db.commit()
    limiter().add(key)
    check_resources(c["id"])
    flash(t("ok.supplies", qty=qty, item=row["item"]), "good")
    return redirect(target)


@bp.post("/c/<code>/supplies/<int:pid>")
def supply_status(code, pid):
    """The organiser marks a pledge received; the person who pledged (or the organiser) cancels it."""
    blocked = need_login()
    if blocked:
        return blocked
    c = get_campaign(code)
    db = get_db()
    p = db.execute("SELECT * FROM supply_pledges WHERE id=? AND campaign_id=?", (pid, c["id"])).fetchone() or abort(404)
    action = request.form.get("action")
    organiser = g.user["id"] == c["ngo_id"]
    if action == "received" and organiser and p["status"] == "pledged":
        db.execute("UPDATE supply_pledges SET status='received' WHERE id=?", (pid,))
    elif action == "cancel" and (organiser or g.user["id"] == p["user_id"]) and p["status"] == "pledged":
        db.execute("UPDATE supply_pledges SET status='cancelled' WHERE id=?", (pid,))
    else:
        abort(403)
    db.commit()
    return redirect(url_for("main.campaign", code=c["code"]) + "#supplies")


@bp.get("/c/<code>/photo/<int:index>")
def campaign_photo(code, index):
    c = get_campaign(code)
    photos = json.loads(c["photos"] or "[]")
    if not 0 <= index < len(photos):
        abort(404)
    from flask import send_from_directory
    return send_from_directory(current_app.config["UPLOADS"], photos[index], mimetype="image/jpeg", max_age=3600)


@bp.get("/update/<int:uid>/photo")
def update_photo(uid):
    db = get_db()
    up = db.execute("SELECT * FROM updates WHERE id=?", (uid,)).fetchone()
    if not up or not up["photo_pub"]:
        abort(404)
    visible = False
    if up["campaign_id"]:
        c = db.execute("SELECT status, ngo_id FROM campaigns WHERE id=?", (up["campaign_id"],)).fetchone()
        visible = c["status"] in CAMPAIGN_PUBLIC or is_staff() or (g.get("user") and g.user["id"] == c["ngo_id"])
    elif up["report_id"]:
        r = db.execute("SELECT status FROM reports WHERE id=?", (up["report_id"],)).fetchone()
        visible = r["status"] in PUBLIC_STATUSES or is_staff()
    if not visible:
        abort(404)
    from flask import send_from_directory
    return send_from_directory(current_app.config["UPLOADS"], up["photo_pub"], mimetype="image/jpeg", max_age=3600)


# ----------------------------------------------------------- donations
@bp.route("/c/<code>/donate", methods=["GET", "POST"])
def donate(code):
    blocked = need_login()
    if blocked:
        return blocked
    c = get_campaign(code, public_only=True)
    db = get_db()
    if request.method == "GET":
        return render_template("donate.html", c=c, choices=DONATION_CHOICES, nonce=secrets.token_hex(16),
                               card=campaign_card(c))
    if c["status"] != "live" or not donations_allowed(c):
        flash(t("err.donations_closed"), "bad")
        return redirect(url_for("main.campaign", code=c["code"]))
    nonce = request.form.get("nonce", "")
    if not re.fullmatch(r"[0-9a-f]{32}", nonce):
        abort(400, "This form expired. Go back, reload the page and try again.")
    existing = db.execute("SELECT * FROM donations WHERE nonce=?", (nonce,)).fetchone()
    if existing:
        if existing["user_id"] != g.user["id"]:
            abort(400)
        return redirect(url_for("main.donation_thanks", code=c["code"], did=existing["id"]))
    key = ("donate", g.user["id"])
    try:
        if limiter().blocked(key, 3600, 30):
            raise FormError(t("err.too_many"))
        choice = request.form.get("amount", "")
        if choice == "custom":
            amount = number("custom", DONATION_MIN, DONATION_MAX, t("donate.amount"), int, True)
        elif choice.isdigit() and int(choice) in DONATION_CHOICES:
            amount = int(choice)
        else:
            raise FormError(t("donate.choose"))
        if request.form.get("confirm") != "1":
            raise FormError(t("donate.confirm_needed"))
    except FormError as err:
        flash(str(err), "bad")
        return render_template("donate.html", c=c, choices=DONATION_CHOICES, nonce=nonce,
                               card=campaign_card(c)), 400
    try:
        cur = db.execute("INSERT INTO donations(campaign_id, user_id, amount, nonce, created) VALUES(?,?,?,?,?)",
                         (c["id"], g.user["id"], amount, nonce, now()))
    except sqlite3.IntegrityError:          # the same form submitted twice at once
        db.rollback()
        existing = db.execute("SELECT id FROM donations WHERE nonce=?", (nonce,)).fetchone()
        return redirect(url_for("main.donation_thanks", code=c["code"], did=existing["id"]))
    log("donation", c["code"], f"Rs {amount} (simulated)")
    db.commit()
    limiter().add(key)
    check_resources(c["id"])
    return redirect(url_for("main.donation_thanks", code=c["code"], did=cur.lastrowid))


@bp.get("/c/<code>/thanks/<int:did>")
def donation_thanks(code, did):
    blocked = need_login()
    if blocked:
        return blocked
    c = get_campaign(code)
    d = get_db().execute("SELECT * FROM donations WHERE id=? AND campaign_id=? AND user_id=?",
                         (did, c["id"], g.user["id"])).fetchone() or abort(404)
    return render_template("thanks.html", c=c, d=d, card=campaign_card(c))


# --------------------------------------------------------- volunteering
@bp.route("/c/<code>/volunteer", methods=["GET", "POST"])
def volunteer(code):
    blocked = need_login()
    if blocked:
        return blocked
    c = get_campaign(code, public_only=True)
    db = get_db()
    existing = db.execute("SELECT s.*, r.role FROM volunteer_signups s JOIN volunteer_roles r ON r.id=s.role_id "
                          "WHERE s.campaign_id=? AND s.user_id=?", (c["id"], g.user["id"])).fetchone()
    roles = roles_for(c["id"])
    if request.method == "GET":
        return render_template("volunteer.html", c=c, roles=roles, existing=existing, open=event_open(c),
                               card=campaign_card(c), form={})
    try:
        if not event_open(c) or not roles:
            raise FormError(t("err.volunteer_closed"))
        if existing and existing["status"] not in ("cancelled",):
            raise FormError(t("err.volunteer_twice"))
        try:
            role_id = int(request.form.get("role", ""))
        except ValueError:
            raise FormError(t("volunteer.choose")) from None
        role = next((r["row"] for r in roles if r["row"]["id"] == role_id), None)
        if role is None:
            raise FormError(t("volunteer.choose"))
        qualification = request.form.get("qualification", "").strip()[:300]
        if role["qualified_only"] and len(qualification) < 10:
            raise FormError(t("err.qualification"))
        if request.form.get("safety") != "1":
            raise FormError(t("err.safety_ack"))
    except FormError as err:
        flash(str(err), "bad")
        return render_template("volunteer.html", c=c, roles=roles, existing=existing, open=event_open(c),
                               card=campaign_card(c), form=request.form), 400
    # Check the slot and register in one locked transaction, so a role cannot be overbooked.
    db.commit()
    db.execute("BEGIN IMMEDIATE")
    try:
        taken = db.execute("SELECT COUNT(*) FROM volunteer_signups WHERE role_id=? AND status IN "
                           "('applied','approved','attended')", (role["id"],)).fetchone()[0]
        if taken >= role["slots"]:
            db.rollback()
            flash(t("err.role_full"), "bad")
            return redirect(url_for("main.volunteer", code=c["code"]))
        if existing:
            db.execute("UPDATE volunteer_signups SET status='applied', role_id=?, qualification=?, created=?, "
                       "decided_at=NULL, hours=NULL WHERE id=?", (role["id"], qualification or None, now(), existing["id"]))
        else:
            db.execute("INSERT INTO volunteer_signups(campaign_id, role_id, user_id, qualification, created) "
                       "VALUES(?,?,?,?,?)", (c["id"], role["id"], g.user["id"], qualification or None, now()))
        log("volunteer_signup", c["code"], role["role"])
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        flash(t("err.volunteer_twice"), "bad")
        return redirect(url_for("main.volunteer", code=c["code"]))
    check_resources(c["id"])
    flash(t("ok.volunteer"), "good")
    return redirect(url_for("main.volunteer", code=c["code"]))


@bp.post("/c/<code>/volunteer/cancel")
def volunteer_cancel(code):
    blocked = need_login()
    if blocked:
        return blocked
    c = get_campaign(code, public_only=True)
    db = get_db()
    done = db.execute("UPDATE volunteer_signups SET status='cancelled', decided_at=? WHERE campaign_id=? "
                      "AND user_id=? AND status IN ('applied','approved')", (now(), c["id"], g.user["id"])).rowcount
    db.commit()
    flash(t("ok.volunteer_cancelled") if done else t("err.choice"), "good" if done else "bad")
    return redirect(url_for("main.volunteer", code=c["code"]))


# -------------------------------------------------- reactions & comments
def target_row(target, tid):
    db = get_db()
    if target == "campaign":
        row = db.execute("SELECT id, code, status FROM campaigns WHERE id=?", (tid,)).fetchone()
        if not row or row["status"] not in CAMPAIGN_PUBLIC:
            abort(404)
        return row, url_for("main.campaign", code=row["code"])
    if target == "report":
        row = db.execute("SELECT id, code, status FROM reports WHERE id=?", (tid,)).fetchone()
        if not row or row["status"] not in PUBLIC_STATUSES:
            abort(404)
        return row, url_for("main.detail", code=row["code"])
    abort(404)


@bp.post("/react/<target>/<int:tid>/<kind>")
def react(target, tid, kind):
    blocked = need_login()
    if blocked:
        return blocked
    if kind not in ("like", "save", "support") or (kind == "support" and target != "report"):
        abort(404)
    _row, page = target_row(target, tid)
    key = ("react", g.user["id"])
    if limiter().blocked(key, 3600, 300):
        abort(429)
    limiter().add(key)
    db = get_db()
    gone = db.execute("DELETE FROM reactions WHERE user_id=? AND target=? AND target_id=? AND kind=?",
                      (g.user["id"], target, tid, kind)).rowcount
    if not gone:
        db.execute("INSERT OR IGNORE INTO reactions(user_id, target, target_id, kind, created) VALUES(?,?,?,?,?)",
                   (g.user["id"], target, tid, kind, now()))
    db.commit()
    n = db.execute("SELECT COUNT(*) FROM reactions WHERE target=? AND target_id=? AND kind=?",
                   (target, tid, kind)).fetchone()[0]
    if wants_json():
        return jsonify({"active": not gone, "count": n})
    return redirect(back_to(page))


@bp.post("/share/<target>/<int:tid>")
def share(target, tid):
    _row, page = target_row(target, tid)
    key = ("share", request.remote_addr)
    db = get_db()
    if not limiter().blocked(key, 3600, 60):
        limiter().add(key)
        db.execute("INSERT INTO shares(target, target_id, n) VALUES(?,?,1) "
                   "ON CONFLICT(target, target_id) DO UPDATE SET n = n + 1", (target, tid))
        db.commit()
    n = db.execute("SELECT n FROM shares WHERE target=? AND target_id=?", (target, tid)).fetchone()
    if wants_json():
        return jsonify({"count": n["n"] if n else 0, "url": request.host_url.rstrip("/") + page})
    flash(t("ok.share", url=request.host_url.rstrip("/") + page), "good")
    return redirect(back_to(page))


@bp.post("/comment/<target>/<int:tid>")
def comment(target, tid):
    blocked = need_login()
    if blocked:
        return blocked
    _row, page = target_row(target, tid)
    body = request.form.get("body", "").strip()
    key = ("comment", g.user["id"])
    if not body or len(body) > 500:
        flash(t("err.comment"), "bad")
    elif limiter().blocked(key, 3600, 20):
        flash(t("err.too_many"), "bad")
    else:
        get_db().execute("INSERT INTO comments(user_id, target, target_id, body, created) VALUES(?,?,?,?,?)",
                         (g.user["id"], target, tid, body, now()))
        get_db().commit()
        limiter().add(key)
    return redirect(back_to(page) + "#comments")


@bp.post("/comment/<int:cid>/hide")
def hide_comment(cid):
    if not is_staff():
        abort(403)
    db = get_db()
    c = db.execute("SELECT * FROM comments WHERE id=?", (cid,)).fetchone() or abort(404)
    db.execute("UPDATE comments SET hidden = 1 - hidden WHERE id=?", (cid,))
    log("comment_hidden", detail=f"comment {cid} on {c['target']} {c['target_id']}")
    db.commit()
    return redirect(back_to(url_for("main.home")) + "#comments")


@bp.post("/follow/<int:org_id>")
def follow(org_id):
    blocked = need_login()
    if blocked:
        return blocked
    db = get_db()
    org = db.execute("SELECT id FROM users WHERE id=? AND role='ngo' AND verified_at IS NOT NULL",
                     (org_id,)).fetchone() or abort(404)
    gone = db.execute("DELETE FROM follows WHERE user_id=? AND org_id=?", (g.user["id"], org["id"])).rowcount
    if not gone:
        db.execute("INSERT INTO follows(user_id, org_id, created) VALUES(?,?,?)", (g.user["id"], org["id"], now()))
    db.commit()
    if wants_json():
        return jsonify({"active": not gone})
    return redirect(back_to(url_for("main.org_profile", uid=org["id"])))


# ------------------------------------------------------------ profiles
@bp.get("/org/<int:uid>")
def org_profile(uid):
    db = get_db()
    o = db.execute("SELECT u.*, p.city AS org_city, p.tagline, p.bio AS org_bio, p.expertise, p.areas, p.demo, "
                   "p.past_projects FROM users u LEFT JOIN org_profiles p ON p.user_id=u.id "
                   "WHERE u.id=? AND u.role='ngo' AND u.verified_at IS NOT NULL", (uid,)).fetchone() or abort(404)
    campaigns = decorate([campaign_card(c) for c in db.execute(
        CAMPAIGN_SQL + " WHERE c.ngo_id=? AND c.status IN ('live','closed') ORDER BY c.published_at DESC", (uid,))])
    stats = {
        "raised": db.execute("SELECT COALESCE(SUM(d.amount),0) FROM donations d JOIN campaigns c ON c.id=d.campaign_id "
                             "WHERE c.ngo_id=?", (uid,)).fetchone()[0],
        "volunteers": db.execute("SELECT COUNT(*) FROM volunteer_signups s JOIN campaigns c ON c.id=s.campaign_id "
                                 "WHERE c.ngo_id=? AND s.status IN ('approved','attended')", (uid,)).fetchone()[0],
        "resolved": db.execute("SELECT COUNT(*) FROM reports WHERE ngo_id=? AND status='confirmed'", (uid,)).fetchone()[0],
        "followers": db.execute("SELECT COUNT(*) FROM follows WHERE org_id=?", (uid,)).fetchone()[0],
    }
    return render_template("org.html", o=o, campaigns=campaigns, stats=stats, followed=followed_ids(),
                           expertise=json.loads(o["expertise"] or "[]"), areas=json.loads(o["areas"] or "[]"))


@bp.route("/profile", methods=["GET", "POST"])
def profile():
    u = g.get("user")
    if request.method == "POST":
        blocked = need_login()
        if blocked:
            return blocked
        display = request.form.get("display_name", "").strip()[:60]
        if not display:
            flash(t("err.display_name"), "bad")
            return redirect(url_for("main.profile"))
        interests = [x for x in request.form.getlist("interests") if x in GROUPS]
        get_db().execute("UPDATE users SET display_name=?, city=?, interests=?, skills=?, availability=? WHERE id=?",
                         (display, request.form.get("city", "").strip()[:60] or None, json.dumps(interests),
                          request.form.get("skills", "").strip()[:200] or None,
                          request.form.get("availability", "").strip()[:100] or None, u["id"]))
        get_db().commit()
        flash(t("ok.profile"), "good")
        return redirect(url_for("main.profile"))
    return render_template("profile.html", groups=GROUPS, cities=sorted(CITIES),
                           interests=set(json.loads(u["interests"] or "[]")) if u else set())


# ------------------------------------------------------------ my impact
def badges_for(stats):
    return [
        {"key": "water", "earned": stats["water_actions"] >= 1},
        {"key": "green", "earned": stats["green_actions"] >= 1},
        {"key": "helping", "earned": stats["attended"] >= 1 or stats["donation_count"] >= 3},
    ]


def recommended_roles(u):
    """Smart volunteer suggestions: interests, city, skills and how soon the event is."""
    db = get_db()
    interests = set(json.loads(u["interests"] or "[]"))
    home = CITIES.get((u["city"] or "").strip().title())
    skills = (u["skills"] or "").lower()
    taken = {row["campaign_id"] for row in db.execute("SELECT campaign_id FROM volunteer_signups WHERE user_id=?",
                                                       (u["id"],))}
    out = []
    for c in db.execute(CAMPAIGN_SQL + " WHERE c.status='live' AND c.volunteer_target > 0"):
        if c["id"] in taken or not event_open(c):
            continue
        score, why = 0, []
        if group_of(c["category"]) in interests:
            score += 2
            why.append("interest")
        if home and vision.distance_m(home[0], home[1], c["lat"], c["lng"]) <= 50_000:
            score += 2
            why.append("near")
        roles = [r["row"]["role"] for r in roles_for(c["id"]) if r["left"] > 0]
        if not roles:
            continue
        if skills and any(word in skills for role in roles for word in ROLE_SKILLS.get(role, ())):
            score += 1
            why.append("skills")
        if c["event_date"]:
            try:
                if (date.fromisoformat(c["event_date"]) - date.today()).days <= 30:
                    score += 1
                    why.append("soon")
            except ValueError:
                pass
        out.append({"c": c, "score": score, "why": why})
    out.sort(key=lambda x: -x["score"])
    return out[:3]


ROLE_SKILLS = {"documentation": ("photo", "video", "writing", "social"), "logistics": ("driving", "transport", "logistics"),
               "awareness": ("teaching", "speaking", "urdu", "sindhi"), "technical": ("plumb", "mechanic", "engineer"),
               "plantation": ("garden", "farming", "plant"), "cleanup": ("clean", "fit")}


@bp.get("/impact")
def impact():
    u = g.get("user")
    if not u:
        return render_template("impact.html", anonymous=True)
    db = get_db()
    reports = db.execute(REPORT_SQL + " WHERE r.user_id=? ORDER BY r.id DESC", (u["id"],)).fetchall()
    donations = db.execute("SELECT d.*, c.code, c.headline, c.category, COALESCE(u.org, u.display_name, u.username) AS org FROM donations d "
                           "JOIN campaigns c ON c.id=d.campaign_id JOIN users u ON u.id=c.ngo_id "
                           "WHERE d.user_id=? ORDER BY d.id DESC", (u["id"],)).fetchall()
    signups = db.execute("SELECT s.*, r.role, c.code, c.headline, c.event_date, c.event_start, c.event_end, c.place, "
                         "c.category FROM volunteer_signups s JOIN volunteer_roles r ON r.id=s.role_id "
                         "JOIN campaigns c ON c.id=s.campaign_id WHERE s.user_id=? ORDER BY c.event_date",
                         (u["id"],)).fetchall()
    today = date.today().isoformat()
    upcoming = [s for s in signups if s["status"] in ("applied", "approved") and (s["event_date"] or today) >= today]
    attended = [s for s in signups if s["status"] == "attended"]
    saved = decorate([campaign_card(c) for c in db.execute(
        CAMPAIGN_SQL + " WHERE c.id IN (SELECT target_id FROM reactions WHERE user_id=? AND target='campaign' "
        "AND kind='save') AND c.status IN ('live','closed')", (u["id"],))])
    saved_reports = db.execute("SELECT * FROM reports WHERE id IN (SELECT target_id FROM reactions WHERE user_id=? "
                               "AND target='report' AND kind='save')", (u["id"],)).fetchall()
    # Updates from campaigns I support, NGOs I follow, and my own reports.
    supported = {row[0] for row in db.execute(
        "SELECT campaign_id FROM donations WHERE user_id=? UNION SELECT campaign_id FROM volunteer_signups "
        "WHERE user_id=? UNION SELECT target_id FROM reactions WHERE user_id=? AND target='campaign' "
        "UNION SELECT c.id FROM campaigns c JOIN follows f ON f.org_id=c.ngo_id WHERE f.user_id=?",
        (u["id"], u["id"], u["id"], u["id"]))}
    feed = []
    if supported:
        for up in db.execute(f"SELECT up.*, c.code, c.headline, COALESCE(u.org, u.display_name, u.username) AS org FROM updates up JOIN campaigns c "
                             f"ON c.id=up.campaign_id JOIN users u ON u.id=up.author_id WHERE up.campaign_id IN "
                             f"({','.join('?' * len(supported))}) ORDER BY up.id DESC LIMIT 20", tuple(supported)):
            feed.append({"when": up["created"], "kind": "update", "row": up})
    codes = [r["code"] for r in reports]
    if codes:
        from .security import PUBLIC_ACTIONS
        for e in db.execute(f"SELECT * FROM audit WHERE code IN ({','.join('?' * len(codes))}) AND action IN "
                            f"({','.join('?' * len(PUBLIC_ACTIONS))}) ORDER BY id DESC LIMIT 20",
                            (*codes, *PUBLIC_ACTIONS)):
            feed.append({"when": e["at"], "kind": "case", "row": e})
    feed.sort(key=lambda x: x["when"], reverse=True)
    evidence = [r for r in reports if r["status"] == "confirmed" and r["proof_pub"]]
    stats = {
        "reports": len(reports), "donation_total": sum(d["amount"] for d in donations),
        "donation_count": len(donations), "hours": sum(s["hours"] or 0 for s in attended),
        "attended": len(attended),
        "water_actions": sum(1 for r in reports if group_of(r["category"]) == "water")
        + sum(1 for d in donations if group_of(d["category"]) == "water"),
        "green_actions": sum(1 for s in signups if group_of(s["category"]) in ("garbage", "environment")
                             and s["status"] in ACTIVE_SIGNUP)
        + sum(1 for d in donations if group_of(d["category"]) in ("garbage", "environment")),
    }
    db.execute("UPDATE users SET updates_seen=? WHERE id=?", (now(), u["id"]))
    db.commit()
    return render_template("impact.html", anonymous=False, reports=reports, donations=donations,
                           upcoming=upcoming, attended=attended, saved=saved, saved_reports=saved_reports,
                           feed=feed[:20], evidence=evidence, stats=stats, badges=badges_for(stats),
                           recommended=recommended_roles(u))


def unseen_updates(user):
    """True when something new happened to the user's reports or supported campaigns."""
    if not user or user["role"] != "citizen":
        return False
    seen = user["updates_seen"] or user["created"]
    db = get_db()
    row = db.execute(
        "SELECT 1 FROM updates up WHERE up.created > ? AND up.campaign_id IN ("
        "SELECT campaign_id FROM donations WHERE user_id=? UNION SELECT campaign_id FROM volunteer_signups "
        "WHERE user_id=?) LIMIT 1", (seen, user["id"], user["id"])).fetchone()
    if row:
        return True
    return bool(db.execute("SELECT 1 FROM audit a JOIN reports r ON r.code=a.code WHERE r.user_id=? AND a.at > ? "
                           "AND a.action IN ('approved','offer_accepted','work_started','fixed','confirmed',"
                           "'authority_assigned') LIMIT 1", (user["id"], seen)).fetchone())


@bp.get("/credits")
def credits():
    path = current_app.static_folder + "/demo/CREDITS.json"
    try:
        with open(path, encoding="utf-8") as fh:
            items = json.load(fh)
    except OSError:
        items = {}
    return render_template("credits.html", items=items, roles=VOLUNTEER_ROLES)
