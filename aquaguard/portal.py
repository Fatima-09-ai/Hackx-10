"""NGO portal, campaign approval, case PDFs and the admin dashboard (English only)."""
import json
import re
from datetime import date, timedelta

from flask import abort, current_app, flash, g, jsonify, redirect, render_template, request, send_from_directory, url_for
from werkzeug.security import generate_password_hash

from . import agent, pdfgen
from .categories import CAMPAIGN_CATEGORIES, CATEGORIES, VOLUNTEER_ROLES
from .db import ROLES, get_db, now, setting
from .security import ACTIONS, broken_at, is_staff, is_verified_ngo, log, need
from .social import CAMPAIGN_SQL, check_resources, pct, roles_for
from .views import (PAKISTAN, USERNAME, FormError, back_to, bp, can_get_pdf, get_report, move, number,
                    save_photo, text, unique_code)

BUDGET_LINES = 6
TIMELINE_LINES = 4
SUPPLY_LINES = 8
MAX_PHOTOS = 4
TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
# Volunteers may not run these as a campaign without a professional (safety-sensitive).
PROFESSIONAL_CATEGORIES = ("water_leak", "waterlogging", "drainage", "contamination", "sanitation")
SAFE_DEFAULT = ("Gloves and masks provided; closed shoes; under 16 only with a guardian; "
                "no handling of sharp, medical or chemical waste.")


def supplies_from_form():
    out = []
    for i in range(1, SUPPLY_LINES + 1):
        item = request.form.get(f"supply_item_{i}", "").strip()[:80]
        raw = request.form.get(f"supply_qty_{i}", "").strip()
        if not item and not raw:
            continue
        if not item:
            raise FormError(f"Supply line {i} needs a name.")
        qty = number(f"supply_qty_{i}", 1, 100_000, f"Quantity for {item}", int, required=True)
        have = number(f"supply_have_{i}", 0, 100_000, f"Already available for {item}", int) or 0
        unit = request.form.get(f"supply_unit_{i}", "").strip()[:20]
        out.append({"item": item, "qty": qty, "unit": unit, "have": min(have, qty)})
    return out


def campaign_risk(funding_target, roles, category, organizer_kind):
    """Why a campaign needs a reviewer before going public (empty: the organiser may publish)."""
    out = []
    if funding_target:
        out.append("It asks the public for money.")
    if any(r.get("qualified_only") or VOLUNTEER_ROLES.get(r.get("role"), {}).get("qualified_only") for r in roles):
        out.append("It includes technical or hazardous volunteer work.")
    if organizer_kind == "citizen" and category in PROFESSIONAL_CATEGORIES:
        out.append("This kind of problem needs professionals.")
    return out


# ---------------------------------------------------------------- forms
def budget_from_form():
    lines = []
    for i in range(1, BUDGET_LINES + 1):
        item = request.form.get(f"item_{i}", "").strip()[:80]
        raw = request.form.get(f"amount_{i}", "").strip()
        if not item and not raw:
            continue
        amount = number(f"amount_{i}", 0, 100_000_000, f"Budget line {i}", int, required=True)
        if not item:
            raise FormError(f"Budget line {i} needs a description.")
        lines.append({"item": item, "amount": amount})
    return lines


def timeline_from_form():
    out = []
    for i in range(1, TIMELINE_LINES + 1):
        when = request.form.get(f"when_{i}", "").strip()[:40]
        what = request.form.get(f"what_{i}", "").strip()[:120]
        if when or what:
            if not (when and what):
                raise FormError(f"Timeline step {i} needs both a date and a description.")
            out.append({"when": when, "what": what})
    return out


def event_from_form():
    event_date = request.form.get("event_date", "").strip() or None
    if event_date:
        try:
            date.fromisoformat(event_date)
        except ValueError:
            raise FormError("Event date must be a date.") from None
    times = {}
    for k in ("event_start", "event_end"):
        v = request.form.get(k, "").strip() or None
        if v and not TIME.match(v):
            raise FormError("Times must look like 09:00.")
        times[k] = v
    return {"event_date": event_date, **times,
            "eligibility": request.form.get("eligibility", "").strip()[:400] or None,
            "safety": request.form.get("safety", "").strip()[:400] or None}


def roles_from_form():
    roles = []
    for key, info in VOLUNTEER_ROLES.items():
        slots = number(f"slots_{key}", 0, 500, f"Volunteers for {key}", int) or 0
        if slots:
            roles.append({"role": key, "slots": slots, "qualified_only": int(info["qualified_only"])})
    return roles


def save_roles(db, campaign_id, roles):
    db.execute("DELETE FROM volunteer_roles WHERE campaign_id=? AND id NOT IN "
               "(SELECT role_id FROM volunteer_signups WHERE campaign_id=?)", (campaign_id, campaign_id))
    existing = {r["role"]: r for r in db.execute("SELECT * FROM volunteer_roles WHERE campaign_id=?", (campaign_id,))}
    for r in roles:
        if r["role"] in existing:
            db.execute("UPDATE volunteer_roles SET slots=? WHERE id=?", (r["slots"], existing[r["role"]]["id"]))
        else:
            db.execute("INSERT INTO volunteer_roles(campaign_id, role, slots, qualified_only) VALUES(?,?,?,?)",
                       (campaign_id, r["role"], r["slots"], r["qualified_only"]))


def own_campaign(code):
    c = get_db().execute(CAMPAIGN_SQL + " WHERE c.code=?", (code.strip().upper(),)).fetchone() or abort(404)
    if not (g.user and (g.user["id"] == c["ngo_id"] or is_staff())):
        abort(403)
    return c


def organiser_home(c):
    return url_for("main.ngo_portal") if c["organizer_kind"] != "citizen" else url_for("main.impact")


# ------------------------------------------------- citizen organisers
def problem_text(r):
    return (f"A citizen report of {CATEGORY_LABEL.get(r['category'], r['category'])} at {r['place']}"
            + (f": {r['description']}" if r["description"] else ".")
            + (f" {r['reporters']} people reported it." if r["reporters"] > 1 else ""))[:600]


@bp.route("/r/<code>/organize", methods=["GET", "POST"])
@need("citizen")
def organize(code):
    """The reporting citizen becomes the community organiser and launches a campaign, with the
    AI's resource estimate as the starting point. No money: only volunteers and supplies."""
    from .views import analysis_of, can_organize, fallback_of, pathway_of
    r = get_report(code)
    db = get_db()
    analysis = analysis_of(r)
    campaign = db.execute("SELECT 1 FROM campaigns WHERE report_id=?", (r["id"],)).fetchone()
    if not can_organize(r, campaign, pathway_of(r, analysis), fallback_of(r, analysis)):
        abort(403)
    est = analysis.get("resources") or {}
    first = date.today() + timedelta(days=3)
    saturday = first + timedelta(days=(5 - first.weekday()) % 7)
    ctx = dict(r=r, est=est, analysis=analysis, roles=VOLUNTEER_ROLES, supply_lines=SUPPLY_LINES,
               timeline_lines=TIMELINE_LINES, safe_default=SAFE_DEFAULT, default_date=saturday.isoformat())
    if request.method == "GET":
        return render_template("organize.html", form={}, **ctx)
    try:
        if request.form.get("confirm") != "1":
            raise FormError("Confirm that you will lead this safely and follow the safety rules.")
        plan = text("plan", 600, "Describe the action plan (up to 600 characters).", required=True)
        roles = roles_from_form()
        if any(x["qualified_only"] for x in roles):
            raise FormError("Technical or hazardous work needs a professional organisation, not a community campaign.")
        supplies = supplies_from_form()
        if not roles and not supplies:
            raise FormError("Ask for volunteers, supplies, or both.")
        event = event_from_form()
        if roles and not event["event_date"]:
            raise FormError("Volunteers need an event date.")
        if event["event_date"] and date.fromisoformat(event["event_date"]) < date.today():
            raise FormError("Choose an event date in the future.")
        timeline = timeline_from_form()
    except FormError as err:
        flash(str(err), "bad")
        return render_template("organize.html", form=request.form, **ctx), 400
    photos = [r["photo_pub"]] if r["photo_pub"] and r["photo_public"] else []
    code_c = unique_code("CMP-", "campaigns")
    cur = db.execute(
        """INSERT INTO campaigns(code, report_id, ngo_id, category, headline, caption, problem, plan, budget,
             funding_target, volunteer_target, timeline, place, lat, lng, event_date, event_start, event_end,
             eligibility, safety, photos, credit, status, created, organizer_kind, supplies)
           VALUES(?,?,?,?,?,?,?,?,'[]',0,?,?,?,?,?,?,?,?,?,?,?,?, 'draft', ?, 'citizen', ?)""",
        (code_c, r["id"], g.user["id"], r["category"], "Drafting...", "", problem_text(r), plan,
         sum(x["slots"] for x in roles), json.dumps(timeline), r["place"], round(r["lat"], 3), round(r["lng"], 3),
         event["event_date"], event["event_start"], event["event_end"], event["eligibility"],
         event["safety"] or SAFE_DEFAULT, json.dumps(photos), r["credit"], now(), json.dumps(supplies)))
    save_roles(db, cur.lastrowid, roles)
    move(r, "reviewed", "organizer_joined", f"{g.user['display_name'] or g.user['username']} leads a community campaign",
         status="accepted", organizer_id=g.user["id"], pathway="citizen", claimed_at=now())
    log("campaign_created", code_c, f"Community campaign for {r['code']}")
    db.commit()
    agent.start("campaign", campaign_id=cur.lastrowid)
    flash("You are the community organiser. The AI drafted your campaign post: preview it, edit it, then publish.",
          "good")
    return redirect(url_for("main.campaign_edit", code=code_c))


# ------------------------------------------------------------ NGO portal
@bp.get("/ngo")
@need("ngo")
def ngo_portal():
    db = get_db()
    me = g.user["id"]
    profile = db.execute("SELECT * FROM org_profiles WHERE user_id=?", (me,)).fetchone()
    offers = db.execute("SELECT o.*, r.code, r.category, r.place, r.level, r.created AS reported, r.pdf "
                        "FROM offers o JOIN reports r ON r.id=o.report_id WHERE o.ngo_id=? AND o.status='offered' "
                        "ORDER BY o.score DESC", (me,)).fetchall()
    cases = db.execute("SELECT * FROM reports WHERE ngo_id=? ORDER BY CASE status WHEN 'accepted' THEN 0 "
                       "WHEN 'funding' THEN 1 WHEN 'assigned' THEN 2 WHEN 'fixed' THEN 3 ELSE 4 END, created DESC",
                       (me,)).fetchall()
    campaigns = db.execute(CAMPAIGN_SQL + " WHERE c.ngo_id=? ORDER BY CASE c.status WHEN 'draft' THEN 0 "
                           "WHEN 'approved' THEN 1 WHEN 'submitted' THEN 2 WHEN 'live' THEN 3 ELSE 4 END, c.id DESC",
                           (me,)).fetchall()
    signups = db.execute("SELECT s.*, r.role, r.qualified_only, c.code, c.headline, c.event_date, c.event_start, "
                         "c.event_end, u.display_name, u.username FROM volunteer_signups s "
                         "JOIN volunteer_roles r ON r.id=s.role_id JOIN campaigns c ON c.id=s.campaign_id "
                         "JOIN users u ON u.id=s.user_id WHERE c.ngo_id=? AND s.status IN ('applied','approved','attended') "
                         "ORDER BY s.status, c.event_date, s.id", (me,)).fetchall()
    donations = db.execute("SELECT d.amount, d.created, c.code, c.headline FROM donations d JOIN campaigns c "
                           "ON c.id=d.campaign_id WHERE c.ngo_id=? ORDER BY d.id DESC LIMIT 12", (me,)).fetchall()
    return render_template("ngo.html", profile=profile, offers=offers, cases=cases, campaigns=campaigns,
                           signups=signups, donations=donations, verified=is_verified_ngo(), pct=pct,
                           categories=CATEGORIES, expertise=json.loads(profile["expertise"]) if profile else [])


@bp.post("/ngo/profile")
@need("ngo")
def ngo_profile_save():
    db = get_db()
    try:
        capacity = number("capacity", 0, 100, "Capacity", int, True)
    except FormError as err:
        flash(str(err), "bad")
        return redirect(url_for("main.ngo_portal"))
    available = int(request.form.get("available") == "1")
    if db.execute("SELECT 1 FROM org_profiles WHERE user_id=?", (g.user["id"],)).fetchone():
        db.execute("UPDATE org_profiles SET capacity=?, available=? WHERE user_id=?",
                   (capacity, available, g.user["id"]))
    else:
        db.execute("INSERT INTO org_profiles(user_id, capacity, available) VALUES(?,?,?)",
                   (g.user["id"], capacity, available))
    db.commit()
    flash("Availability saved. It is used when the agent matches new cases.", "good")
    return redirect(url_for("main.ngo_portal"))


def my_offer(oid):
    o = get_db().execute("SELECT * FROM offers WHERE id=? AND ngo_id=?", (oid, g.user["id"])).fetchone()
    if o is None:
        abort(404)
    return o


@bp.get("/ngo/offer/<int:oid>")
@need("ngo")
def offer_page(oid):
    o = my_offer(oid)
    r = get_db().execute("SELECT * FROM reports WHERE id=?", (o["report_id"],)).fetchone()
    return render_template("ngo_offer.html", **offer_ctx(o, r), form={})


def offer_ctx(o, r):
    analysis = json.loads(r["analysis"] or "{}")
    return dict(o=o, r=r, analysis=analysis, est=analysis.get("resources") or {},
                explanation=json.loads(o["explanation"]), roles=VOLUNTEER_ROLES, budget_lines=BUDGET_LINES,
                timeline_lines=TIMELINE_LINES, supply_lines=SUPPLY_LINES)


@bp.post("/ngo/offer/<int:oid>/decline")
@need("ngo")
def offer_decline(oid):
    o = my_offer(oid)
    db = get_db()
    note = request.form.get("note", "").strip()[:300]
    done = db.execute("UPDATE offers SET status='declined', note=?, responded_at=? WHERE id=? AND status='offered'",
                      (note or None, now(), o["id"])).rowcount
    if not done:
        abort(409, "This offer has already been answered.")
    r = db.execute("SELECT * FROM reports WHERE id=?", (o["report_id"],)).fetchone()
    log("offer_declined", r["code"], note)
    db.commit()
    agent.start("reoffer", report_id=r["id"])
    flash(f"Declined. The agent is offering {r['code']} to the next eligible NGO.", "good")
    return redirect(url_for("main.ngo_portal"))


@bp.post("/ngo/offer/<int:oid>/accept")
@need("ngo")
def offer_accept(oid):
    o = my_offer(oid)
    db = get_db()
    r = db.execute("SELECT * FROM reports WHERE id=?", (o["report_id"],)).fetchone()
    try:
        if not is_verified_ngo():
            raise FormError("Your NGO must be verified to accept cases.")
        if request.form.get("confirm") != "1":
            raise FormError("Confirm that you have checked the report and the problem is real.")
        plan = text("plan", 600, "Describe your action plan (up to 600 characters).", required=True)
        budget = budget_from_form()
        total = sum(b["amount"] for b in budget)
        target = number("funding_target", 0, 100_000_000, "Funding target", int) or 0
        if target > total:
            raise FormError("The funding target cannot be more than the budget total.")
        if target and not budget:
            raise FormError("Add budget lines to explain the funding target.")
        roles = roles_from_form()
        supplies = supplies_from_form()
        event = event_from_form()
        if roles and not event["event_date"]:
            raise FormError("Volunteers need an event date.")
        timeline = timeline_from_form()
    except FormError as err:
        flash(str(err), "bad")
        return render_template("ngo_offer.html", **offer_ctx(o, r), form=request.form), 400
    done = db.execute("UPDATE offers SET status='accepted', responded_at=? WHERE id=? AND status='offered'",
                      (now(), o["id"])).rowcount
    if not done:
        abort(409, "This offer has already been answered.")
    needs_campaign = bool(target or roles or supplies)
    move(r, "matched", "offer_accepted", f"{g.user['org']}: budget Rs {total:,}, target Rs {target:,}, "
         f"{sum(x['slots'] for x in roles)} volunteers, {len(supplies)} supply item(s) confirmed",
         status="accepted" if needs_campaign else "assigned", ngo_id=g.user["id"], plan=plan,
         estimate=total or None, claimed_at=now(), **({} if needs_campaign else {"started_at": now()}))
    if not needs_campaign:
        flash("Case accepted. No fundraiser or volunteers needed, so it is marked as in progress.", "good")
        return redirect(url_for("main.detail", code=r["code"]))
    photos = [r["photo_pub"]] if r["photo_pub"] and r["photo_public"] else []
    code = unique_code("CMP-", "campaigns")
    problem = (f"A reviewer-checked report of {CATEGORY_LABEL.get(r['category'], r['category'])} at {r['place']}"
               + (f": {r['description']}" if r["description"] else ".")
               + (f" {r['reporters']} people reported it." if r["reporters"] > 1 else ""))
    cur = db.execute(
        """INSERT INTO campaigns(code, report_id, ngo_id, category, headline, caption, problem, plan, budget,
             funding_target, volunteer_target, timeline, place, lat, lng, event_date, event_start, event_end,
             eligibility, safety, photos, credit, status, created, supplies)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'draft', ?, ?)""",
        (code, r["id"], g.user["id"], r["category"], "Drafting...", "", problem[:600], plan, json.dumps(budget),
         target, sum(x["slots"] for x in roles), json.dumps(timeline), r["place"], round(r["lat"], 3),
         round(r["lng"], 3), event["event_date"], event["event_start"], event["event_end"], event["eligibility"],
         event["safety"], json.dumps(photos), r["credit"], now(), json.dumps(supplies)))
    save_roles(db, cur.lastrowid, roles)
    log("campaign_created", code, f"for {r['code']}")
    db.commit()
    agent.start("campaign", campaign_id=cur.lastrowid)
    flash("Case accepted. The agent is drafting your campaign; review and edit it, then submit it for approval.",
          "good")
    return redirect(url_for("main.campaign_edit", code=code))


CATEGORY_LABEL = {
    "water_leak": "water leakage", "hand_pump": "a broken hand pump", "contamination": "suspected water contamination",
    "waterlogging": "waterlogging", "garbage": "garbage accumulation", "drainage": "blocked drainage",
    "sanitation": "poor sanitation", "cleanup": "a community cleanup need",
    "plantation": "a tree plantation need", "welfare": "a community welfare need",
}


# -------------------------------------------------------- campaign editor
@bp.route("/ngo/campaign/new", methods=["GET", "POST"])
@need("ngo")
def campaign_new():
    if not is_verified_ngo():
        flash("Your NGO must be verified before it can create campaigns.", "bad")
        return redirect(url_for("main.ngo_portal"))
    form_ctx = dict(roles=VOLUNTEER_ROLES, categories=CAMPAIGN_CATEGORIES, budget_lines=BUDGET_LINES,
                    timeline_lines=TIMELINE_LINES)
    if request.method == "GET":
        return render_template("campaign_new.html", form={}, **form_ctx)
    db = get_db()
    try:
        category = request.form.get("category", "")
        if category not in CAMPAIGN_CATEGORIES:
            raise FormError("Choose a category.")
        place = text("place", 80, "Enter the place (up to 80 characters).", required=True)
        try:
            lat = number("latitude", *PAKISTAN["lat"], "lat", required=True)
            lng = number("longitude", *PAKISTAN["lng"], "lng", required=True)
        except FormError:
            raise FormError("Pick the location on the map.") from None
        problem = text("problem", 600, "Describe the problem (up to 600 characters).", required=True)
        plan = text("plan", 600, "Describe your action plan (up to 600 characters).", required=True)
        budget = budget_from_form()
        total = sum(b["amount"] for b in budget)
        target = number("funding_target", 0, 100_000_000, "Funding target", int) or 0
        if target > total:
            raise FormError("The funding target cannot be more than the budget total.")
        roles = roles_from_form()
        if not target and not roles:
            raise FormError("A campaign needs a funding target, volunteers, or both.")
        event = event_from_form()
        if roles and not event["event_date"]:
            raise FormError("Volunteers need an event date.")
        timeline = timeline_from_form()
        files = [f for f in request.files.getlist("photos") if f and f.filename][:MAX_PHOTOS]
        if not files:
            raise FormError("Add at least one photo of the place or problem.")
        photos = [save_photo(f.read(), lat, lng)["pub_name"] for f in files]
    except FormError as err:
        flash(str(err), "bad")
        return render_template("campaign_new.html", form=request.form, **form_ctx), 400
    code = unique_code("CMP-", "campaigns")
    cur = db.execute(
        """INSERT INTO campaigns(code, ngo_id, category, headline, caption, problem, plan, budget, funding_target,
             volunteer_target, timeline, place, lat, lng, event_date, event_start, event_end, eligibility, safety,
             photos, status, created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'draft', ?)""",
        (code, g.user["id"], category, "Drafting...", "", problem, plan, json.dumps(budget), target,
         sum(x["slots"] for x in roles), json.dumps(timeline), place, round(lat, 3), round(lng, 3),
         event["event_date"], event["event_start"], event["event_end"], event["eligibility"], event["safety"],
         json.dumps(photos), now()))
    save_roles(db, cur.lastrowid, roles)
    log("campaign_created", code, "NGO's own campaign")
    db.commit()
    agent.start("campaign", campaign_id=cur.lastrowid)
    flash("Campaign created. The agent is drafting the headline and caption.", "good")
    return redirect(url_for("main.campaign_edit", code=code))


@bp.route("/ngo/campaign/<code>/edit", methods=["GET", "POST"])
@need("ngo", "citizen")
def campaign_edit(code):
    c = own_campaign(code)
    if c["ngo_id"] != g.user["id"]:
        abort(403)
    db = get_db()
    citizen = c["organizer_kind"] == "citizen"
    ctx = dict(roles_templates=VOLUNTEER_ROLES, budget_lines=BUDGET_LINES, timeline_lines=TIMELINE_LINES,
               supply_lines=SUPPLY_LINES, citizen=citizen, home=organiser_home(c))

    def render(form=None, status=200):
        fresh = own_campaign(code)
        steps = agent.steps_for(db, campaign_id=fresh["id"])
        current = roles_for(fresh["id"])
        risk = campaign_risk(fresh["funding_target"], [dict(r["row"]) for r in current], fresh["category"],
                             fresh["organizer_kind"])
        return render_template("campaign_edit.html", c=fresh, budget=json.loads(fresh["budget"]),
                               timeline=json.loads(fresh["timeline"]), photos=json.loads(fresh["photos"]),
                               supplies=json.loads(fresh["supplies"] or "[]"),
                               current_roles={r["row"]["role"]: r for r in current}, risk=risk,
                               draft=json.loads(fresh["ai_draft"] or "{}"), steps=steps,
                               running=any(s["status"] in ("pending", "running") for _, ss in steps for s in ss),
                               form=form or {}, **ctx), status

    if request.method == "GET":
        return render()
    if c["status"] != "draft":
        abort(409, "Only drafts can be edited. Ask a reviewer to send it back for changes.")
    action = request.form.get("action", "save")
    if action == "regenerate":
        agent.start("campaign", campaign_id=c["id"])
        flash("The agent is redrafting the headline and caption.", "good")
        return redirect(url_for("main.campaign_edit", code=c["code"]))
    try:
        headline = text("headline", 80, "Write a headline of up to 80 characters.", required=True)
        caption = text("caption", 600, "Write a caption of up to 600 characters.", required=True)
        plan = text("plan", 600, "Describe the plan (up to 600 characters).", required=True)
        if citizen:                       # money only goes through verified organisations
            budget, target = [], 0
        else:
            budget = budget_from_form()
            total = sum(b["amount"] for b in budget)
            target = number("funding_target", 0, 100_000_000, "Funding target", int) or 0
            if target > total:
                raise FormError("The funding target cannot be more than the budget total.")
        roles = roles_from_form()
        if citizen and any(x["qualified_only"] for x in roles):
            raise FormError("Technical or hazardous work needs a professional organisation, not a community campaign.")
        supplies = supplies_from_form()
        event = event_from_form()
        if roles and not event["event_date"]:
            raise FormError("Volunteers need an event date.")
        timeline = timeline_from_form()
        photos = json.loads(c["photos"])
        remove = set(request.form.getlist("remove_photo"))
        photos = [p for i, p in enumerate(photos) if str(i) not in remove]
        for f in [f for f in request.files.getlist("photos") if f and f.filename]:
            if len(photos) >= MAX_PHOTOS:
                break
            photos.append(save_photo(f.read(), c["lat"], c["lng"])["pub_name"])
        risk = campaign_risk(target, roles, c["category"], c["organizer_kind"])
        if action in ("submit", "publish"):
            if not photos:
                raise FormError("Add at least one photo before publishing.")
            if not target and not roles and not supplies:
                raise FormError("A campaign needs a funding target, volunteers, supplies, or a mix.")
            if action == "publish" and risk:
                raise FormError("This campaign needs a reviewer first: " + " ".join(risk))
    except FormError as err:
        flash(str(err), "bad")
        return render(request.form, 400)
    db.execute("UPDATE campaigns SET headline=?, caption=?, plan=?, budget=?, funding_target=?, volunteer_target=?, "
               "timeline=?, event_date=?, event_start=?, event_end=?, eligibility=?, safety=?, photos=?, supplies=? "
               "WHERE id=?",
               (headline, caption, plan, json.dumps(budget), target, sum(x["slots"] for x in roles),
                json.dumps(timeline), event["event_date"], event["event_start"], event["event_end"],
                event["eligibility"], event["safety"], json.dumps(photos), json.dumps(supplies), c["id"]))
    save_roles(db, c["id"], roles)
    if action == "submit":
        db.execute("UPDATE campaigns SET status='submitted', submitted_at=?, review_note=NULL WHERE id=? "
                   "AND status='draft'", (now(), c["id"]))
        log("campaign_submitted", c["code"], headline)
        flash("Approved by you and submitted. A reviewer or admin checks it before it can be published.", "good")
    elif action == "publish":
        # Routine and low-risk (no money, no hazardous work): the organiser publishes it directly.
        publish(db, c, "Published by the organiser: no money and no hazardous work, so no central approval needed")
        db.commit()
        flash("Published to the public feed. Volunteers and supplies update as people respond.", "good")
        return redirect(url_for("main.campaign", code=c["code"]))
    else:
        flash("Draft saved.", "good")
    db.commit()
    return redirect(url_for("main.campaign_edit", code=c["code"]))


def publish(db, c, note, from_status="draft"):
    fresh = db.execute("SELECT * FROM campaigns WHERE id=?", (c["id"],)).fetchone()
    if not db.execute("UPDATE campaigns SET status='live', published_at=? WHERE id=? AND status=?",
                      (now(), c["id"], from_status)).rowcount:
        abort(409, "This campaign cannot be published from its current status.")
    if fresh["report_id"]:
        db.execute("UPDATE reports SET status='funding' WHERE id=? AND status='accepted'", (fresh["report_id"],))
    log("campaign_published", fresh["code"], f"{fresh['headline']}. {note}")


@bp.get("/api/c/<code>/agent")
def api_campaign_agent(code):
    c = own_campaign(code)
    steps = agent.steps_for(get_db(), campaign_id=c["id"])
    out = [{"step": s["step"], "status": s["status"], "summary": s["summary"]} for _, ss in steps for s in ss]
    return jsonify({"running": any(s["status"] in ("pending", "running") for s in out), "steps": out,
                    "headline": c["headline"], "caption": c["caption"]})


@bp.post("/ngo/campaign/<code>/publish")
@need("ngo", "citizen")
def campaign_publish(code):
    c = own_campaign(code)
    if c["ngo_id"] != g.user["id"]:
        abort(403)
    db = get_db()
    if c["status"] != "approved":
        abort(409, "Only approved campaigns can be published.")
    publish(db, c, f"Approved by {c['approved_by']}", from_status="approved")
    db.commit()
    flash("Published to the public feed. Funding and volunteer progress update as people respond.", "good")
    return redirect(url_for("main.campaign", code=c["code"]))


@bp.post("/ngo/campaign/<code>/close")
@need("ngo", "citizen")
def campaign_close(code):
    c = own_campaign(code)
    if c["ngo_id"] != g.user["id"]:
        abort(403)
    db = get_db()
    if db.execute("UPDATE campaigns SET status='closed', closed_at=? WHERE id=? AND status='live'",
                  (now(), c["id"])).rowcount:
        log("campaign_closed", c["code"], "Closed by the organiser")
        db.commit()
        flash("Campaign closed. Donations and registrations are no longer accepted.", "good")
    return redirect(organiser_home(c))


@bp.post("/ngo/campaign/<code>/update")
@need("ngo", "citizen")
def campaign_update(code):
    c = own_campaign(code)
    if c["ngo_id"] != g.user["id"]:
        abort(403)
    return post_update(campaign=c)


@bp.post("/r/<code>/update")
@need("ngo", "authority")
def case_update(code):
    r = get_report(code)
    if g.user["id"] not in (r["ngo_id"], r["authority_id"]):
        abort(403)
    return post_update(report=r)


def post_update(campaign=None, report=None):
    db = get_db()
    target = url_for("main.campaign", code=campaign["code"], tab="updates") if campaign else \
        url_for("main.detail", code=report["code"])
    try:
        kind = request.form.get("kind", "update")
        if kind not in ("update", "receipt", "evidence"):
            raise FormError("Choose the kind of update.")
        body = text("body", 600, "Write the update (up to 600 characters).", required=True)
        amount = number("amount", 0, 100_000_000, "Amount", int) if kind == "receipt" else None
        file = request.files.get("photo")
        photo = save_photo(file.read(), (campaign or report)["lat"], (campaign or report)["lng"]) \
            if file and file.filename else None
        if kind in ("receipt", "evidence") and not photo:
            raise FormError("Receipts and resolution evidence need a photo.")
    except FormError as err:
        flash(str(err), "bad")
        return redirect(target)
    db.execute("INSERT INTO updates(campaign_id, report_id, author_id, kind, body, photo, photo_pub, amount, created) "
               "VALUES(?,?,?,?,?,?,?,?,?)",
               (campaign["id"] if campaign else None, report["id"] if report else None, g.user["id"], kind, body,
                photo["name"] if photo else None, photo["pub_name"] if photo else None, amount, now()))
    log("update_posted", (campaign or report)["code"], f"{kind}: {body[:80]}")
    db.commit()
    flash("Update posted. Supporters see it in My Impact.", "good")
    return redirect(target)


@bp.post("/ngo/signup/<int:sid>")
@need("ngo", "citizen")
def signup_decision(sid):
    db = get_db()
    s = db.execute("SELECT s.*, c.ngo_id, c.code, c.event_start, c.event_end FROM volunteer_signups s "
                   "JOIN campaigns c ON c.id=s.campaign_id WHERE s.id=?", (sid,)).fetchone() or abort(404)
    if s["ngo_id"] != g.user["id"]:
        abort(403)
    action = request.form.get("action")
    allowed = {"approve": ("applied",), "decline": ("applied", "approved"),
               "attended": ("approved",), "no_show": ("approved",)}
    if action not in allowed or s["status"] not in allowed[action]:
        abort(409, "That change is not possible for this registration.")
    hours = None
    if action == "attended":
        try:
            hours = number("hours", 0, 24, "Hours", float)
        except FormError as err:
            flash(str(err), "bad")
            return redirect(back_to(url_for("main.ngo_portal") + "#volunteers"))
        if hours is None and s["event_start"] and s["event_end"]:
            h1, m1 = map(int, s["event_start"].split(":"))
            h2, m2 = map(int, s["event_end"].split(":"))
            hours = max(0, (h2 * 60 + m2 - h1 * 60 - m1) / 60)
    status = {"approve": "approved", "decline": "declined", "attended": "attended", "no_show": "no_show"}[action]
    db.execute("UPDATE volunteer_signups SET status=?, hours=?, decided_at=? WHERE id=?", (status, hours, now(), sid))
    log("volunteer_decision", s["code"], f"registration {sid}: {status}")
    db.commit()
    check_resources(s["campaign_id"])
    return redirect(back_to(url_for("main.ngo_portal") + "#volunteers"))


# -------------------------------------------------- staff campaign review
@bp.post("/campaign/<code>/review")
@need("reviewer", "admin")
def campaign_review(code):
    c = own_campaign(code)
    db = get_db()
    decision = request.form.get("decision")
    note = request.form.get("note", "").strip()[:400] or None
    new = {"approve": "approved", "changes": "draft", "reject": "rejected"}.get(decision)
    if not new:
        abort(400)
    if decision != "approve" and not note:
        flash("Write a note explaining what must change.", "bad")
        return redirect(request.referrer or url_for("main.admin", tab="campaigns"))
    if not db.execute("UPDATE campaigns SET status=?, review_note=?, approved_at=?, approved_by=? "
                      "WHERE id=? AND status='submitted'",
                      (new, note, now() if new == "approved" else None,
                       g.user["username"] if new == "approved" else None, c["id"])).rowcount:
        abort(409, "This campaign is not waiting for approval.")
    log({"approve": "campaign_approved", "changes": "campaign_changes", "reject": "campaign_rejected"}[decision],
        c["code"], note or c["headline"])
    db.commit()
    flash({"approve": "Campaign approved. The NGO can now publish it.",
           "changes": "Sent back to the NGO with your note.", "reject": "Campaign rejected."}[decision], "good")
    return redirect(request.referrer or url_for("main.admin", tab="campaigns"))


# ------------------------------------------------------------------ PDFs
@bp.get("/pdf/<code>")
def case_pdf(code):
    """The case PDF: inline for Preview, or ?download=1 to save it as <case id>.pdf.
    Open to the signed-in reporter, staff, and the NGO or authority on the case."""
    r = get_report(code)
    if not g.get("user") or not can_get_pdf(r):
        abort(403 if g.get("user") else 404)
    folder = current_app.config["DATA_DIR"] / "reports"
    if not r["pdf"] or not pdfgen.is_valid_pdf(folder / r["pdf"]):
        abort(404, "The case PDF has not been generated yet. Reload in a moment.")
    return send_from_directory(folder, r["pdf"], mimetype="application/pdf",
                               as_attachment=request.args.get("download") == "1",
                               download_name=f"{r['code']}.pdf", max_age=0)


# --------------------------------------------------------------- admin
def admin_stats(db):
    q = db.execute(
        """SELECT SUM(status IN ('reviewed','matched','accepted','funding','authority','assigned','fixed')) AS open,
                  SUM(status IN ('reviewed','matched','accepted','funding','authority','assigned','fixed')
                      AND level='high') AS high,
                  SUM(status IN ('new','analyzed')) AS review,
                  SUM(status='confirmed') AS done FROM reports""").fetchone()
    stats = {k: q[k] or 0 for k in ("open", "high", "review", "done")}
    stats["live"] = db.execute("SELECT COUNT(*) FROM campaigns WHERE status='live'").fetchone()[0]
    stats["pending_campaigns"] = db.execute("SELECT COUNT(*) FROM campaigns WHERE status='submitted'").fetchone()[0]
    stats["donations"] = db.execute("SELECT COALESCE(SUM(amount),0) FROM donations").fetchone()[0]
    stats["volunteers"] = db.execute("SELECT COUNT(*) FROM volunteer_signups WHERE status IN "
                                     "('applied','approved','attended')").fetchone()[0]
    stats["gov"] = db.execute("SELECT COUNT(*) FROM reports WHERE route='gov' AND status IN "
                              "('authority','assigned')").fetchone()[0]
    stats["fixed"] = db.execute("SELECT COUNT(*) FROM reports WHERE status='fixed'").fetchone()[0]
    return stats


@bp.get("/admin")
@need("admin")
def admin():
    db = get_db()
    tab = request.args.get("tab", "overview")
    tabs = ("overview", "cases", "campaigns", "ngos", "accounts", "audit")
    if tab not in tabs:
        tab = "overview"
    data = {"tab": tab, "tabs": tabs, "stats": admin_stats(db), "pct": pct, "ACTIONS": ACTIONS,
            "followup_days": setting("followup_days"), "reopen_votes": setting("reopen_votes"),
            "categories": CATEGORIES, "roles": ROLES}
    if tab == "overview":
        data["by_category"] = db.execute("SELECT category, COUNT(*) AS n, SUM(level='high') AS high FROM reports "
                                         "WHERE status NOT IN ('rejected','merged') GROUP BY category ORDER BY n DESC"
                                         ).fetchall()
        data["recent"] = db.execute("SELECT * FROM audit ORDER BY id DESC LIMIT 12").fetchall()
        data["failed_steps"] = db.execute("SELECT a.*, r.code FROM agent_steps a LEFT JOIN reports r ON r.id=a.report_id "
                                          "WHERE a.status='failed' ORDER BY a.id DESC LIMIT 5").fetchall()
    if tab == "cases":
        data["pending"] = db.execute("SELECT * FROM reports WHERE status IN ('new','analyzed') ORDER BY created").fetchall()
        data["gov"] = db.execute("SELECT * FROM reports WHERE route='gov' AND status NOT IN ('rejected','merged') "
                                 "ORDER BY CASE status WHEN 'authority' THEN 0 WHEN 'assigned' THEN 1 ELSE 2 END, created"
                                 ).fetchall()
        data["fixed"] = db.execute("SELECT * FROM reports WHERE status='fixed' ORDER BY fixed_at").fetchall()
        data["pdfs"] = db.execute("SELECT * FROM reports WHERE pdf IS NOT NULL ORDER BY id DESC LIMIT 30").fetchall()
        data["offers"] = db.execute("SELECT o.*, r.code, u.org FROM offers o JOIN reports r ON r.id=o.report_id "
                                    "JOIN users u ON u.id=o.ngo_id ORDER BY o.id DESC LIMIT 20").fetchall()
    if tab == "campaigns":
        data["submitted"] = db.execute(CAMPAIGN_SQL + " WHERE c.status='submitted' ORDER BY c.submitted_at").fetchall()
        data["monitor"] = db.execute(CAMPAIGN_SQL + " WHERE c.status IN ('approved','live','closed') "
                                     "ORDER BY c.status='closed', c.published_at DESC").fetchall()
        data["drafts"] = db.execute(CAMPAIGN_SQL + " WHERE c.status IN ('draft','rejected') ORDER BY c.id DESC").fetchall()
    if tab == "ngos":
        data["ngos"] = db.execute("SELECT u.*, p.city AS p_city, p.expertise, p.areas, p.capacity, p.available, "
                                  "p.rating, p.demo FROM users u LEFT JOIN org_profiles p ON p.user_id=u.id "
                                  "WHERE u.role IN ('ngo','authority') ORDER BY u.role, u.org").fetchall()
        data["json"] = json
    if tab == "accounts":
        data["users"] = db.execute("SELECT * FROM users ORDER BY role, username").fetchall()
    if tab == "audit":
        rows = db.execute("SELECT * FROM audit ORDER BY id").fetchall()
        data.update(rows=list(reversed(rows))[:300], total=len(rows), broken=broken_at(rows))
    return render_template("admin.html", **data)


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
            return redirect(url_for("main.admin", tab="ngos"))
        db.execute("UPDATE users SET reg_no=?, authority=?, payment_info=?, verified_at=?, verified_by=? "
                   "WHERE id=?", (reg_no, authority, payment, now(), g.user["username"], uid))
        log("ngo_verified", detail=f"{ngo['org']}: {reg_no}, {authority}")
        flash(f"{ngo['org']} verified.", "good")
    db.commit()
    return redirect(url_for("main.admin", tab="ngos"))


@bp.post("/admin/org/<int:uid>/profile")
@need("admin")
def org_profile_save(uid):
    """Matching data for an NGO or authority: expertise, operating areas, capacity."""
    db = get_db()
    org = db.execute("SELECT * FROM users WHERE id=? AND role IN ('ngo','authority')", (uid,)).fetchone() or abort(404)
    try:
        expertise = [c for c in request.form.getlist("expertise") if c in CAMPAIGN_CATEGORIES]
        capacity = number("capacity", 0, 100, "Capacity", int, True)
        city = request.form.get("city", "").strip()[:60]
        lat = number("lat", *PAKISTAN["lat"], "Latitude", float, True)
        lng = number("lng", *PAKISTAN["lng"], "Longitude", float, True)
        radius = number("radius_km", 1, 500, "Radius", float, True)
    except FormError as err:
        flash(str(err), "bad")
        return redirect(url_for("main.admin", tab="ngos"))
    areas = json.dumps([{"name": city or org["org"], "lat": lat, "lng": lng, "radius_km": radius}])
    if db.execute("SELECT 1 FROM org_profiles WHERE user_id=?", (uid,)).fetchone():
        db.execute("UPDATE org_profiles SET city=?, lat=?, lng=?, areas=?, expertise=?, capacity=?, available=? "
                   "WHERE user_id=?", (city, lat, lng, areas, json.dumps(expertise), capacity,
                                       int(request.form.get("available") == "1"), uid))
    else:
        db.execute("INSERT INTO org_profiles(user_id, city, lat, lng, areas, expertise, capacity, available) "
                   "VALUES(?,?,?,?,?,?,?,?)", (uid, city, lat, lng, areas, json.dumps(expertise), capacity,
                                               int(request.form.get("available") == "1")))
    log("settings", detail=f"Matching profile updated for {org['org']}")
    db.commit()
    flash(f"Matching profile saved for {org['org']}.", "good")
    return redirect(url_for("main.admin", tab="ngos"))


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
    elif role not in ROLES:
        problem = "Choose a role."
    elif role in ("ngo", "authority") and not org:
        problem = "Enter the organisation's name."
    elif db.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
        problem = "That username is taken."
    if problem:
        flash(problem, "bad")
    else:
        db.execute("INSERT INTO users(username, pw, role, org, display_name, created) VALUES(?,?,?,?,?,?)",
                   (username, generate_password_hash(password), role, org, org or username, now()))
        log("user_created", detail=f"{username} ({role})")
        db.commit()
        flash(f"Account {username} created." + (" Verify the NGO and set its matching profile before it can "
                                                 "receive cases." if role == "ngo" else ""), "good")
    return redirect(url_for("main.admin", tab="accounts"))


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
    return redirect(url_for("main.admin", tab="overview"))
