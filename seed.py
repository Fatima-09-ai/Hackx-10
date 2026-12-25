"""Create demo accounts and MADE-UP sample reports.

    python seed.py           first run
    python seed.py --reset   delete all data and start again

Every report created here is invented for the demo. Passwords are random; they
are printed and saved in instance/demo_accounts.txt (do not share that folder).
"""
import io
import json
import secrets
import sys
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from werkzeug.security import generate_password_hash

from aquaguard import ROOT, create_app, risk, vision
from aquaguard.db import get_db
from aquaguard.security import log

DATA = ROOT / "instance"


def ago(days, hours=0):
    return (datetime.now() - timedelta(days=days, hours=hours)).isoformat(timespec="seconds")


def sample_photo(wet, label):
    """A plain drawn picture clearly marked as a sample, not a real photo."""
    img = Image.new("RGB", (800, 600), (196, 205, 210))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 300, 800, 600], fill=(122, 120, 112))            # road
    d.rectangle([0, 270, 800, 300], fill=(160, 152, 140))            # kerb
    for x in range(40, 800, 160):
        d.rectangle([x, 120, x + 110, 270], fill=(176, 160, 142))    # buildings
    if wet:
        d.ellipse([140, 360, 660, 560], fill=(78, 98, 112))         # standing water
        d.ellipse([260, 400, 420, 450], fill=(150, 170, 182))       # reflection
    try:
        font = ImageFont.load_default(size=30)
    except TypeError:
        font = ImageFont.load_default()
    d.rectangle([0, 0, 800, 56], fill=(255, 255, 255))
    d.text((20, 12), f"SAMPLE PHOTO, MADE UP: {label}", fill=(20, 38, 45), font=font)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def main():
    reset = "--reset" in sys.argv
    db_file = DATA / "aquaguard.db"
    if reset:
        if db_file.exists():
            db_file.unlink()
        for f in (DATA / "uploads").glob("*.jpg"):
            f.unlink()
        print("Old data deleted.")

    app = create_app()
    with app.app_context():
        db = get_db()
        if db.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
            print("Data already exists. Run 'python seed.py --reset' to start again.")
            return

        # ---------------------------------------------------- accounts
        accounts = [
            ("reviewer", "reviewer", None),
            ("admin", "admin", None),
            ("ngo_lahore", "ngo", "Lahore Water Action Trust (sample)"),
            ("ngo_thar", "ngo", "Thar Clean Water Society (sample)"),
            ("ngo_new", "ngo", "New Hope Welfare (sample, unverified)"),
        ]
        passwords, ids = {}, {}
        for username, role, org in accounts:
            pw = secrets.token_urlsafe(9)
            passwords[username] = pw
            cur = db.execute("INSERT INTO users(username, pw, role, org, created) VALUES(?,?,?,?,?)",
                             (username, generate_password_hash(pw), role, org, ago(60)))
            ids[username] = cur.lastrowid
            log("user_created", detail=f"{username} ({role})", actor="seed", at=ago(60))
        for username, reg, authority, pay in [
            ("ngo_lahore", "SAMPLE-PB-0412", "Punjab charity registration authority (sample)",
             "Sample only: Bank account 'Lahore Water Action Trust', IBAN PK00 SAMP 0000 0000 0000 0001"),
            ("ngo_thar", "SAMPLE-SD-1187", "Sindh charity registration authority (sample)",
             "Sample only: donations page on the society's own website (example.org/donate)"),
        ]:
            db.execute("UPDATE users SET reg_no=?, authority=?, payment_info=?, verified_at=?, verified_by=? "
                       "WHERE id=?", (reg, authority, pay, ago(55), "admin", ids[username]))
            log("ngo_verified", detail=f"{username}: {reg}", actor="admin", at=ago(55))

        uploads = app.config["UPLOADS"]

        def add(code, days, kind, lat, lng, place, desc, **kw):
            photo = {}
            if kind == "leak":
                photo = vision.save_upload(sample_photo(True, place), uploads, lat, lng)
                level, reasons, _ = risk.score_leak(kw["spread"], kw.get("blocked", 0), kw.get("nearby", 0))
            else:
                level, reasons = risk.screen_water(kw.get("ph"), kw.get("tds"), kw.get("turbidity"),
                                                   kw.get("field_test", "none"))
            cur = db.execute(
                """INSERT INTO reports(code, created, kind, lat, lng, place, description, source_type,
                     photo, photo_pub, photo_hash, faces, clues, ph, tds, turbidity, field_test,
                     spread, blocked, level, reasons)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (code, ago(days), kind, lat, lng, place, desc, kw.get("source_type"),
                 photo.get("name"), photo.get("pub_name"), photo.get("hash"), photo.get("faces"),
                 json.dumps(["Sample data: made up for the demo."] + photo.get("clues", [])),
                 kw.get("ph"), kw.get("tds"), kw.get("turbidity"),
                 kw.get("field_test", "none") if kind == "quality" else None,
                 kw.get("spread"), kw.get("blocked"), level, json.dumps(reasons)))
            log("submitted", code, f"{kind}, {level}", actor="public", at=ago(days))
            return cur.lastrowid

        def step(code, action, days, actor, detail="", **values):
            if values:
                cols = ",".join(f"{k}=?" for k in values)
                db.execute(f"UPDATE reports SET {cols} WHERE code=?", (*values.values(), code))
            log(action, code, detail, actor=actor, at=ago(days))

        def after_photo(code, lat, lng):
            return vision.save_upload(sample_photo(False, "after repair"), uploads, lat, lng)

        # ---------------------------------------------- Lahore: leaks
        add("AG-LHR001", 12, "leak", 31.51650, 74.34830, "Main Boulevard, Gulberg",
            "Water bubbling from the road near the signal for a week.", spread=3, blocked=1)
        step("AG-LHR001", "approved", 11, "reviewer", "pipe", status="reviewed", cause="pipe", photo_public=1)
        step("AG-LHR001", "claimed", 9, "ngo_lahore", "Estimate Rs 85,000", status="assigned",
             ngo_id=ids["ngo_lahore"], estimate=85000, claimed_at=ago(9),
             plan="Replace about 6 m of cracked main with the town water office, then resurface the trench.")
        for amount, d in ((5000, 8), (2500, 6), (10000, 3)):
            db.execute("INSERT INTO pledges(report_id, amount, at) SELECT id, ?, ? FROM reports WHERE code=?",
                       (amount, ago(d), "AG-LHR001"))
            log("pledge", "AG-LHR001", f"Rs {amount}", actor="public", at=ago(d))

        add("AG-LHR002", 6, "leak", 31.57940, 74.30620, "Lower Mall, near the bus stop",
            "Pipe leaking along the footpath.", spread=2)
        step("AG-LHR002", "approved", 5, "reviewer", "pipe", status="reviewed", cause="pipe", photo_public=1)

        first = add("AG-LHR003", 2, "leak", 31.46970, 74.27280, "Johar Town, Block G",
                    "Small leak beside the park gate.", spread=1)
        add("AG-LHR004", 1, "leak", 31.46990, 74.27310, "Johar Town G-block market",
            "Leak near the park, getting bigger.", spread=2, nearby=1)
        db.execute("UPDATE reports SET dup_of=?, clues=? WHERE code='AG-LHR004'",
                   (first, json.dumps(["Sample data: made up for the demo.",
                                       "Possible duplicate: report AG-LHR003 is 37 m away."])))

        add("AG-LHR005", 70, "leak", 31.48350, 74.32390, "Model Town Link Road",
            "Main burst, road flooded.", spread=2, blocked=1)
        step("AG-LHR005", "approved", 69, "reviewer", "pipe", status="reviewed", cause="pipe", photo_public=1)
        step("AG-LHR005", "claimed", 66, "ngo_lahore", "Estimate Rs 45,000", status="assigned",
             ngo_id=ids["ngo_lahore"], estimate=45000, claimed_at=ago(66),
             plan="Clamp and replace the burst section; drain the road.")
        up = after_photo("AG-LHR005", 31.4835, 74.3239)
        step("AG-LHR005", "fixed", 45, "ngo_lahore", "Spent Rs 42,000", status="fixed", spent=42000,
             proof=up["name"], proof_pub=up["pub_name"], fixed_at=ago(45))
        step("AG-LHR005", "confirmed", 40, "reviewer", "Site visited, road dry, no leak.",
             status="confirmed", recheck_note="Site visited, road dry, no leak.", confirmed_at=ago(40))
        for d in (6, 4):
            db.execute("INSERT INTO followups(report_id, round, verdict, voter, at) "
                       "SELECT id, 0, 'working', ?, ? FROM reports WHERE code=?",
                       (secrets.token_hex(16), ago(d), "AG-LHR005"))

        add("AG-LHR006", 20, "leak", 31.53900, 74.32700, "Shadman Market, back lane",
            "Standing water for days, smells of sewage.", spread=1)
        step("AG-LHR006", "approved", 19, "reviewer", "sewage", status="reviewed", cause="sewage")
        step("AG-LHR006", "claimed", 17, "ngo_lahore", "Estimate Rs 18,000", status="assigned",
             ngo_id=ids["ngo_lahore"], estimate=18000, claimed_at=ago(17),
             plan="Clear the blocked drain and repair the broken cover.")
        up = after_photo("AG-LHR006", 31.539, 74.327)
        step("AG-LHR006", "fixed", 1, "ngo_lahore", "Spent Rs 16,500", status="fixed", spent=16500,
             proof=up["name"], proof_pub=up["pub_name"], fixed_at=ago(1))

        add("AG-LHR007", 3, "leak", 31.56800, 74.31100, "Anarkali Bazaar",
            "Water on the road.", spread=1)
        step("AG-LHR007", "rejected", 2, "reviewer", "Rainwater after a storm; no leak found.", status="rejected")

        # ------------------------------------- Tharparkar: water sources
        add("AG-THR001", 8, "quality", 24.74000, 69.79900, "Hand pump, village north of Mithi",
            "Water tastes very salty.", source_type="hand_pump", ph=7.9, tds=2600, turbidity=3)
        step("AG-THR001", "approved", 7, "reviewer", status="reviewed")

        add("AG-THR002", 30, "quality", 24.69900, 70.17900, "Community well, Islamkot area",
            "Children have yellow marks on their teeth.", source_type="well", tds=1400,
            field_test="fluoride")
        step("AG-THR002", "approved", 29, "reviewer", status="reviewed")
        step("AG-THR002", "claimed", 25, "ngo_thar", "Estimate Rs 120,000", status="assigned",
             ngo_id=ids["ngo_thar"], estimate=120000, claimed_at=ago(25),
             plan="Install a fluoride removal filter at the community tap, train two caretakers, and retest monthly.")
        for amount, d in ((20000, 20), (15000, 12), (1000, 2), (5000, 1)):
            db.execute("INSERT INTO pledges(report_id, amount, at) SELECT id, ?, ? FROM reports WHERE code=?",
                       (amount, ago(d), "AG-THR002"))
            log("pledge", "AG-THR002", f"Rs {amount}", actor="public", at=ago(d))

        add("AG-THR003", 5, "quality", 24.46600, 69.58300, "Hand pump on Diplo road",
            "", source_type="hand_pump", ph=7.2, tds=650, turbidity=2)
        step("AG-THR003", "approved", 4, "reviewer", status="reviewed")

        add("AG-THR004", 40, "quality", 25.11700, 70.25700, "Well near Chachro",
            "Water is cloudy after rain.", source_type="well", tds=1100, turbidity=7)
        step("AG-THR004", "approved", 39, "reviewer", status="reviewed")
        step("AG-THR004", "claimed", 36, "ngo_thar", "Estimate Rs 30,000", status="assigned",
             ngo_id=ids["ngo_thar"], estimate=30000, claimed_at=ago(36),
             plan="Raise and seal the well head, add a cover, and fit a sand filter.")
        level, reasons = risk.screen_water(7.4, 900, 2, "none")
        up = vision.save_upload(sample_photo(False, "well after repair"), uploads, 25.117, 70.257)
        step("AG-THR004", "fixed", 14, "ngo_thar", "Spent Rs 27,000", status="fixed", spent=27000,
             proof=up["name"], proof_pub=up["pub_name"], fixed_at=ago(14),
             retest=json.dumps({"ph": 7.4, "tds": 900, "turbidity": 2, "field_test": "none",
                                "level": level, "reasons": reasons}))
        step("AG-THR004", "confirmed", 10, "reviewer", "Retest readings checked; well head sealed.",
             status="confirmed", recheck_note="Retest readings checked; well head sealed.", confirmed_at=ago(10))

        add("AG-THR005", 0, "quality", 24.73300, 69.80000, "Tap in Mithi town",
            "", source_type="tap", ph=6.2)

        db.commit()

    lines = [f"{u:<11} {passwords[u]}" for u, _, _ in accounts]
    out = DATA / "demo_accounts.txt"
    out.write_text("AquaGuard demo accounts (made-up data)\n\n" + "\n".join(lines) + "\n", encoding="utf-8")
    print("Sample data created. All reports are made up.\n")
    print("Demo accounts (username, password):")
    print("\n".join("  " + line for line in lines))
    print(f"\nSaved to {out}. Do not share the instance folder.")
    print("Start the app with: python run.py   then open http://127.0.0.1:5000")


if __name__ == "__main__":
    main()
