"""Social feed, agentic workflow, NGO matching, campaigns, donations and volunteering."""
import io
import json
import re
import sqlite3

import pytest
from werkzeug.security import generate_password_hash

from aquaguard import ai, matching, risk
from aquaguard.db import SCHEMA_V1, connect, get_db, init_db, now
from conftest import PASSWORD, code_from, csrf, login, photo_bytes, report_row

LAHORE = (31.5204, 74.3587)


def post(client, url, headers=None, **data):
    data["csrf"] = csrf(client)
    files = any(isinstance(v, tuple) for v in data.values())
    return client.post(url, data=data, headers=headers or {},
                       content_type="multipart/form-data" if files else None)


def profile(app, username, expertise, lat=LAHORE[0], lng=LAHORE[1], radius=30, capacity=3, rating=0.8):
    with app.app_context():
        db = get_db()
        uid = db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()["id"]
        db.execute("INSERT OR REPLACE INTO org_profiles(user_id, city, lat, lng, areas, expertise, capacity, "
                   "available, rating) VALUES(?,?,?,?,?,?,?,1,?)",
                   (uid, "Lahore", lat, lng, json.dumps([{"name": "Lahore", "lat": lat, "lng": lng,
                                                           "radius_km": radius}]),
                    json.dumps(expertise), capacity, rating))
        db.commit()
        return uid


def add_user(app, username, role="citizen", org=None):
    with app.app_context():
        db = get_db()
        db.execute("INSERT INTO users(username, pw, role, org, display_name, created) VALUES(?,?,?,?,?,?)",
                   (username, generate_password_hash(PASSWORD), role, org, org or username.title(), now()))
        db.commit()


def submit(client, category, description="", lat="31.520000", lng="74.350000", colour=(90, 110, 130), **extra):
    data = {"csrf": csrf(client), "category": category, "latitude": lat, "longitude": lng,
            "place": "Test place", "description": description, "spread": "2",
            "photo": (io.BytesIO(photo_bytes(colour)), "p.jpg")}
    data.update(extra)
    return client.post("/report", data=data, content_type="multipart/form-data")


def q(app, sql, *args):
    with app.app_context():
        return get_db().execute(sql, args).fetchall()


# ------------------------------------------------------------- migration
def test_upgrade_keeps_every_existing_row(tmp_path):
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.executescript(SCHEMA_V1)
    con.execute("INSERT INTO users(username, pw, role, org, created) VALUES('n','x','ngo','Old NGO','2026-01-01')")
    for code, kind, status in (("AG-OLD1", "leak", "assigned"), ("AG-OLD2", "quality", "new")):
        con.execute("INSERT INTO reports(code, created, kind, lat, lng, place, level, reasons, status) "
                    "VALUES(?, '2026-01-01', ?, 31.5, 74.3, 'p', 'low', '[]', ?)", (code, kind, status))
    con.execute("INSERT INTO pledges(report_id, amount, at) VALUES(1, 500, '2026-01-02')")
    con.commit()
    con.close()

    init_db(path)
    init_db(path)                                   # running twice is harmless
    con = connect(path)
    rows = {r["code"]: r for r in con.execute("SELECT * FROM reports")}
    assert set(rows) == {"AG-OLD1", "AG-OLD2"}
    assert rows["AG-OLD1"]["category"] == "water_leak" and rows["AG-OLD1"]["route"] == "open"
    assert rows["AG-OLD2"]["category"] == "contamination" and rows["AG-OLD2"]["route"] is None
    assert con.execute("SELECT org FROM users").fetchone()[0] == "Old NGO"
    assert con.execute("SELECT amount FROM pledges").fetchone()[0] == 500
    assert con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0] == "3"
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    assert rows["AG-OLD1"]["pathway"] == "ngo" and rows["AG-OLD2"]["pathway"] is None
    # The database was copied before the schema changed, once.
    backups = list((tmp_path / "backups").glob("aquaguard-v1-before-upgrade-*.db"))
    assert len(backups) == 1
    old = connect(backups[0])
    assert {r["code"] for r in old.execute("SELECT code FROM reports")} == {"AG-OLD1", "AG-OLD2"}
    old.close()
    con.execute("INSERT INTO users(username, pw, role, created) VALUES('c','x','citizen','2026-01-03')")


# ------------------------------------------------------------ agent intake
def test_report_is_analysed_screened_routed_and_gets_a_pdf(app, client):
    code = code_from(submit(client, "garbage", "Garbage dumped by the school for weeks, flies everywhere"))
    r = report_row(app, code)
    analysis = json.loads(r["analysis"])
    assert analysis["category"] == "garbage"
    assert analysis["review"]["required"] is False                 # routine and low-risk
    assert analysis["route"]["route"] == "gov"                     # routine collection: not charity
    assert analysis["pathway"]["pathway"] == "government"
    assert r["status"] == "reviewed" and r["pathway"] == "government" and r["route"] == "gov"
    assert not r["authority_id"]                                   # no account: not submitted
    assert "children" in analysis["hazards"]
    steps = q(app, "SELECT step, status FROM agent_steps WHERE report_id=? ORDER BY id", r["id"])
    assert [(s["step"], s["status"]) for s in steps] == [("analyze", "done"), ("screen", "done"),
                                                          ("route", "done"), ("pdf", "done"),
                                                          ("authority", "done"), ("pdf", "done")]
    assert (app.config["DATA_DIR"] / "reports" / r["pdf"]).read_bytes().startswith(b"%PDF")
    assert '"r.hazard_children"' in r["reasons"]                   # hazard raises the published score

    assert client.get(f"/pdf/{code}").status_code == 404           # public: no PDF
    rev = login(app.test_client(), "rev")
    resp = rev.get(f"/pdf/{code}")
    assert resp.status_code == 200 and resp.mimetype == "application/pdf"
    progress = client.get(f"/api/r/{code}/agent").get_json()
    assert progress["running"] is False and progress["phases"][0]["steps"][0]["summary"] is None


def test_ai_suggests_a_category_while_typing(client):
    data = {"csrf": csrf(client), "description": "The nala is clogged and the sewer water overflows"}
    out = client.post("/api/suggest", data=data).get_json()
    assert out["category"] == "drainage" and out["confidence"] > 0.3


@pytest.mark.parametrize("category, text, route", [
    ("water_leak", "Pipe burst on the main road", "gov"),
    ("garbage", "Rubbish piles up every day", "gov"),
    ("garbage", "We need dustbins in our street", "ngo"),
    ("cleanup", "Volunteers needed to clean the park", "ngo"),
    ("hand_pump", "Village hand pump broken", "ngo"),
    ("plantation", "No trees along the school road", "ngo"),
])
def test_smart_routing(category, text, route):
    report = {"category": category, "description": text, "place": "p", "source_type": None}
    rural = {"city": "Mithi", "km": 80, "urban": False}
    got, _authority, reasons = ai.suggest_route(report, rural)
    assert got == route and reasons


def test_general_priority_score_formula():
    level, reasons, total = risk.score_issue(2, 1, 1, ["children", "health", "vectors"])
    assert total == 2 + 2 + 1 + 2 and level == "high"              # hazards capped at 2
    assert risk.score_issue(1, 0, 0)[0] == "low"


# ---------------------------------------------------------------- matching
def test_matching_uses_published_weights_and_excludes_ineligible(app, client):
    profile(app, "ngo1", ["garbage", "cleanup"], capacity=4, rating=0.9)
    profile(app, "ngo2", ["plantation"], capacity=2, rating=0.5)      # related group? no: environment
    profile(app, "ngo3", ["garbage"])                                 # not verified
    code = code_from(submit(client, "garbage", "Please look at the market"))   # uncertain: no offer yet
    assert report_row(app, code)["status"] == "analyzed"
    with app.app_context():
        r = get_db().execute("SELECT * FROM reports WHERE code=?", (code,)).fetchone()
        ranking = matching.rank(get_db(), r)
    top = ranking[0]
    assert top["org"] == "Test NGO One" and top["eligible"]
    parts = top["parts"]
    assert parts == {"expertise": 1.0, "coverage": 1.0, "availability": 1.0, "performance": 0.9}
    assert top["score"] == pytest.approx(100 * (0.4 + 0.3 + 0.2 + 0.1 * 0.9))
    by_org = {x["org"]: x for x in ranking}
    assert by_org["Test NGO Two"]["why_not"] == "No related expertise"
    assert by_org["Unverified NGO"]["why_not"] == "Not verified"


# ------------------------------------------------------- full NGO lifecycle
def test_ngo_route_offer_decline_accept_campaign_donate_volunteer_resolve(app, client):
    profile(app, "ngo1", ["garbage"], rating=0.95)
    profile(app, "ngo2", ["garbage"], rating=0.6)
    reporter = app.test_client()
    add_user(app, "ayesha")
    login(reporter, "ayesha")
    code = code_from(submit(reporter, "garbage", "Please install dustbins, garbage everywhere"))
    rev = login(app.test_client(), "rev")
    r = report_row(app, code)
    assert r["status"] == "matched" and r["pathway"] == "ngo" and r["photo_public"] == 1   # no central review
    offers = q(app, "SELECT o.*, u.username FROM offers o JOIN users u ON u.id=o.ngo_id WHERE report_id=?", r["id"])
    assert [(o["username"], o["status"]) for o in offers] == [("ngo1", "offered")]

    ngo1 = login(app.test_client(), "ngo1")
    assert "Incoming AI-matched cases" in ngo1.get("/ngo").get_data(as_text=True)
    assert ngo1.get(f"/pdf/{code}").status_code == 200              # offered NGO can read the PDF
    post(ngo1, f"/ngo/offer/{offers[0]['id']}/decline", note="No team free")
    offers = q(app, "SELECT o.*, u.username FROM offers o JOIN users u ON u.id=o.ngo_id WHERE report_id=? ORDER BY o.id",
               r["id"])
    assert [(o["username"], o["status"]) for o in offers] == [("ngo1", "declined"), ("ngo2", "offered")]

    ngo2 = login(app.test_client(), "ngo2")
    bad = post(ngo2, f"/ngo/offer/{offers[1]['id']}/accept", plan="Install bins", funding_target="5000")
    assert bad.status_code == 400                                   # must confirm the problem first
    resp = post(ngo2, f"/ngo/offer/{offers[1]['id']}/accept", confirm="1", plan="Install six bins with the market",
                item_1="Bins", amount_1="8000", item_2="Fitting", amount_2="2000", funding_target="10000",
                slots_cleanup="1", slots_technical="1", event_date="2099-01-10", event_start="09:00",
                event_end="12:00", when_1="Week 1", what_1="Bins installed")
    assert resp.status_code == 302 and "/ngo/campaign/" in resp.headers["Location"]
    assert report_row(app, code)["status"] == "accepted"
    camp = q(app, "SELECT * FROM campaigns WHERE report_id=?", r["id"])[0]
    assert camp["status"] == "draft" and camp["headline"] != "Drafting..."
    assert camp["funding_target"] == 10000 and camp["volunteer_target"] == 2
    assert re.search(r"10,000", camp["caption"])                     # only facts from the NGO's form
    cc = camp["code"]

    assert client.get(f"/c/{cc}").status_code == 404                 # drafts are not public
    edit = dict(headline="Bins for our market", caption=camp["caption"], plan=camp["plan"], item_1="Bins",
                amount_1="8000", item_2="Fitting", amount_2="2000", funding_target="10000", slots_cleanup="1",
                slots_technical="1", event_date="2099-01-10", event_start="09:00", event_end="12:00")
    assert post(ngo2, f"/ngo/campaign/{cc}/edit", action="submit", **edit).status_code == 302
    assert post(ngo2, f"/ngo/campaign/{cc}/publish").status_code == 409   # not approved yet
    assert post(login(app.test_client(), "ngo1"), f"/campaign/{cc}/review", decision="approve").status_code == 403
    post(rev, f"/campaign/{cc}/review", decision="approve")
    post(ngo2, f"/ngo/campaign/{cc}/publish")
    assert q(app, "SELECT status FROM campaigns WHERE code=?", cc)[0][0] == "live"
    assert report_row(app, code)["status"] == "funding"
    assert "Bins for our market" in client.get("/").get_data(as_text=True)

    # Simulated donations: login required, validated, never counted twice.
    assert client.get(f"/c/{cc}/donate").status_code == 302
    donor = login(app.test_client(), "ayesha")
    assert post(donor, f"/c/{cc}/donate", nonce="a" * 32, amount="50", confirm="1").status_code == 400
    assert post(donor, f"/c/{cc}/donate", nonce="a" * 32, amount="custom", custom="99", confirm="1").status_code == 400
    assert post(donor, f"/c/{cc}/donate", nonce="a" * 32, amount="500").status_code == 400   # not confirmed
    first = post(donor, f"/c/{cc}/donate", nonce="b" * 32, amount="custom", custom="12000", confirm="1")
    again = post(donor, f"/c/{cc}/donate", nonce="b" * 32, amount="custom", custom="12000", confirm="1")
    assert first.status_code == again.status_code == 302 and first.headers["Location"] == again.headers["Location"]
    assert q(app, "SELECT SUM(amount) FROM donations")[0][0] == 12000
    assert "Thank you" in donor.get(first.headers["Location"]).get_data(as_text=True)
    assert report_row(app, code)["status"] == "funding"             # fully funded is not "solved"
    assert "12,000" in donor.get("/impact").get_data(as_text=True)

    # Volunteering: one place per role, restricted roles need a qualification.
    roles = {x["role"]: x["id"] for x in q(app, "SELECT * FROM volunteer_roles WHERE campaign_id=?", camp["id"])}
    assert post(donor, f"/c/{cc}/volunteer", role=str(roles["cleanup"])).status_code == 400      # no safety ack
    assert post(donor, f"/c/{cc}/volunteer", role=str(roles["technical"]), safety="1",
                qualification="").status_code == 400
    assert post(donor, f"/c/{cc}/volunteer", role=str(roles["cleanup"]), safety="1").status_code == 302
    assert post(donor, f"/c/{cc}/volunteer", role=str(roles["technical"]), safety="1",
                qualification="Licensed plumber, 6 years").status_code == 400                # already registered
    add_user(app, "bilal")
    other = login(app.test_client(), "bilal")
    post(other, f"/c/{cc}/volunteer", role=str(roles["cleanup"]), safety="1")              # role is full
    assert q(app, "SELECT COUNT(*) FROM volunteer_signups WHERE role_id=?", roles["cleanup"])[0][0] == 1
    signup = q(app, "SELECT id FROM volunteer_signups")[0]["id"]
    assert post(ngo1, f"/ngo/signup/{signup}", action="approve").status_code == 403         # not its campaign
    post(ngo2, f"/ngo/signup/{signup}", action="approve")
    post(ngo2, f"/ngo/signup/{signup}", action="attended")
    assert q(app, "SELECT status, hours FROM volunteer_signups")[0][:] == ("attended", 3.0)

    # Work, resolution and independent verification.
    post(ngo2, f"/r/{code}/start")
    assert report_row(app, code)["status"] == "assigned"
    post(ngo2, f"/r/{code}/fix", spent="9500", proof=(io.BytesIO(photo_bytes((20, 160, 20))), "after.jpg"))
    post(rev, f"/r/{code}/recheck", decision="pass", note="Bins in place, street clear")
    assert report_row(app, code)["status"] == "confirmed"
    assert q(app, "SELECT status FROM campaigns WHERE code=?", cc)[0][0] == "closed"
    page = donor.get("/impact").get_data(as_text=True)
    assert "Green Hero" in page and "badge-card b-green earned" in page


def test_no_eligible_ngo_opens_the_case_to_all(app, client):
    code = code_from(submit(client, "hand_pump", "Village hand pump broken, no water for a week"))
    r = report_row(app, code)
    assert r["status"] == "reviewed" and r["pathway"] == "ngo"     # nobody matched: open for claims
    assert q(app, "SELECT action FROM audit WHERE code=? ORDER BY id DESC LIMIT 1", code)[0][0] == "no_match"
    # A pump repair needs a mechanic, so the fallback is the authority, not volunteers.
    assert json.loads(r["analysis"])["pathway"]["fallback"] == "government"
    # The reviewer path gives the same result for a report that needed checking.
    code = code_from(submit(client, "plantation", "Plant trees"))
    post(login(app.test_client(), "rev"), f"/r/{code}/review", decision="approve", route="ngo")
    assert report_row(app, code)["status"] == "reviewed"
    assert q(app, "SELECT action FROM audit WHERE code=? ORDER BY id DESC LIMIT 1", code)[0][0] == "no_match"


def test_government_route_never_creates_a_fundraiser(app, client):
    code = code_from(submit(client, "water_leak", "Main pipe burst", blocked="1"))
    rev = login(app.test_client(), "rev")
    post(rev, f"/r/{code}/review", decision="approve", route="gov", cause="pipe", authority_name="City water agency")
    r = report_row(app, code)
    assert r["status"] == "reviewed" and r["authority_name"] == "City water agency" and not r["authority_id"]
    assert not q(app, "SELECT 1 FROM audit WHERE code=? AND action='authority_submitted'", code)
    assert not q(app, "SELECT 1 FROM campaigns")
    post(rev, f"/r/{code}/authority", channel="Pakistan Citizen Portal", reference="PCP-123456",
         authority_name="City water agency", confirm="1")
    assert report_row(app, code)["status"] == "authority"
    ngo = login(app.test_client(), "ngo1")
    assert post(ngo, f"/r/{code}/start").status_code == 403
    adm = login(app.test_client(), "adm")                          # records progress for an office with no account
    post(adm, f"/r/{code}/start")
    post(adm, f"/r/{code}/fix", proof=(io.BytesIO(photo_bytes()), "a.jpg"))
    assert report_row(app, code)["status"] == "fixed"


def test_authority_account_gets_the_case(app, client):
    add_user(app, "wasa", "authority", "Demo water office")
    profile(app, "wasa", ["water_leak"])
    code = code_from(submit(client, "water_leak", "Leak"))
    post(login(app.test_client(), "rev"), f"/r/{code}/review", decision="approve", route="gov", cause="pipe")
    office = login(app.test_client(), "wasa")
    assert code in office.get("/work").get_data(as_text=True)
    post(office, f"/r/{code}/start")
    assert report_row(app, code)["status"] == "assigned"


# ------------------------------------------------------------- social feed
def test_feed_shows_only_reviewed_posts_and_reactions_work(app, client):
    code = code_from(submit(client, "garbage", "Rubbish near the bus stop, children got sick"))
    assert report_row(app, code)["status"] == "analyzed"           # illness: a person checks it first
    assert code not in app.test_client().get("/").get_data(as_text=True)
    post(login(app.test_client(), "rev"), f"/r/{code}/review", decision="approve", route="open", photo_public="1")
    assert code in app.test_client().get("/").get_data(as_text=True)
    rid = report_row(app, code)["id"]
    assert post(client, f"/react/report/{rid}/like", headers={"X-Requested-With": "fetch"}).status_code == 401
    add_user(app, "sana")
    fan = login(app.test_client(), "sana")
    out = post(fan, f"/react/report/{rid}/support", headers={"X-Requested-With": "fetch"}).get_json()
    assert out == {"active": True, "count": 1}
    out = post(fan, f"/react/report/{rid}/support", headers={"X-Requested-With": "fetch"}).get_json()
    assert out == {"active": False, "count": 0}
    post(fan, f"/comment/report/{rid}", body="Same problem on our street")
    assert "Same problem on our street" in client.get(f"/r/{code}").get_data(as_text=True)
    assert post(client, f"/share/report/{rid}", headers={"X-Requested-With": "fetch"}).get_json()["count"] == 1
    for url in ("/?tab=nearby&near=31.52,74.35", "/?cat=garbage", "/explore?view=map", "/explore?tab=resolved"):
        assert client.get(url).status_code == 200


def test_citizen_signup_and_profile(app):
    c = app.test_client()
    resp = c.post("/signup", data={"csrf": csrf(c), "username": "zara_k", "password": "short",
                                   "display_name": "Zara"})
    assert resp.status_code == 400
    resp = c.post("/signup", data={"csrf": csrf(c), "username": "zara_k", "password": "long-password-1",
                                   "display_name": "Zara", "city": "Lahore"})
    assert resp.status_code == 302
    assert "Zara" in c.get("/profile").get_data(as_text=True)
    post(c, "/profile", display_name="Zara K", interests="water", city="Karachi")
    assert q(app, "SELECT role, city, interests FROM users WHERE username='zara_k'")[0][:] == \
        ("citizen", "Karachi", '["water"]')


# ----------------------------------------------------------- AI safety rails
def test_claude_failure_falls_back_to_local(app, client, monkeypatch):
    def broken(*_a, **_k):
        raise ai.AIUnavailable("network error")
    monkeypatch.setattr(ai, "_claude_json", broken)
    app.config["AI_ENGINE"] = "claude"
    code = code_from(submit(client, "garbage", "Rubbish"))
    analysis = json.loads(report_row(app, code)["analysis"])
    assert analysis["engine"] == "local" and "not available" in analysis["engine_note"]


def test_claude_campaign_text_with_invented_numbers_is_rejected(monkeypatch):
    monkeypatch.setattr(ai, "_claude_json", lambda *a, **k: {"headline": "Help 500 families",
                                                              "caption": "500 families need clean water."})
    facts = {"ngo": "N", "category": "hand_pump", "problem": "Pump broken.", "plan": "Repair it",
             "funding_target": 85000, "volunteer_target": 0}
    headline, caption, used, note = ai.draft_campaign_text(facts, ai.CLAUDE)
    assert used == ai.LOCAL and "500" not in caption and note


def test_claude_text_never_calls_water_safe():
    assert ai._without_safe_claims("The water looks clear. It is safe to drink. Test it.") == \
        "The water looks clear. Test it."


# ------------------------------------------------------------- case PDF
def test_reporter_and_staff_can_preview_and_download_the_case_pdf(app, client):
    add_user(app, "rina")
    reporter = login(app.test_client(), "rina")
    code = code_from(submit(reporter, "drainage", "Blocked drain overflowing into the street"))
    page = reporter.get(f"/r/{code}").get_data(as_text=True)
    assert f'href="/pdf/{code}" target="_blank"' in page and "Preview PDF" in page
    assert f'href="/pdf/{code}?download=1" download="{code}.pdf"' in page and "Download PDF" in page

    preview = reporter.get(f"/pdf/{code}")
    assert preview.status_code == 200 and preview.mimetype == "application/pdf"
    assert preview.data.startswith(b"%PDF-") and b"%%EOF" in preview.data[-1024:]
    assert preview.headers["Content-Disposition"].startswith("inline")
    assert "Content-Security-Policy" not in preview.headers         # the browser's PDF viewer can open it
    download = reporter.get(f"/pdf/{code}?download=1")
    assert download.headers["Content-Disposition"] == f"attachment; filename={code}.pdf"
    assert download.data == preview.data

    assert login(app.test_client(), "rev").get(f"/pdf/{code}?download=1").status_code == 200
    add_user(app, "someone_else")
    assert login(app.test_client(), "someone_else").get(f"/pdf/{code}").status_code == 403
    assert app.test_client().get(f"/pdf/{code}").status_code == 404
    public = app.test_client().get(f"/r/{code}").get_data(as_text=True)
    assert "Preview PDF" not in public and "authorised staff" in public


def test_pdf_step_is_failed_not_done_when_the_file_is_not_a_valid_pdf(app, client, monkeypatch):
    from aquaguard import pdfgen

    def broken(report, analysis, ranking, photo_path, out_dir, version, extra=None):
        name = f"{report['code']}-v{version}.pdf"
        (out_dir / name).write_bytes(b"not a pdf")
        return name
    monkeypatch.setattr(pdfgen, "build", broken)
    code = code_from(submit(client, "garbage", "Rubbish"))
    r = report_row(app, code)
    steps = dict(q(app, "SELECT step, status FROM agent_steps WHERE report_id=?", r["id"]))
    assert steps["pdf"] == "failed" and r["pdf"] is None and r["status"] == "new"
    assert not (app.config["DATA_DIR"] / "reports" / f"{code}-v1.pdf").exists()
    assert "Preview PDF" not in login(app.test_client(), "rev").get(f"/r/{code}").get_data(as_text=True)
