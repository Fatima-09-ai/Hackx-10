"""Create demo accounts, MADE-UP sample reports and FICTIONAL demo campaigns.

    python seed.py           add whatever demo data is missing; never deletes anything
    python seed.py --reset   delete all data and start again from a clean demo

Every report, NGO and campaign created here is invented for the demo; NGO names
carry "(sample)" or "(demo)" and are marked as fictional. Campaign photos are
openly licensed Wikimedia Commons images used for illustration only (see
/credits). Passwords are random; new ones are printed and added to
instance/demo_accounts.txt (do not share that folder).
"""
import contextlib
import os
import io
import json
import secrets
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps
from werkzeug.security import generate_password_hash

from aquaguard import ROOT, agent, create_app, risk, security, vision
from aquaguard.db import get_db

DATA = Path(os.environ.get("AQUAGUARD_DATA") or ROOT / "instance")
DEMO = ROOT / "aquaguard" / "static" / "demo"
CREDITS = json.loads((DEMO / "CREDITS.json").read_text(encoding="utf-8"))


def ago(days, hours=0):
    return (datetime.now() - timedelta(days=days, hours=hours)).isoformat(timespec="seconds")


def next_sunday(weeks_ahead):
    d = date.today() + timedelta(days=1)
    while d.weekday() != 6:
        d += timedelta(days=1)
    return (d + timedelta(weeks=weeks_ahead)).isoformat()


@contextlib.contextmanager
def at_time(stamp):
    """Backdate what the agent and the audit log record while seeding history."""
    old_agent, old_security = agent.now, security.now
    agent.now = security.now = lambda: stamp
    try:
        yield
    finally:
        agent.now, security.now = old_agent, old_security


def credit(key):
    c = CREDITS[key]
    return f"Illustrative photo: {c['artist']}, {c['license']}, Wikimedia Commons."


def demo_photo(key, mirror=False):
    img = ImageOps.exif_transpose(Image.open(DEMO / f"{key}.jpg")).convert("RGB")
    if mirror:
        img = ImageOps.mirror(img)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def sample_photo(wet, label):
    """A plain drawn picture clearly marked as a sample, not a real photo."""
    img = Image.new("RGB", (800, 600), (196, 205, 210))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 300, 800, 600], fill=(122, 120, 112))
    d.rectangle([0, 270, 800, 300], fill=(160, 152, 140))
    for x in range(40, 800, 160):
        d.rectangle([x, 120, x + 110, 270], fill=(176, 160, 142))
    if wet:
        d.ellipse([140, 360, 660, 560], fill=(78, 98, 112))
        d.ellipse([260, 400, 420, 450], fill=(150, 170, 182))
    try:
        font = ImageFont.load_default(size=30)
    except TypeError:
        font = ImageFont.load_default()
    d.rectangle([0, 0, 800, 56], fill=(255, 255, 255))
    d.text((20, 12), f"SAMPLE PHOTO, MADE UP: {label}", fill=(20, 38, 45), font=font)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


class Seeder:
    def __init__(self, app, db):
        self.app, self.db = app, db
        self.uploads = app.config["UPLOADS"]
        self.passwords = {}

    # -------------------------------------------------------------- helpers
    def uid(self, username):
        row = self.db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
        return row["id"] if row else None

    def account(self, username, role, org=None, display=None, city=None, days=60, keep_password=True):
        existing = self.uid(username)
        if existing:
            return existing
        # Online demos set one shared password so it survives the host's restarts.
        pw = (keep_password and os.environ.get("AQUAGUARD_DEMO_PASSWORD")) or secrets.token_urlsafe(9)
        if keep_password:
            self.passwords[username] = pw
        cur = self.db.execute("INSERT INTO users(username, pw, role, org, display_name, city, created) "
                              "VALUES(?,?,?,?,?,?,?)",
                              (username, generate_password_hash(pw), role, org, display or org or username, city,
                               ago(days)))
        security.log("user_created", detail=f"{username} ({role})", actor="seed", at=ago(days), db=self.db)
        return cur.lastrowid

    def verify(self, username, reg, authority, pay, days=55):
        self.db.execute("UPDATE users SET reg_no=?, authority=?, payment_info=?, verified_at=?, verified_by=? "
                        "WHERE username=? AND verified_at IS NULL", (reg, authority, pay, ago(days), "admin", username))
        security.log("ngo_verified", detail=f"{username}: {reg}", actor="admin", at=ago(days), db=self.db)

    def profile(self, username, city, areas, expertise, capacity, rating, past, tagline, bio, demo=1):
        uid = self.uid(username)
        if self.db.execute("SELECT 1 FROM org_profiles WHERE user_id=?", (uid,)).fetchone():
            return
        self.db.execute("INSERT INTO org_profiles(user_id, city, lat, lng, areas, expertise, capacity, available, "
                        "rating, past_projects, tagline, bio, demo) VALUES(?,?,?,?,?,?,?,1,?,?,?,?,?)",
                        (uid, city, areas[0]["lat"], areas[0]["lng"], json.dumps(areas), json.dumps(expertise),
                         capacity, rating, past, tagline, bio, demo))

    def save(self, blob, lat, lng):
        return vision.save_upload(blob, self.uploads, lat, lng)

    def report(self, code, days, category, kind, lat, lng, place, desc, photo=None, public=0, user=None,
               anonymous=0, photo_credit=None, **kw):
        if self.db.execute("SELECT 1 FROM reports WHERE code=?", (code,)).fetchone():
            return None
        up = self.save(photo, lat, lng) if photo else {}
        if kind == "leak":
            level, reasons, _ = risk.score_leak(kw.get("spread", 1), kw.get("blocked", 0), kw.get("nearby", 0))
        elif kind == "quality":
            level, reasons = risk.screen_water(kw.get("ph"), kw.get("tds"), kw.get("turbidity"),
                                               kw.get("field_test", "none"))
        else:
            from aquaguard.ai import hazards_in
            level, reasons, _ = risk.score_issue(kw.get("spread", 1), kw.get("blocked", 0), kw.get("nearby", 0),
                                                 hazards_in(desc))
        cur = self.db.execute(
            """INSERT INTO reports(code, created, kind, category, lat, lng, place, description, source_type, photo,
                 photo_pub, photo_hash, faces, clues, ph, tds, turbidity, field_test, spread, blocked, level, reasons,
                 user_id, anonymous, photo_public, credit)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (code, ago(days), kind, category, lat, lng, place, desc, kw.get("source_type"), up.get("name"),
             up.get("pub_name"), up.get("hash"), up.get("faces"),
             json.dumps(["Sample data: made up for the demo."] + up.get("clues", [])),
             kw.get("ph"), kw.get("tds"), kw.get("turbidity"),
             kw.get("field_test", "none") if kind == "quality" else None,
             kw.get("spread") if kind != "quality" else None, kw.get("blocked") if kind != "quality" else None,
             level, json.dumps(reasons), user, anonymous, public, photo_credit))
        security.log("submitted", code, f"{category}, {level}", actor="public", at=ago(days), db=self.db)
        return cur.lastrowid

    def step(self, code, action, days, actor, detail="", **values):
        if values:
            cols = ",".join(f"{k}=?" for k in values)
            self.db.execute(f"UPDATE reports SET {cols} WHERE code=?", (*values.values(), code))
        security.log(action, code, detail, actor=actor, at=ago(days), db=self.db)

    def run_agent(self, phase, days, report_id=None, campaign_id=None):
        self.db.commit()                    # the agent uses its own connection
        with at_time(ago(days)):
            agent.start(phase, report_id=report_id, campaign_id=campaign_id)

    def rid(self, code):
        return self.db.execute("SELECT id FROM reports WHERE code=?", (code,)).fetchone()["id"]

    # --------------------------------------------------------- original data
    def legacy(self):
        """The original made-up sample data (accounts, Lahore leaks, Tharparkar sources)."""
        db = self.db
        for username, role, org in [
            ("reviewer", "reviewer", None), ("admin", "admin", None),
            ("ngo_lahore", "ngo", "Lahore Water Action Trust (sample)"),
            ("ngo_thar", "ngo", "Thar Clean Water Society (sample)"),
            ("ngo_new", "ngo", "New Hope Welfare (sample, unverified)"),
        ]:
            self.account(username, role, org)
        self.verify("ngo_lahore", "SAMPLE-PB-0412", "Punjab charity registration authority (sample)",
                    "Sample only: Bank account 'Lahore Water Action Trust', IBAN PK00 SAMP 0000 0000 0000 0001")
        self.verify("ngo_thar", "SAMPLE-SD-1187", "Sindh charity registration authority (sample)",
                    "Sample only: donations page on the society's own website (example.org/donate)")
        ids = {u: self.uid(u) for u in ("ngo_lahore", "ngo_thar")}

        def leak(code, days, lat, lng, place, desc, **kw):
            return self.report(code, days, "water_leak", "leak", lat, lng, place, desc,
                               photo=sample_photo(True, place), **kw)

        def source(code, days, lat, lng, place, desc, **kw):
            return self.report(code, days, "contamination", "quality", lat, lng, place, desc, **kw)

        def after(label, lat, lng):
            return self.save(sample_photo(False, label), lat, lng)

        leak("AG-LHR001", 12, 31.51650, 74.34830, "Main Boulevard, Gulberg",
             "Water bubbling from the road near the signal for a week.", spread=3, blocked=1)
        self.step("AG-LHR001", "approved", 11, "reviewer", "pipe", status="reviewed", cause="pipe", route="open")
        self.step("AG-LHR001", "claimed", 9, "ngo_lahore", "Estimate Rs 85,000", status="assigned",
                  ngo_id=ids["ngo_lahore"], estimate=85000, claimed_at=ago(9),
                  plan="Replace about 6 m of cracked main with the town water office, then resurface the trench.")
        for amount, d in ((5000, 8), (2500, 6), (10000, 3)):
            db.execute("INSERT INTO pledges(report_id, amount, at) SELECT id, ?, ? FROM reports WHERE code=?",
                       (amount, ago(d), "AG-LHR001"))
            security.log("pledge", "AG-LHR001", f"Rs {amount}", actor="public", at=ago(d), db=db)

        leak("AG-LHR002", 6, 31.57940, 74.30620, "Lower Mall, near the bus stop", "Pipe leaking along the footpath.",
             spread=2)
        self.step("AG-LHR002", "approved", 5, "reviewer", "pipe", status="reviewed", cause="pipe", route="open")

        first = leak("AG-LHR003", 2, 31.46970, 74.27280, "Johar Town, Block G", "Small leak beside the park gate.",
                     spread=1)
        leak("AG-LHR004", 1, 31.46990, 74.27310, "Johar Town G-block market", "Leak near the park, getting bigger.",
             spread=2, nearby=1)
        db.execute("UPDATE reports SET dup_of=?, clues=? WHERE code='AG-LHR004'",
                   (first, json.dumps(["Sample data: made up for the demo.",
                                       "Possible duplicate: report AG-LHR003 is 37 m away."])))

        leak("AG-LHR005", 70, 31.48350, 74.32390, "Model Town Link Road", "Main burst, road flooded.",
             spread=2, blocked=1)
        self.step("AG-LHR005", "approved", 69, "reviewer", "pipe", status="reviewed", cause="pipe", route="open")
        self.step("AG-LHR005", "claimed", 66, "ngo_lahore", "Estimate Rs 45,000", status="assigned",
                  ngo_id=ids["ngo_lahore"], estimate=45000, claimed_at=ago(66),
                  plan="Clamp and replace the burst section; drain the road.")
        up = after("after repair", 31.4835, 74.3239)
        self.step("AG-LHR005", "fixed", 45, "ngo_lahore", "Spent Rs 42,000", status="fixed", spent=42000,
                  proof=up["name"], proof_pub=up["pub_name"], fixed_at=ago(45))
        self.step("AG-LHR005", "confirmed", 40, "reviewer", "Site visited, road dry, no leak.",
                  status="confirmed", recheck_note="Site visited, road dry, no leak.", confirmed_at=ago(40))
        for d in (6, 4):
            db.execute("INSERT INTO followups(report_id, round, verdict, voter, at) "
                       "SELECT id, 0, 'working', ?, ? FROM reports WHERE code=?",
                       (secrets.token_hex(16), ago(d), "AG-LHR005"))

        leak("AG-LHR006", 20, 31.53900, 74.32700, "Shadman Market, back lane",
             "Standing water for days, smells of sewage.", spread=1)
        self.step("AG-LHR006", "approved", 19, "reviewer", "sewage", status="reviewed", cause="sewage", route="open")
        self.step("AG-LHR006", "claimed", 17, "ngo_lahore", "Estimate Rs 18,000", status="assigned",
                  ngo_id=ids["ngo_lahore"], estimate=18000, claimed_at=ago(17),
                  plan="Clear the blocked drain and repair the broken cover.")
        up = after("after repair", 31.539, 74.327)
        self.step("AG-LHR006", "fixed", 1, "ngo_lahore", "Spent Rs 16,500", status="fixed", spent=16500,
                  proof=up["name"], proof_pub=up["pub_name"], fixed_at=ago(1))

        leak("AG-LHR007", 3, 31.56800, 74.31100, "Anarkali Bazaar", "Water on the road.", spread=1)
        self.step("AG-LHR007", "rejected", 2, "reviewer", "Rainwater after a storm; no leak found.", status="rejected")

        source("AG-THR001", 8, 24.74000, 69.79900, "Hand pump, village north of Mithi", "Water tastes very salty.",
               source_type="hand_pump", ph=7.9, tds=2600, turbidity=3)
        self.step("AG-THR001", "approved", 7, "reviewer", status="reviewed", route="open")
        source("AG-THR002", 30, 24.69900, 70.17900, "Community well, Islamkot area",
               "Children have yellow marks on their teeth.", source_type="well", tds=1400, field_test="fluoride")
        self.step("AG-THR002", "approved", 29, "reviewer", status="reviewed", route="open")
        self.step("AG-THR002", "claimed", 25, "ngo_thar", "Estimate Rs 120,000", status="assigned",
                  ngo_id=ids["ngo_thar"], estimate=120000, claimed_at=ago(25),
                  plan="Install a fluoride removal filter at the community tap, train two caretakers, and retest monthly.")
        for amount, d in ((20000, 20), (15000, 12), (1000, 2), (5000, 1)):
            db.execute("INSERT INTO pledges(report_id, amount, at) SELECT id, ?, ? FROM reports WHERE code=?",
                       (amount, ago(d), "AG-THR002"))
            security.log("pledge", "AG-THR002", f"Rs {amount}", actor="public", at=ago(d), db=db)
        source("AG-THR003", 5, 24.46600, 69.58300, "Hand pump on Diplo road", "", source_type="hand_pump",
               ph=7.2, tds=650, turbidity=2)
        self.step("AG-THR003", "approved", 4, "reviewer", status="reviewed", route="open")
        source("AG-THR004", 40, 25.11700, 70.25700, "Well near Chachro", "Water is cloudy after rain.",
               source_type="well", tds=1100, turbidity=7)
        self.step("AG-THR004", "approved", 39, "reviewer", status="reviewed", route="open")
        self.step("AG-THR004", "claimed", 36, "ngo_thar", "Estimate Rs 30,000", status="assigned",
                  ngo_id=ids["ngo_thar"], estimate=30000, claimed_at=ago(36),
                  plan="Raise and seal the well head, add a cover, and fit a sand filter.")
        level, reasons = risk.screen_water(7.4, 900, 2, "none")
        up = after("well after repair", 25.117, 70.257)
        self.step("AG-THR004", "fixed", 14, "ngo_thar", "Spent Rs 27,000", status="fixed", spent=27000,
                  proof=up["name"], proof_pub=up["pub_name"], fixed_at=ago(14),
                  retest=json.dumps({"ph": 7.4, "tds": 900, "turbidity": 2, "field_test": "none",
                                     "level": level, "reasons": reasons}))
        self.step("AG-THR004", "confirmed", 10, "reviewer", "Retest readings checked; well head sealed.",
                  status="confirmed", recheck_note="Retest readings checked; well head sealed.", confirmed_at=ago(10))
        source("AG-THR005", 0, 24.73300, 69.80000, "Tap in Mithi town", "", source_type="tap", ph=6.2)
        db.commit()

    # --------------------------------------------------- campaigns & social demo
    def demo(self):
        db = self.db
        if db.execute("SELECT 1 FROM meta WHERE key='demo_seed_v2'").fetchone():
            print("The social feed demo data is already present.")
            return False
        A = lambda name, lat, lng, r: {"name": name, "lat": lat, "lng": lng, "radius_km": r}  # noqa: E731

        # ---- organisations (all fictional) and matching profiles
        for username, org in [("ngo_green", "Saaf Lahore Collective (demo)"),
                              ("ngo_karachi", "Karachi Clean Streets Network (demo)"),
                              ("ngo_trees", "Indus Green Futures (demo)")]:
            self.account(username, "ngo", org, days=50)
        self.verify("ngo_green", "DEMO-PB-2207", "Punjab charity registration authority (demo)",
                    "Demo only: official donation page on the collective's own website (example.org/saaf-lahore)", 48)
        self.verify("ngo_karachi", "DEMO-SD-3391", "Sindh charity registration authority (demo)",
                    "Demo only: Bank account 'Karachi Clean Streets Network', IBAN PK00 DEMO 0000 0000 0000 0002", 47)
        self.verify("ngo_trees", "DEMO-SD-4410", "Sindh charity registration authority (demo)",
                    "Demo only: official donation page on the organisation's website (example.org/indus-green)", 46)
        self.account("authority_lhr", "authority", "City Water and Sanitation Office, Lahore (demo)", days=50)
        self.profile("ngo_lahore", "Lahore", [A("Lahore", 31.5204, 74.3587, 30)],
                     ["water_leak", "waterlogging", "drainage", "contamination"], 4, 0.82, 14,
                     "Fixing leaks and drains with neighbourhood committees.",
                     "Fictional sample NGO for the AquaGuard demo.")
        self.profile("ngo_thar", "Mithi, Tharparkar", [A("Tharparkar", 24.74, 69.80, 120)],
                     ["hand_pump", "contamination", "sanitation"], 3, 0.88, 22,
                     "Hand pumps, wells and water testing across Thar.",
                     "Fictional sample NGO for the AquaGuard demo.")
        self.profile("ngo_new", "Karachi", [A("Karachi", 24.8607, 67.0011, 30)], ["welfare", "garbage"], 2, 0.6, 3,
                     "Community welfare drives.", "Fictional sample NGO, not verified yet.")
        self.profile("ngo_green", "Lahore", [A("Lahore", 31.5204, 74.3587, 25)],
                     ["cleanup", "garbage", "plantation"], 5, 0.9, 31,
                     "Neighbourhood cleanups, waste bins and green spaces.", "Fictional demo NGO.")
        self.profile("ngo_karachi", "Karachi", [A("Karachi", 24.8607, 67.0011, 35)],
                     ["garbage", "cleanup", "drainage", "sanitation"], 4, 0.78, 12,
                     "Cleaner streets, one block at a time.", "Fictional demo NGO.")
        self.profile("ngo_trees", "Hyderabad", [A("Hyderabad", 25.3960, 68.3578, 60), A("Lahore", 31.5204, 74.3587, 25)],
                     ["plantation", "cleanup", "welfare"], 4, 0.85, 18,
                     "Planting native trees with schools and communities.", "Fictional demo NGO.")
        self.profile("authority_lhr", "Lahore", [A("Lahore", 31.5204, 74.3587, 30)],
                     ["water_leak", "waterlogging", "drainage"], 20, 0.8, 0,
                     "Demo government office account.", "Fictional demo authority account.")

        # ---- people (fictional)
        citizen = self.account("citizen", "citizen", display="Ayesha (demo citizen)", city="Lahore", days=30)
        db.execute("UPDATE users SET interests=?, skills=? WHERE id=?",
                   (json.dumps(["water", "garbage", "environment"]), "photography, teaching", citizen))
        crowd = [self.account(f"demo_person_{i:02d}", "citizen", display=f"Demo supporter {i}",
                              city=("Lahore" if i % 3 else "Karachi"), days=25, keep_password=False)
                 for i in range(1, 41)]
        db.commit()

        # ---- reports that went through the real agent workflow
        thr = self.report("AG-THR006", 9, "hand_pump", "issue", 24.8212, 69.9054,
                          "Hand pump at the village well, east of Mithi",
                          "The community hand pump has given no water for three weeks; the handle is loose and families "
                          "walk 2 km for water. Children miss school to fetch it.",
                          photo=demo_photo("handpump-school"), public=1, user=crowd[0], spread=2,
                          photo_credit=credit("handpump-school"))
        khi = self.report("AG-KHI001", 8, "garbage", "issue", 24.9180, 67.0971,
                          "Market road, Gulshan-e-Iqbal, Karachi",
                          "Garbage is dumped along the market road every day because there are no bins. "
                          "It blocks half the road and smells; flies everywhere.",
                          photo=demo_photo("garbage-karachi"), public=1, user=crowd[1], spread=3, blocked=1,
                          photo_credit=credit("garbage-karachi"))
        lhr8 = self.report("AG-LHR008", 7, "drainage", "issue", 31.4920, 74.2950, "Street drain, Samanabad, Lahore",
                           "The street drain is choked with plastic and silt. Dirty water overflows into homes "
                           "after every rain and mosquitoes breed in it for weeks.",
                           photo=demo_photo("drain-blocked"), public=1, user=crowd[2], spread=2,
                           photo_credit=credit("drain-blocked"))
        lhr10 = self.report("AG-LHR010", 5, "water_leak", "leak", 31.4700, 74.3640, "Ferozepur Road service lane",
                            "A supply line has been leaking into the service lane for days; the road is breaking up.",
                            photo=sample_photo(True, "Ferozepur Road"), user=crowd[3], spread=2, blocked=1)
        khi2 = self.report("AG-KHI002", 3, "sanitation", "issue", 24.8790, 67.0640,
                           "Community toilet block, Lyari, Karachi",
                           "The community toilet block has been locked for two months because the septic tank is "
                           "full and the doors are broken. Families now use the open plot behind the school.",
                           photo=sample_photo(False, "toilet block"), user=crowd[4], spread=2)
        for rid, days in ((thr, 9), (khi, 8), (lhr8, 7), (lhr10, 5), (khi2, 3)):
            if rid:
                self.run_agent("intake", days - 0.02 * 1, report_id=rid)

        def approve(code, days, route, authority=None):
            self.step(code, "approved", days, "reviewer", f"route {route}", status="reviewed", route=route,
                      photo_public=db.execute("SELECT photo_public FROM reports WHERE code=?", (code,)).fetchone()[0],
                      authority_name=authority)

        for code, days in (("AG-THR006", 8.5), ("AG-KHI001", 7.5), ("AG-LHR008", 6.5), ("AG-KHI002", 2.5)):
            approve(code, days, "ngo")
            self.run_agent("match", days - 0.05, report_id=self.rid(code))
        approve("AG-LHR010", 4.5, "gov", "City water and sanitation agency (WASA) or the local municipal committee")
        self.run_agent("authority", 4.45, report_id=self.rid("AG-LHR010"))
        self.step("AG-LHR010", "work_started", 3, "authority_lhr", "Crew sent to excavate the line",
                  status="assigned", started_at=ago(3))
        db.execute("INSERT INTO updates(report_id, author_id, kind, body, created) VALUES(?,?,?,?,?)",
                   (self.rid("AG-LHR010"), self.uid("authority_lhr"), "update",
                    "Crew on site: the leaking joint is found and the replacement pipe section is ordered.", ago(2)))

        def accept(code, username, days, plan, estimate):
            rid_ = self.rid(code)
            offer = db.execute("SELECT * FROM offers WHERE report_id=? AND status='offered'", (rid_,)).fetchone()
            uid = self.uid(username)
            if offer is None or offer["ngo_id"] != uid:
                print(f"  note: {code} was offered to someone else; giving it to {username} for the demo.")
                db.execute("UPDATE offers SET status='withdrawn' WHERE report_id=? AND status='offered'", (rid_,))
                cur = db.execute("INSERT INTO offers(report_id, ngo_id, rank, score, breakdown, explanation, created) "
                                 "VALUES(?,?,1,80,'{}','[]',?)", (rid_, uid, ago(days)))
                offer = db.execute("SELECT * FROM offers WHERE id=?", (cur.lastrowid,)).fetchone()
            db.execute("UPDATE offers SET status='accepted', responded_at=? WHERE id=?", (ago(days), offer["id"]))
            self.step(code, "offer_accepted", days, username, f"budget Rs {estimate:,}", status="accepted",
                      ngo_id=uid, plan=plan, estimate=estimate, claimed_at=ago(days))
            return rid_

        # ---- campaigns
        def campaign(code, username, category, headline, caption, problem, plan, budget, target, place, lat, lng,
                     photos, days, report_id=None, roles=(), event=None, timeline=(), eligibility=None, safety=None,
                     photo_credit=None, status="live"):
            uid = self.uid(username)
            ups = [self.save(demo_photo(p), lat, lng)["pub_name"] for p in photos]
            ev = event or (None, None, None)
            cur = db.execute(
                """INSERT INTO campaigns(code, report_id, ngo_id, category, headline, caption, problem, plan, budget,
                     funding_target, volunteer_target, timeline, place, lat, lng, event_date, event_start, event_end,
                     eligibility, safety, photos, credit, status, created, submitted_at, approved_at, approved_by,
                     published_at, ai_engine, demo)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)""",
                (code, report_id, uid, category, headline, caption, problem, plan, json.dumps(budget), target,
                 sum(s for _, s, _q in roles), json.dumps([{"when": w, "what": x} for w, x in timeline]),
                 place, round(lat, 3), round(lng, 3), ev[0], ev[1], ev[2], eligibility, safety, json.dumps(ups),
                 photo_credit, status, ago(days + 1), ago(days + 0.6), ago(days + 0.3), "reviewer", ago(days), "local"))
            cid = cur.lastrowid
            for role, slots, q in roles:
                db.execute("INSERT INTO volunteer_roles(campaign_id, role, slots, qualified_only) VALUES(?,?,?,?)",
                           (cid, role, slots, int(q)))
            security.log("campaign_created", code, "demo", actor=username, at=ago(days + 1), db=db)
            security.log("campaign_submitted", code, headline, actor=username, at=ago(days + 0.6), db=db)
            security.log("campaign_approved", code, headline, actor="reviewer", at=ago(days + 0.3), db=db)
            security.log("campaign_published", code, headline, actor=username, at=ago(days), db=db)
            if report_id:
                db.execute("UPDATE reports SET status='funding' WHERE id=? AND status='accepted'", (report_id,))
            return cid

        def give(cid, code, amounts, start_days):
            for i, amount in enumerate(amounts):
                person = crowd[(i * 7 + cid) % len(crowd)]
                db.execute("INSERT INTO donations(campaign_id, user_id, amount, nonce, created) VALUES(?,?,?,?,?)",
                           (cid, person, amount, secrets.token_hex(16), ago(start_days * (1 - i / (len(amounts) + 1)))))
            security.log("donation", code, f"{len(amounts)} simulated demo donations", actor="seed", db=db)

        def join(cid, role, people, status="approved"):
            role_id = db.execute("SELECT id FROM volunteer_roles WHERE campaign_id=? AND role=?", (cid, role)).fetchone()[0]
            for person in people:
                db.execute("INSERT OR IGNORE INTO volunteer_signups(campaign_id, role_id, user_id, status, created, "
                           "decided_at) VALUES(?,?,?,?,?,?)", (cid, role_id, person, status, ago(2), ago(1)))

        def likes(target, tid, people):
            for person in people:
                db.execute("INSERT OR IGNORE INTO reactions(user_id, target, target_id, kind, created) VALUES(?,?,?,?,?)",
                           (person, target, tid, "like", ago(1)))

        safety_std = ("Gloves, masks and bags are provided; wear closed shoes. Do not pick up sharp, medical or "
                      "chemical waste: report it to the team leader.")

        # A. Hand pump restoration, Tharparkar (donations + a few qualified volunteers)
        rid_thr = accept("AG-THR006", "ngo_thar", 7,
                         "Inspect and repair the hand pump (cylinder, washers, rods and handle), test the water before "
                         "reuse, and train two caretakers from the village.", 85000)
        c_a = campaign(
            "CMP-THAR01", "ngo_thar", "hand_pump", "One village. One pump. A better tomorrow.",
            "The village's only hand pump east of Mithi has given no water for three weeks. Help us repair it, "
            "test the water and train two local caretakers to keep it running.",
            "A reviewer-checked report of a broken hand pump at the village well east of Mithi: it has given no "
            "water for three weeks and families walk 2 km for water.",
            "Inspect and repair the hand pump (cylinder, washers, rods and handle), test the water before reuse, "
            "and train two caretakers from the village.",
            [{"item": "Replacement cylinder, washers and rods", "amount": 42000},
             {"item": "Mechanic and labour (3 days)", "amount": 18000},
             {"item": "Water quality test (laboratory)", "amount": 9000},
             {"item": "Caretaker training and toolkit", "amount": 16000}],
            85000, "Village well east of Mithi, Tharparkar", 24.8212, 69.9054, ["handpump-field"], 6,
            report_id=rid_thr, roles=[("technical", 2, True), ("awareness", 6, False)],
            event=(next_sunday(1), "08:00", "13:00"),
            timeline=[("Week 1", "Inspection and parts ordered"), ("Week 2", "Repair and water test"),
                      ("Week 3", "Caretaker training and handover")],
            eligibility="Technical team: qualified hand pump mechanics only. Awareness team: 18 or older.",
            safety="Technical work is supervised by the society's engineer. Awareness volunteers stay away from "
                   "the open well.", photo_credit=credit("handpump-field"))
        give(c_a, "CMP-THAR01", [5000, 1000, 2500, 10000, 500, 15000, 3000, 1000, 6000, 2000, 500, 5500], 6)
        join(c_a, "awareness", crowd[5:9])
        likes("campaign", c_a, crowd[:23])

        # B. Community cleanup drive, Lahore (volunteers + funding), the NGO's own campaign
        c_b = campaign(
            "CMP-LHR01", "ngo_green", "cleanup", "Cleaner streets for Lahore",
            "Help us clean Greater Iqbal Park, install waste bins at its gates, and keep our neighbourhood healthy.",
            "Litter collects along the paths and lawns of Greater Iqbal Park and around its gates, where there are "
            "too few bins.",
            "A supervised Sunday cleanup with volunteers, followed by six new bins at the park gates and a pickup "
            "agreed with the waste collection service.",
            [{"item": "Six steel waste bins with stands", "amount": 48000},
             {"item": "Gloves, bags, rakes and first-aid kits", "amount": 15000},
             {"item": "Transport for collected waste", "amount": 12000}],
            75000, "Greater Iqbal Park, Lahore", 31.5925, 74.3095, ["park-minar", "minar-road"], 1.2,
            roles=[("cleanup", 20, False), ("awareness", 4, False), ("documentation", 3, False),
                   ("logistics", 3, False)],
            event=(next_sunday(2), "09:00", "12:00"),
            timeline=[("Before the drive", "Volunteer briefing and supplies"), ("Drive day", "Cleanup, 9:00 to 12:00"),
                      ("Two weeks later", "Bins installed at the gates")],
            eligibility="Everyone welcome; under 16 with a parent or guardian.", safety=safety_std,
            photo_credit=credit("park-minar"))
        give(c_b, "CMP-LHR01", [5000, 2000, 1000, 10000, 500, 3000, 7500, 1000, 4000, 2500, 6000, 5500], 1.2)
        join(c_b, "cleanup", crowd[10:26])
        join(c_b, "awareness", crowd[26:28])
        join(c_b, "documentation", [citizen] + crowd[28:29])
        join(c_b, "logistics", crowd[29:31])
        likes("campaign", c_b, crowd[:40] + [citizen])

        # C. Garbage-bin installation, Karachi (donation-based)
        rid_khi = accept("AG-KHI001", "ngo_karachi", 6,
                         "Clear the dump with the municipal collection service, install eight covered bins along the "
                         "market road, and agree a daily pickup with shopkeepers.", 120000)
        c_c = campaign(
            "CMP-KHI01", "ngo_karachi", "garbage", "Our streets deserve better.",
            "Garbage piles up along this Gulshan-e-Iqbal market road because there are no bins. Help us install "
            "eight covered bins and set up a daily pickup with shopkeepers.",
            "A reviewer-checked report: garbage is dumped daily along the market road in Gulshan-e-Iqbal, blocking "
            "half the road, because there are no bins.",
            "Clear the dump with the municipal collection service, install eight covered bins along the market road, "
            "and agree a daily pickup with shopkeepers.",
            [{"item": "Eight covered street bins", "amount": 88000}, {"item": "Installation and concrete bases", "amount": 20000},
             {"item": "Signs and shopkeeper meetings", "amount": 12000}],
            120000, "Market road, Gulshan-e-Iqbal, Karachi", 24.9180, 67.0971, ["garbage-karachi"], 4,
            report_id=rid_khi, roles=[("awareness", 6, False), ("logistics", 4, False)],
            event=(next_sunday(3), "10:00", "13:00"),
            timeline=[("Week 1", "Dump cleared with the municipal service"), ("Week 2", "Bins installed"),
                      ("Month 2", "Pickup schedule reviewed with shopkeepers")],
            eligibility="18 or older.", safety=safety_std, photo_credit=credit("garbage-karachi"))
        give(c_c, "CMP-KHI01", [5000, 2500, 10000, 1000, 7500, 3000, 500, 8000], 4)
        likes("campaign", c_c, crowd[2:17])
        db.execute("INSERT INTO updates(campaign_id, author_id, kind, body, created) VALUES(?,?,?,?,?)",
                   (c_c, self.uid("ngo_karachi"), "update",
                    "We met the market association: 14 shopkeepers agreed to the daily pickup schedule.", ago(1.5)))

        # D. Blocked drainage, Lahore (volunteers + tools), work under way
        rid_lhr = accept("AG-LHR008", "ngo_lahore", 5,
                         "Clear the choked street drain with residents, repair two broken grates, and arrange "
                         "removal of the silt with the municipal service.", 40000)
        c_d = campaign(
            "CMP-LHR02", "ngo_lahore", "drainage", "Clear drains, healthier streets.",
            "A choked street drain in Samanabad overflows into homes after every rain. Join residents to clear it, "
            "and help fund two new grates and proper removal of the silt.",
            "A reviewer-checked report: the street drain in Samanabad is choked with plastic and silt and overflows "
            "into homes after rain.",
            "Clear the choked street drain with residents, repair two broken grates, and arrange removal of the silt "
            "with the municipal service.",
            [{"item": "Two cast-iron grates", "amount": 22000}, {"item": "Tools, boots and gloves", "amount": 10000},
             {"item": "Silt removal transport", "amount": 8000}],
            40000, "Samanabad, Lahore", 31.4920, 74.2950, ["drain-blocked"], 3, report_id=rid_lhr,
            roles=[("cleanup", 10, False), ("hazardous", 2, True), ("logistics", 3, False)],
            event=(next_sunday(1), "08:00", "11:00"),
            timeline=[("Saturday", "Residents' meeting"), ("Sunday", "Drain clearing"), ("Next week", "Grates fitted")],
            eligibility="18 or older. Hazardous waste team: trained people only.",
            safety="Boots and gloves are required and provided. Only the trained team handles sludge and any sharp "
                   "objects.", photo_credit=credit("drain-blocked"))
        give(c_d, "CMP-LHR02", [2000, 5000, 1000, 3000, 7000, 2500, 5500], 3)
        join(c_d, "cleanup", crowd[31:38])
        likes("campaign", c_d, crowd[5:14])

        # E. Tree plantation, Hyderabad (volunteer-led)
        c_e = campaign(
            "CMP-HYD01", "ngo_trees", "plantation", "Plant today. Shade tomorrow.",
            "Join us to plant 300 native saplings along school roads in Hyderabad, and help pay for tree guards and "
            "a year of watering.",
            "Many school roads in Hyderabad have no shade trees, and summer heat makes the walk to school hard.",
            "Plant 300 native saplings (neem, sukhchain and jamun) with three schools, fit tree guards, and pay a "
            "local caretaker to water them for a year.",
            [{"item": "300 native saplings", "amount": 24000}, {"item": "Tree guards", "amount": 21000},
             {"item": "Watering caretaker for 12 months", "amount": 15000}],
            60000, "School roads, Latifabad, Hyderabad", 25.3690, 68.3720, ["tree-road"], 2,
            roles=[("plantation", 30, False), ("documentation", 4, False), ("logistics", 6, False)],
            event=(next_sunday(3), "08:00", "11:00"),
            timeline=[("Week 1", "Sites agreed with schools"), ("Planting day", "300 saplings planted"),
                      ("12 months", "Watering and survival check")],
            eligibility="Everyone welcome; students with a teacher.", safety=safety_std,
            photo_credit=credit("tree-road"))
        give(c_e, "CMP-HYD01", [3000, 1000, 5000, 2500, 10000, 4000, 2000, 1500, 6000, 6000], 2)
        join(c_e, "plantation", crowd[0:14])
        join(c_e, "logistics", crowd[14:16], status="applied")
        likes("campaign", c_e, crowd[8:30])

        # ---- the demo citizen's own activity
        db.execute("INSERT INTO donations(campaign_id, user_id, amount, nonce, created) VALUES(?,?,?,?,?)",
                   (c_a, citizen, 1000, secrets.token_hex(16), ago(2)))
        db.execute("INSERT INTO donations(campaign_id, user_id, amount, nonce, created) VALUES(?,?,?,?,?)",
                   (c_b, citizen, 500, secrets.token_hex(16), ago(1)))
        db.execute("INSERT OR IGNORE INTO reactions(user_id, target, target_id, kind, created) VALUES(?,?,?,?,?)",
                   (citizen, "campaign", c_c, "save", ago(1)))
        db.execute("INSERT OR IGNORE INTO follows(user_id, org_id, created) VALUES(?,?,?)",
                   (citizen, self.uid("ngo_green"), ago(5)))
        for tid, person, body in [(c_b, crowd[3], "Count me in for Sunday! Will bring two friends."),
                                  (c_a, crowd[6], "Good to see a water test planned before people use it again."),
                                  (c_c, crowd[9], "The shopkeepers on our side of the road will help too.")]:
            db.execute("INSERT INTO comments(user_id, target, target_id, body, created) VALUES(?,?,?,?,?)",
                       (person, "campaign", tid, body, ago(0.5)))
        for rid_, n in ((thr, 12), (khi, 9), (lhr8, 15)):
            if rid_:
                for person in crowd[:n]:
                    db.execute("INSERT OR IGNORE INTO reactions(user_id, target, target_id, kind, created) "
                               "VALUES(?,?,?,?,?)", (person, "report", rid_, "support", ago(3)))
        db.execute("INSERT INTO updates(campaign_id, author_id, kind, body, created) VALUES(?,?,?,?,?)",
                   (c_a, self.uid("ngo_thar"), "update",
                    "Our mechanic inspected the pump: the cylinder and washers are worn out and the handle pin is "
                    "broken. Parts are ordered.", ago(3)))

        # A fresh report from the demo citizen, analysed by the agent and waiting for review.
        new = self.report("AG-LHR009", 0.1, "water_leak", "leak", 31.5161, 74.3426, "Jail Road near the underpass",
                          "Clean water is spraying from a rusted pipe beside the footpath since this morning. "
                          "The footpath is flooded and people walk on the road.",
                          photo=demo_photo("pipe-leak"), user=citizen, spread=2, blocked=1,
                          photo_credit=credit("pipe-leak"))
        if new:
            self.run_agent("intake", 0.09, report_id=new)

        db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('demo_seed_v2', ?)", (ago(0),))
        db.commit()
        return True

    # ------------------------------------------ decentralised resolution demo
    def demo_v3(self):
        """Citizen-led and government-led examples that go through the real automatic path
        (routine and low-risk, so no central review). Add-only, like the rest of the seed."""
        db = self.db
        if db.execute("SELECT 1 FROM meta WHERE key='demo_seed_v3'").fetchone():
            print("The decentralised resolution demo data is already present.")
            return False
        citizen = self.uid("citizen")
        if citizen is None:
            return False
        self.app.config["AUTO_APPROVE"] = True
        park = self.report("AG-LHR020", 2, "cleanup", "issue", 31.5438, 74.3360, "Race Course Park, Lahore",
                           "Plastic bottles and wrappers are littered all over the park lawns near the walking track. "
                           "We need volunteers to clean it up this weekend.",
                           photo=demo_photo("park-minar"), user=citizen, spread=2, photo_credit=credit("park-minar"))
        trees = self.report("AG-LHR021", 1, "plantation", "issue", 31.4805, 74.3239,
                            "Road to the girls' school, Model Town, Lahore",
                            "There are no shade trees on the road to the girls' school. Neighbours want to plant "
                            "saplings and water them.", photo=demo_photo("tree-road"), user=citizen, spread=2,
                            photo_credit=credit("tree-road"))
        leak = self.report("AG-RWP001", 1, "water_leak", "leak", 33.5970, 73.0470, "Murree Road, Rawalpindi",
                           "A burst supply pipe beside Murree Road has been leaking for two days and the water "
                           "is damaging the road.", photo=demo_photo("pipe-leak", mirror=True), user=citizen,
                           spread=2, blocked=1, photo_credit=credit("pipe-leak"))
        for rid, days in ((park, 1.98), (trees, 0.98), (leak, 0.97)):
            if rid:
                self.run_agent("intake", days, report_id=rid)
        if leak and db.execute("SELECT status FROM reports WHERE id=?", (leak,)).fetchone()[0] == "analyzed":
            # Faces in the photo: a reviewer checked the blurred copy, then the case went to the authority.
            name = "City water and sanitation agency (WASA) or the local municipal committee"
            self.step("AG-RWP001", "approved", 0.9, "reviewer", "government-led after checking the blurred photo",
                      status="reviewed", pathway="government", route="gov", photo_public=1, authority_name=name)
            self.run_agent("authority", 0.89, report_id=leak)
        if park:
            r = db.execute("SELECT * FROM reports WHERE id=?", (park,)).fetchone()
            if r["status"] == "analyzed":           # e.g. faces were blurred: a reviewer checked it
                self.step("AG-LHR020", "approved", 1.9, "reviewer", "citizen-led after checking the blurred photo",
                          status="reviewed", pathway="citizen", route="open", photo_public=1)
            r = db.execute("SELECT * FROM reports WHERE id=?", (park,)).fetchone()
            supplies = [{"item": "Pairs of gloves", "qty": 30, "unit": "pairs", "have": 5},
                        {"item": "Garbage bags", "qty": 50, "unit": "bags", "have": 0},
                        {"item": "Rakes or brooms", "qty": 5, "unit": "pieces", "have": 2},
                        {"item": "First-aid kit", "qty": 1, "unit": "kits", "have": 0}]
            event = (date.today() + timedelta(days=(5 - date.today().weekday()) % 7 or 7)).isoformat()
            cur = db.execute(
                """INSERT INTO campaigns(code, report_id, ngo_id, category, headline, caption, problem, plan, budget,
                     funding_target, volunteer_target, timeline, place, lat, lng, event_date, event_start, event_end,
                     eligibility, safety, photos, credit, status, created, published_at, ai_engine, demo,
                     organizer_kind, supplies)
                   VALUES(?,?,?,?,?,?,?,?,'[]',0,20,'[]',?,?,?,?,?,?,?,?,?,?, 'live', ?, ?, 'local', 1, 'citizen', ?)""",
                ("CMP-PARK20", park, citizen, "cleanup", "Don't just wish for change. Be the change.",
                 "Plastic bottles and wrappers cover the lawns of Race Course Park. Help us find 20 volunteers and "
                 "collect 30 pairs of gloves, 50 garbage bags and 5 rakes. We don't need money. We need you.",
                 f"A citizen report of litter at {r['place']}: {r['description']}",
                 "Clean the lawns in teams of five with a team leader, sort plastic for recycling, and hand the "
                 "bags to the municipal waste service.", r["place"], round(r["lat"], 3), round(r["lng"], 3),
                 event, "08:00", "11:00", "Anyone 16 or older; younger volunteers with a parent or guardian.",
                 "Gloves and masks provided; closed shoes; no handling of sharp, medical or chemical waste.",
                 json.dumps([r["photo_pub"]] if r["photo_pub"] else []), r["credit"], ago(1.5), ago(1.4),
                 json.dumps(supplies)))
            cid = cur.lastrowid
            db.execute("INSERT INTO volunteer_roles(campaign_id, role, slots, qualified_only) VALUES(?, 'cleanup', 18, 0)",
                       (cid,))
            db.execute("INSERT INTO volunteer_roles(campaign_id, role, slots, qualified_only) VALUES(?, 'logistics', 2, 0)",
                       (cid,))
            self.step("AG-LHR020", "organizer_joined", 1.5, "citizen", "Ayesha (demo citizen) leads a community campaign",
                      status="funding", organizer_id=citizen, claimed_at=ago(1.5))
            security.log("campaign_created", "CMP-PARK20", "Community campaign (demo)", actor="citizen", at=ago(1.5), db=db)
            security.log("campaign_published", "CMP-PARK20", "Published by the organiser: no money and no hazardous "
                         "work, so no central approval needed", actor="citizen", at=ago(1.4), db=db)
            role_id = db.execute("SELECT id FROM volunteer_roles WHERE campaign_id=? AND role='cleanup'", (cid,)).fetchone()[0]
            crowd = [self.uid(f"demo_person_{i:02d}") for i in range(1, 41)]
            for person in [p for p in crowd if p][5:13]:
                db.execute("INSERT OR IGNORE INTO volunteer_signups(campaign_id, role_id, user_id, status, created) "
                           "VALUES(?,?,?, 'applied', ?)", (cid, role_id, person, ago(1)))
            for person, item, qty in ((crowd[13], "Pairs of gloves", 10), (crowd[14], "Garbage bags", 30),
                                      (crowd[15], "First-aid kit", 1)):
                if person:
                    db.execute("INSERT INTO supply_pledges(campaign_id, user_id, item, qty, created) VALUES(?,?,?,?,?)",
                               (cid, person, item, qty, ago(0.8)))
            security.log("supply_pledge", "CMP-PARK20", "3 demo supply pledges", actor="seed", db=db)
        self.app.config["AUTO_APPROVE"] = False
        db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('demo_seed_v3', ?)", (ago(0),))
        db.commit()
        return True


def main():
    reset = "--reset" in sys.argv
    db_file = DATA / "aquaguard.db"
    if reset:
        for f in (db_file, DATA / "aquaguard.db-wal", DATA / "aquaguard.db-shm"):
            if f.exists():
                f.unlink()
        for f in list((DATA / "uploads").glob("*.jpg")) + list((DATA / "reports").glob("*.pdf")):
            f.unlink()
        (DATA / "demo_accounts.txt").unlink(missing_ok=True)
        print("Old data deleted.")

    app = create_app()
    # The scripted history below records people's decisions itself, so the agent's automatic
    # approval of routine reports is off for it (demo_v3 turns it on for its own examples).
    app.config.update(AGENT_SYNC=True, AUTO_APPROVE=False,
                      AI_ENGINE="local" if "--claude" not in sys.argv else "claude")
    with app.app_context():
        db = get_db()
        seeder = Seeder(app, db)
        if not db.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
            seeder.legacy()
            print("Original sample reports created.")
        added = seeder.demo()
        db.commit()
        if seeder.demo_v3():
            print("Citizen-led and government-led demo cases added (AG-LHR020, AG-LHR021, AG-RWP001).")
        db.commit()

    out = DATA / "demo_accounts.txt"
    if seeder.passwords and os.environ.get("AQUAGUARD_DEMO_PASSWORD"):
        # Keep the shared password out of build logs.
        print("\nNew demo accounts (password: the AQUAGUARD_DEMO_PASSWORD value):")
        print("\n".join("  " + u for u in seeder.passwords))
    elif seeder.passwords:
        lines = [f"{u:<14} {p}" for u, p in seeder.passwords.items()]
        header = "" if out.exists() else "AquaGuard demo accounts (made-up data)\n\n"
        with out.open("a", encoding="utf-8") as fh:
            fh.write(header + "\n".join(lines) + "\n")
        print("\nNew demo accounts (username, password):")
        print("\n".join("  " + line for line in lines))
        print(f"\nSaved to {out}. Existing accounts keep their passwords. Do not share the instance folder.")
    if added:
        print("\nFictional NGOs, 5 demo campaigns, citizen posts and an AI-analysed report were added.")
    print("Start the app with: python run.py   then open http://127.0.0.1:5000")


if __name__ == "__main__":
    main()
