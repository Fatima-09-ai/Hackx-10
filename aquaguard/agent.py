"""The AquaGuard agent: a stateful workflow that moves a report from intake to action.

Phases and their steps (each step's status and result is stored in agent_steps,
so the progress shown on screen is the real progress):

  intake    analyze -> screen -> route -> pdf        (runs when a report is submitted)
  match     match -> offer -> pdf                    (after a reviewer approves the NGO route)
  authority authority -> pdf                         (after a reviewer approves the government route)
  reoffer   offer                                    (after an NGO declines)
  campaign  campaign                                 (after an NGO accepts with a plan)

Steps run in a background thread so pages stay fast; tests run them inline
(AGENT_SYNC). Human decisions stay with people: the agent suggests a category and
route, ranks NGOs and offers the case one NGO at a time, and drafts campaigns that
an NGO and a reviewer must approve before anything is published.
"""
import json
import threading
import traceback

from flask import current_app

from . import ai, matching, pdfgen, vision
from .categories import AUTHORITIES, CATEGORIES
from .db import connect, now
from .security import log

ACTOR = "AquaGuard AI"
PHASES = {
    "intake": ("analyze", "screen", "route", "pdf"),
    "match": ("match", "offer", "pdf"),
    "authority": ("authority", "pdf"),
    "reoffer": ("offer",),
    "campaign": ("campaign",),
}
OPEN_FOR_DUPLICATES = ("new", "analyzed", "reviewed", "matched", "accepted", "funding",
                       "authority", "assigned", "fixed")


# -------------------------------------------------------------- running
def start(phase, report_id=None, campaign_id=None, ctx=None):
    """Queue a phase's steps and run them (in a thread unless AGENT_SYNC is set)."""
    app = current_app._get_current_object()
    con = connect(app.config["DB_PATH"])
    try:
        ids = []
        for pos, step in enumerate(PHASES[phase]):
            cur = con.execute("INSERT INTO agent_steps(report_id, campaign_id, phase, step, position, "
                              "status, created) VALUES(?,?,?,?,?, 'pending', ?)",
                              (report_id, campaign_id, phase, step, pos, now()))
            ids.append(cur.lastrowid)
        con.commit()
    finally:
        con.close()
    args = (app, phase, report_id, campaign_id, ids, ctx or {})
    if app.config.get("AGENT_SYNC"):
        _run(*args)
    else:
        threading.Thread(target=_run, args=args, daemon=True, name=f"agent-{phase}").start()
    return ids


def _run(app, phase, report_id, campaign_id, ids, ctx):
    with app.app_context():
        con = connect(app.config["DB_PATH"])
        try:
            state = {"app": app, "ctx": ctx, "engine": ai.engine(app.config.get("AI_ENGINE"))}
            for i, step_id in enumerate(ids):
                step = con.execute("SELECT * FROM agent_steps WHERE id=?", (step_id,)).fetchone()
                con.execute("UPDATE agent_steps SET status='running', started=? WHERE id=?", (now(), step_id))
                con.commit()
                try:
                    report = _report(con, report_id) if report_id else None
                    summary, output, engine = HANDLERS[step["step"]](con, report, campaign_id, state)
                    con.execute("UPDATE agent_steps SET status='done', finished=?, summary=?, output=?, "
                                "engine=? WHERE id=?",
                                (now(), summary, json.dumps(output, ensure_ascii=False) if output else None,
                                 engine, step_id))
                    con.commit()
                except Exception as exc:  # record the failure; people can still act on the case
                    con.rollback()
                    traceback.print_exc()
                    con.execute("UPDATE agent_steps SET status='failed', finished=?, summary=? WHERE id=?",
                                (now(), f"Failed: {type(exc).__name__}: {exc}"[:300], step_id))
                    for later in ids[i + 1:]:
                        con.execute("UPDATE agent_steps SET status='skipped', finished=?, "
                                    "summary='Skipped because an earlier step failed.' WHERE id=?",
                                    (now(), later))
                    con.commit()
                    return
            FINISH.get(phase, lambda *a: None)(con, report_id, campaign_id, state)
            con.commit()
        finally:
            con.close()


def _report(con, report_id):
    return con.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()


def _analysis(r):
    return json.loads(r["analysis"]) if r["analysis"] else {}


def _save_analysis(con, r, data):
    con.execute("UPDATE reports SET analysis=? WHERE id=?", (json.dumps(data, ensure_ascii=False), r["id"]))


def _photo_path(state, name):
    if not name:
        return None
    path = state["app"].config["UPLOADS"] / name
    return path if path.exists() else None


# --------------------------------------------------------------- intake
def step_analyze(con, r, _cid, state):
    data = _analysis(r)
    result, used, note = ai.analyse(r, _photo_path(state, r["photo_pub"]), state["engine"])
    data.update(result)
    data["engine"], data["engine_name"] = used, ai.ENGINE_NAMES[used]
    if note:
        data["engine_note"] = note
    _save_analysis(con, r, data)
    names = result["category"].replace("_", " ")
    summary = (f"Suggested category: {names} ({result['confidence']:.0%} confidence); "
               f"{len(result['observations'])} observation(s); "
               f"{len(result['missing_information'])} piece(s) of missing information.")
    if note:
        summary += " " + note
    return summary, {"category": result["category"], "confidence": result["confidence"]}, used


def step_screen(con, r, _cid, state):
    from .i18n import translate
    data = _analysis(r)
    # Duplicates: same category, open, within 100 m; or the same photo.
    dups = []
    for other in con.execute(
            f"SELECT id, code, lat, lng, status, photo_hash FROM reports WHERE id != ? AND category=? "
            f"AND status IN ({','.join('?' * len(OPEN_FOR_DUPLICATES))})",
            (r["id"], r["category"], *OPEN_FOR_DUPLICATES)):
        d = vision.distance_m(r["lat"], r["lng"], other["lat"], other["lng"])
        if d <= 100:
            dups.append({"code": other["code"], "metres": round(d), "why": "nearby"})
    if r["photo_hash"]:
        for other in con.execute("SELECT code, photo_hash FROM reports WHERE id != ? AND photo_hash IS NOT NULL",
                                 (r["id"],)):
            if vision.hash_gap(r["photo_hash"], other["photo_hash"]) <= vision.SAME_PHOTO_GAP:
                dups.append({"code": other["code"], "metres": None, "why": "same photo"})
    data["duplicates"] = dups
    data["reasons_text"] = [translate("en", k, **p) for k, p in json.loads(r["reasons"])]

    reasons = []
    if r["level"] == "high":
        reasons.append("High priority by the published rules.")
    if data.get("category") and data["category"] != r["category"] and data.get("confidence", 0) >= 0.5:
        reasons.append(f"AI suggests '{data['category'].replace('_', ' ')}' but the citizen chose "
                       f"'{r['category'].replace('_', ' ')}'.")
    if data.get("severity") == "high" and r["level"] != "high":
        reasons.append("The AI severity estimate is higher than the rules' level: check the photo.")
    if dups:
        reasons.append(f"{len(dups)} possible duplicate(s): {', '.join(d['code'] for d in dups)}.")
    if r["faces"]:
        reasons.append(f"{r['faces']} face(s) were blurred: check the public copy before publishing.")
    clues = json.loads(r["clues"] or "[]")
    far = [c for c in clues if "km from the reported place" in c]
    if far:
        reasons.append(far[0])
    if data.get("confidence", 1) < 0.5:
        reasons.append("Low AI confidence in the category.")
    data["review"] = {"required": True, "priority": bool(reasons), "reasons": reasons}
    _save_analysis(con, r, data)
    summary = (f"Severity {r['level']} by the published rules; {len(dups)} possible duplicate(s); "
               f"human review required{' (priority)' if reasons else ''}.")
    return summary, {"duplicates": dups, "review": data["review"]}, ai.LOCAL


def step_route(con, r, _cid, state):
    data = _analysis(r)
    location = ai.nearest_city(r["lat"], r["lng"])
    route, authority, reasons = ai.suggest_route(r, location)
    data["location"] = location
    data["route"] = {"route": route, "authority": authority,
                     "authority_name": AUTHORITIES.get(authority) if authority else None,
                     "reasons": reasons,
                     "volunteers": r["category"] in ("cleanup", "plantation", "garbage", "hand_pump")}
    _save_analysis(con, r, data)
    label = "government authority" if route == "gov" else "NGO"
    summary = f"Suggested route: {label}." + (f" {AUTHORITIES[authority]}." if authority else "")
    return summary, data["route"], ai.LOCAL


def step_pdf(con, r, _cid, state):
    data = _analysis(r)
    version = 1
    if r["pdf"]:
        try:
            version = int(r["pdf"].rsplit("-v", 1)[1].split(".")[0]) + 1
        except (IndexError, ValueError):
            version = 2
    out_dir = state["app"].config["DATA_DIR"] / "reports"
    name = pdfgen.build(r, data, data.get("ranking"), _photo_path(state, r["photo_pub"]), out_dir, version,
                        extra={"route": r["route"], "authority": r["authority_name"]})
    path = out_dir / name
    # Only report success for a complete, readable PDF; otherwise the step is marked failed.
    if not pdfgen.is_valid_pdf(path):
        path.unlink(missing_ok=True)
        raise RuntimeError("the generated file is not a valid PDF")
    con.execute("UPDATE reports SET pdf=? WHERE id=?", (name, r["id"]))
    size_kb = max(1, round(path.stat().st_size / 1024))
    return f"Case report PDF version {version} generated ({size_kb} KB).", {"file": name}, ai.LOCAL


def finish_intake(con, report_id, _cid, state):
    r = _report(con, report_id)
    if con.execute("UPDATE reports SET status='analyzed' WHERE id=? AND status='new'", (report_id,)).rowcount:
        log("analyzed", r["code"], "AI analysis, screening, routing and PDF complete", actor=ACTOR, db=con)


# ---------------------------------------------------------------- match
def step_match(con, r, _cid, state):
    data = _analysis(r)
    ranking = matching.rank(con, r)
    data["ranking"] = ranking
    _save_analysis(con, r, data)
    eligible = [x for x in ranking if x["eligible"]]
    best = f" Best match: {eligible[0]['org']} ({eligible[0]['score']:.0f}/100)." if eligible else ""
    return (f"{len(ranking)} NGO(s) scored, {len(eligible)} eligible.{best}",
            {"ranking": [{k: x[k] for k in ("org", "score", "eligible", "why_not")} for x in ranking]},
            ai.LOCAL)


def offer_next(con, r):
    """Offer the case to the best eligible NGO that has not had it yet. Returns the offer or None."""
    tried = {row["ngo_id"] for row in con.execute("SELECT ngo_id FROM offers WHERE report_id=?", (r["id"],))}
    ranking = matching.rank(con, r)
    data = _analysis(r)
    data["ranking"] = ranking
    _save_analysis(con, r, data)
    for item in ranking:
        if item["eligible"] and item["ngo_id"] not in tried:
            con.execute("INSERT INTO offers(report_id, ngo_id, rank, score, breakdown, explanation, created) "
                        "VALUES(?,?,?,?,?,?,?)",
                        (r["id"], item["ngo_id"], item["rank"], item["score"], json.dumps(item["parts"]),
                         json.dumps(item["explanation"]), now()))
            con.execute("UPDATE reports SET status='matched' WHERE id=? AND status IN ('reviewed','matched')",
                        (r["id"],))
            log("offered", r["code"], f"{item['org']} (rank {item['rank']}, score {item['score']:.0f})",
                actor=ACTOR, db=con)
            return item
    con.execute("UPDATE reports SET status='reviewed' WHERE id=? AND status IN ('reviewed','matched')", (r["id"],))
    log("no_match", r["code"], "No eligible NGO left; opened to all verified NGOs", actor=ACTOR, db=con)
    return None


def step_offer(con, r, _cid, state):
    item = offer_next(con, r)
    if item:
        return (f"Offered to {item['org']} (rank {item['rank']}, score {item['score']:.0f}/100). "
                f"If it declines, the next eligible NGO gets the offer.",
                {"org": item["org"], "score": item["score"]}, ai.LOCAL)
    return "No eligible NGO left: the case is open to all verified NGOs to claim.", None, ai.LOCAL


# ------------------------------------------------------------ authority
def step_authority(con, r, _cid, state):
    data = _analysis(r)
    name = r["authority_name"] or (data.get("route") or {}).get("authority_name") \
        or AUTHORITIES[CATEGORIES.get(r["category"], CATEGORIES["water_leak"])["authority"]]
    # A registered authority account (demo) that covers this category and place, if any.
    account = None
    for a in con.execute("SELECT u.id, u.org, p.areas, p.expertise FROM users u JOIN org_profiles p "
                         "ON p.user_id=u.id WHERE u.role='authority'"):
        areas = json.loads(a["areas"] or "[]")
        if r["category"] in json.loads(a["expertise"] or "[]") and any(
                vision.distance_m(r["lat"], r["lng"], x["lat"], x["lng"]) / 1000 <= x.get("radius_km", 30)
                for x in areas):
            account = a
            break
    con.execute("UPDATE reports SET status='authority', authority_name=?, authority_id=? "
                "WHERE id=? AND status='reviewed'",
                (account["org"] if account else name, account["id"] if account else None, r["id"]))
    log("authority_assigned", r["code"], account["org"] if account else name, actor=ACTOR, db=con)
    if account:
        return f"Assigned to {account['org']}, which has an AquaGuard account.", {"authority": account["org"]}, ai.LOCAL
    return (f"Suggested authority: {name}. It has no AquaGuard account, so staff forward the case PDF "
            f"and record progress.", {"authority": name}, ai.LOCAL)


# ------------------------------------------------------------- campaign
def step_campaign(con, _r, campaign_id, state):
    c = con.execute("SELECT c.*, u.org FROM campaigns c JOIN users u ON u.id=c.ngo_id WHERE c.id=?",
                    (campaign_id,)).fetchone()
    r = _report(con, c["report_id"]) if c["report_id"] else None
    facts = {
        "ngo": c["org"], "category": c["category"], "place": c["place"],
        "problem": c["problem"], "plan": c["plan"],
        "funding_target": c["funding_target"], "volunteer_target": c["volunteer_target"],
        "event_date": c["event_date"], "timeline": json.loads(c["timeline"] or "[]"),
        "verified_by_reviewer": bool(r and r["status"] not in ("new", "analyzed")),
        "reporters": r["reporters"] if r else None,
    }
    headline, caption, used, note = ai.draft_campaign_text(facts, state["engine"])
    draft = {"headline": headline, "caption": caption, "facts": facts, "engine": used, "note": note}
    con.execute("UPDATE campaigns SET headline=?, caption=?, ai_engine=?, ai_draft=? WHERE id=? AND status='draft'",
                (headline, caption, used, json.dumps(draft, ensure_ascii=False), campaign_id))
    log("campaign_drafted", c["code"], f"{ai.ENGINE_NAMES[used]}", actor=ACTOR, db=con)
    return (f"Draft written: “{headline}”. The NGO can edit it before submitting it for approval."
            + (f" {note}" if note else ""), {"headline": headline}, used)


HANDLERS = {"analyze": step_analyze, "screen": step_screen, "route": step_route, "pdf": step_pdf,
            "match": step_match, "offer": step_offer, "authority": step_authority, "campaign": step_campaign}
FINISH = {"intake": finish_intake}


# ------------------------------------------------------------ reading
def steps_for(con, report_id=None, campaign_id=None):
    """Latest run of each phase, oldest phase first: [(phase, [step rows])]."""
    if campaign_id is not None:
        rows = con.execute("SELECT * FROM agent_steps WHERE campaign_id=? ORDER BY id", (campaign_id,)).fetchall()
    else:
        rows = con.execute("SELECT * FROM agent_steps WHERE report_id=? ORDER BY id", (report_id,)).fetchall()
    runs = {}
    for row in rows:
        if row["position"] == 0:
            runs.pop(row["phase"], None)
            runs[row["phase"]] = []
        runs.setdefault(row["phase"], []).append(row)
    return list(runs.items())
