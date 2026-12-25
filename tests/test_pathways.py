"""Decentralised resolution: citizen-, NGO- and government-led pathways end to end."""
import io
import json
import re
import zlib

import numpy as np
from PIL import Image

from aquaguard import ai, resources
from conftest import code_from, csrf, login, photo_bytes, report_row
from test_platform import add_user, post, profile, q, submit

FUTURE = "2099-06-01"


def stage_map(app, code):
    from aquaguard.views import stages
    with app.test_request_context():
        from aquaguard.db import get_db
        r = get_db().execute("SELECT * FROM reports WHERE code=?", (code,)).fetchone()
        c = get_db().execute("SELECT * FROM campaigns WHERE report_id=? ORDER BY id DESC", (r["id"],)).fetchone()
        return {s["key"]: s["done"] for s in stages(r, c)}


def audit_actors(app, code):
    return {row["actor"] for row in q(app, "SELECT actor FROM audit WHERE code=?", code)}


# ------------------------------------------------------------------ the AI
def test_classifier_recommends_the_three_pathways():
    rural = {"city": "Mithi", "km": 80, "urban": False}

    def pick(category, text, spread=2):
        r = {"category": category, "description": text, "place": "p", "source_type": None, "spread": spread}
        return ai.classify_pathway(r, rural, {"category": category, "confidence": 0.8})

    assert pick("cleanup", "Park full of litter, we need volunteers")["pathway"] == "citizen"
    assert pick("garbage", "Plastic litter around the playground")["pathway"] == "citizen"
    assert pick("plantation", "No shade trees near the school")["pathway"] == "citizen"
    assert pick("hand_pump", "Village hand pump broken")["pathway"] == "ngo"
    assert pick("contamination", "Brown water from the well")["pathway"] == "ngo"
    assert pick("water_leak", "Burst pipeline on the main road")["pathway"] == "government"
    assert pick("drainage", "Sewer overflowing")["pathway"] == "government"
    assert pick("garbage", "Garbage dumped here every day")["pathway"] == "government"   # municipal service
    unsafe = pick("cleanup", "Clean the park, there are syringes and medical waste")
    assert unsafe["pathway"] != "citizen" and unsafe["unsafe"] and not unsafe["citizen_safe"]


def test_resource_estimate_for_a_park_cleanup_needs_no_money():
    est = resources.estimate({"category": "cleanup", "spread": 2}, "citizen")
    items = {s["item"]: s["qty"] for s in est["supplies"]}
    assert est["volunteers"] == 20 and items["Pairs of gloves"] == 30 and items["Garbage bags"] == 50
    assert est["needs_money"] is False and est["funding"] is None and est["plan"]
    pump = resources.estimate({"category": "hand_pump", "spread": 2}, "ngo")
    assert pump["needs_money"] and pump["funding"]["low"] < pump["funding"]["high"]
    gov = resources.estimate({"category": "water_leak", "spread": 2}, "government")
    assert not gov["needs_money"] and gov["experts"] and "authority" in " ".join(gov["plan"])
    gap = resources.gap([{"item": "Gloves", "qty": 30, "have": 5}], {"Gloves": 20}, 2, 1, 0, 0)
    assert gap["supplies"][0]["missing"] == 5 and gap["volunteers"]["missing"] == 1 and not gap["complete"]


# --------------------------------------------------------- citizen-led
def test_citizen_led_pathway_without_any_ngo_or_admin(app):
    add_user(app, "ayesha")
    org = login(app.test_client(), "ayesha")
    code = code_from(submit(org, "cleanup", "Park full of litter, we need volunteers to clean it"))
    r = report_row(app, code)
    assert r["status"] == "reviewed" and r["pathway"] == "citizen"          # no central review
    analysis = json.loads(r["analysis"])
    assert analysis["review"]["required"] is False and analysis["resources"]["volunteers"] == 20
    assert stage_map(app, code) == {"reported": True, "analyzed": True, "campaign_published": False,
                                    "resources_gathered": False, "action_started": False, "resolved": False}
    page = org.get(f"/r/{code}").get_data(as_text=True)
    assert "Citizen-led" in page and "Become the community organiser" in page and "Garbage bags" in page
    assert "Become the community organiser" not in app.test_client().get(f"/r/{code}").get_data(as_text=True)

    form = org.get(f"/r/{code}/organize").get_data(as_text=True)
    assert 'value="Garbage bags"' in form and 'value="50"' in form             # AI estimate prefilled
    plan = dict(plan="Clean the park in teams, bags collected by the waste service.", slots_cleanup="2",
                supply_item_1="Pairs of gloves", supply_qty_1="30", supply_have_1="5", supply_unit_1="pairs",
                supply_item_2="Garbage bags", supply_qty_2="50", event_date=FUTURE, event_start="09:00",
                event_end="12:00", safety="Gloves on; no sharp or medical waste.")
    assert post(org, f"/r/{code}/organize", **plan).status_code == 400       # must accept the safety duty
    resp = post(org, f"/r/{code}/organize", confirm="1", **plan)
    assert resp.status_code == 302 and "/ngo/campaign/" in resp.headers["Location"]
    camp = q(app, "SELECT * FROM campaigns WHERE report_id=?", r["id"])[0]
    assert camp["organizer_kind"] == "citizen" and camp["funding_target"] == 0
    assert ai.NO_MONEY in camp["caption"] and json.loads(camp["photos"]) == [r["photo_pub"]]
    r = report_row(app, code)
    assert r["status"] == "accepted" and r["organizer_id"]
    cc = camp["code"]

    edit = org.get(f"/ngo/campaign/{cc}/edit").get_data(as_text=True)
    assert "Publish now" in edit and "We don&#39;t need money. We need you." in edit
    fields = dict(headline=camp["headline"], caption=camp["caption"], plan=camp["plan"], slots_cleanup="2",
                  supply_item_1="Pairs of gloves", supply_qty_1="30", supply_have_1="5",
                  supply_item_2="Garbage bags", supply_qty_2="50", event_date=FUTURE, event_start="09:00",
                  event_end="12:00", funding_target="5000", item_1="x", amount_1="5000")
    resp = post(org, f"/ngo/campaign/{cc}/edit", action="publish", **fields)
    assert resp.status_code == 302 and resp.headers["Location"].endswith(f"/c/{cc}")
    camp = q(app, "SELECT * FROM campaigns WHERE code=?", cc)[0]
    assert camp["status"] == "live" and camp["funding_target"] == 0           # citizens never collect money
    assert report_row(app, code)["status"] == "funding" and stage_map(app, code)["campaign_published"]

    public = app.test_client().get(f"/c/{cc}").get_data(as_text=True)
    assert "We don&#39;t need money. We need you." in public
    assert f"/c/{cc}/donate" not in public and f"/c/{cc}/volunteer" in public and "Pledge supplies" in public
    assert "We don&#39;t need money. We need you." in app.test_client().get("/").get_data(as_text=True)

    add_user(app, "bilal")
    bilal = login(app.test_client(), "bilal")
    post(bilal, f"/c/{cc}/donate", nonce="c" * 32, amount="500", confirm="1")
    assert not q(app, "SELECT 1 FROM donations")                              # no donations to citizens
    post(bilal, f"/c/{cc}/supplies", item="Pairs of gloves", qty="26")         # only 25 still needed
    assert not q(app, "SELECT 1 FROM supply_pledges")
    post(bilal, f"/c/{cc}/supplies", item="Pairs of gloves", qty="25", note="From my shop")
    post(bilal, f"/c/{cc}/supplies", item="Garbage bags", qty="50")
    assert q(app, "SELECT SUM(qty) FROM supply_pledges WHERE campaign_id=?", camp["id"])[0][0] == 75
    roles = {x["role"]: x["id"] for x in q(app, "SELECT * FROM volunteer_roles WHERE campaign_id=?", camp["id"])}
    post(bilal, f"/c/{cc}/volunteer", role=str(roles["cleanup"]), safety="1")
    assert not stage_map(app, code)["resources_gathered"]                     # one volunteer still missing
    add_user(app, "sana")
    post(login(app.test_client(), "sana"), f"/c/{cc}/volunteer", role=str(roles["cleanup"]), safety="1")
    assert stage_map(app, code)["resources_gathered"]
    assert q(app, "SELECT 1 FROM audit WHERE code=? AND action='resources_gathered'", code)
    mine = org.get(f"/c/{cc}").get_data(as_text=True)                    # the organiser sees who joined
    assert "Bilal" in mine and "Sana" in mine and "From my shop" in mine
    assert "Bilal" not in app.test_client().get(f"/c/{cc}").get_data(as_text=True)
    signup = q(app, "SELECT id FROM volunteer_signups WHERE campaign_id=? ORDER BY id", camp["id"])[0]["id"]
    resp = post(org, f"/ngo/signup/{signup}", action="approve", next=f"/c/{cc}#helpers")
    assert resp.status_code == 302 and resp.headers["Location"].endswith(f"/c/{cc}#helpers")
    assert post(bilal, f"/ngo/signup/{signup}", action="attended").status_code == 403

    assert post(bilal, f"/r/{code}/start").status_code == 403                 # only the organiser
    post(org, f"/r/{code}/start", note="Saturday 9am")
    assert stage_map(app, code)["action_started"]
    page = org.get(f"/r/{code}").get_data(as_text=True)
    assert "Mark as resolved" in page and "Money spent" not in page
    post(org, f"/r/{code}/fix", proof=(io.BytesIO(photo_bytes((30, 170, 40))), "after.jpg"))
    r = report_row(app, code)
    assert r["status"] == "confirmed" and stage_map(app, code)["resolved"]
    assert q(app, "SELECT status FROM campaigns WHERE code=?", cc)[0][0] == "closed"
    assert not {"rev", "adm"} & (audit_actors(app, code) | audit_actors(app, cc))   # no reviewer or admin


# ------------------------------------------------------------- NGO-led
def test_ngo_led_pathway_matching_acceptance_and_resources(app, client):
    profile(app, "ngo1", ["hand_pump"], rating=0.9)
    code = code_from(submit(client, "hand_pump", "Village hand pump broken, no water for a week"))
    r = report_row(app, code)
    assert r["status"] == "matched" and r["pathway"] == "ngo"
    stages = stage_map(app, code)
    assert stages["ngo_matched"] and not stages["ngo_accepted"]               # offered is not accepted
    offer = q(app, "SELECT * FROM offers WHERE report_id=?", r["id"])[0]
    ngo = login(app.test_client(), "ngo1")
    page = ngo.get(f"/ngo/offer/{offer['id']}").get_data(as_text=True)
    assert "Confirm the resources needed" in page and "Replacement parts" in page
    resp = post(ngo, f"/ngo/offer/{offer['id']}/accept", confirm="1", plan="Repair the pump with our mechanic",
                supply_item_1="Pump washers", supply_qty_1="4", slots_logistics="1", event_date=FUTURE,
                event_start="10:00", event_end="12:00")
    assert resp.status_code == 302
    assert stage_map(app, code)["ngo_accepted"] and report_row(app, code)["status"] == "accepted"
    camp = q(app, "SELECT * FROM campaigns WHERE report_id=?", r["id"])[0]
    assert json.loads(camp["supplies"])[0]["item"] == "Pump washers"
    fields = dict(headline="Fix the village pump", caption=camp["caption"], plan=camp["plan"], slots_logistics="1",
                  supply_item_1="Pump washers", supply_qty_1="4", event_date=FUTURE, event_start="10:00",
                  event_end="12:00")
    money = dict(fields, item_1="Parts", amount_1="20000", funding_target="20000")
    assert post(ngo, f"/ngo/campaign/{camp['code']}/edit", action="publish", **money).status_code == 400
    assert post(ngo, f"/ngo/campaign/{camp['code']}/edit", action="publish", **fields).status_code == 302
    assert q(app, "SELECT status FROM campaigns WHERE id=?", camp["id"])[0][0] == "live"
    post(ngo, f"/r/{code}/start")
    assert stage_map(app, code)["action_started"]
    post(ngo, f"/r/{code}/fix", spent="0", proof=(io.BytesIO(photo_bytes()), "after.jpg"))
    assert report_row(app, code)["status"] == "fixed"                         # drinking water: verified by a person
    post(login(app.test_client(), "rev"), f"/r/{code}/recheck", decision="pass", note="Pump works, water tested")
    assert stage_map(app, code)["resolved"]


# ------------------------------------------------------ government-led
def test_government_led_pathway_needs_a_real_submission(app):
    add_user(app, "rina")
    reporter = login(app.test_client(), "rina")
    code = code_from(submit(reporter, "water_leak", "Burst main pipe on the road, water everywhere", blocked="1"))
    r = report_row(app, code)
    assert r["status"] == "reviewed" and r["pathway"] == "government" and r["authority_name"]
    stages = stage_map(app, code)
    assert stages["pdf_generated"] and not stages["authority_submitted"] and not stages["in_progress"]
    assert not q(app, "SELECT 1 FROM campaigns")
    page = reporter.get(f"/r/{code}").get_data(as_text=True)
    assert "Waiting to be submitted to the authority" in page and f'action="/r/{code}/authority"' in page
    assert f'action="/r/{code}/authority"' not in app.test_client().get(f"/r/{code}").get_data(as_text=True)
    add_user(app, "stranger")
    assert post(login(app.test_client(), "stranger"), f"/r/{code}/authority", channel="Email", reference="X-1",
                authority_name="WASA", confirm="1").status_code == 403
    post(reporter, f"/r/{code}/authority", channel="Email", reference="WASA-1", authority_name="WASA")  # no confirm
    assert report_row(app, code)["status"] == "reviewed"
    post(reporter, f"/r/{code}/authority", channel="Pakistan Citizen Portal", reference="PCP-778899",
         authority_name="WASA Lahore", submitted_on="2026-01-02", confirm="1")
    r = report_row(app, code)
    assert r["status"] == "authority" and r["authority_ref"] == "PCP-778899" and stage_map(app, code)["authority_submitted"]
    detail = q(app, "SELECT detail FROM audit WHERE code=? AND action='authority_submitted'", code)[0][0]
    assert "PCP-778899" in detail and "rina" in detail
    assert post(reporter, f"/r/{code}/authority", channel="Email", reference="again", authority_name="W",
                confirm="1").status_code == 403                               # only once
    post(reporter, f"/r/{code}/start", note="Crew arrived")
    assert stage_map(app, code)["in_progress"]
    post(reporter, f"/r/{code}/fix", proof=(io.BytesIO(photo_bytes()), "after.jpg"))
    assert report_row(app, code)["status"] == "fixed"                         # recorded for the authority: checked
    post(login(app.test_client(), "rev"), f"/r/{code}/recheck", decision="pass", note="Leak repaired")
    assert stage_map(app, code)["resolved"]


# ---------------------------------------------------------- human review
def distinct_photo(seed):
    """A photo with its own pattern (plain colours all look like the same photo to the hash)."""
    buf = io.BytesIO()
    Image.fromarray((np.random.default_rng(seed).random((60, 80, 3)) * 255).astype("uint8")).save(buf, "JPEG")
    return buf.getvalue()


def submit_photo(client, category, description, seed, lat="31.520000"):
    return client.post("/report", data={"csrf": csrf(client), "category": category, "latitude": lat,
                                        "longitude": "74.350000", "place": "Test place", "description": description,
                                        "spread": "2", "photo": (io.BytesIO(distinct_photo(seed)), "p.jpg")},
                       content_type="multipart/form-data")


def test_suspicious_unsafe_and_uncertain_reports_keep_human_review(app, client):
    unsafe = code_from(submit_photo(client, "cleanup", "Clean the park please, there are syringes and medical waste", 1))
    r = report_row(app, unsafe)
    analysis = json.loads(r["analysis"])
    assert r["status"] == "analyzed" and "safety" in analysis["review"]["kinds"]
    assert analysis["pathway"]["pathway"] != "citizen"
    vague = code_from(submit_photo(client, "garbage", "Look", 2))
    assert "uncertain" in json.loads(report_row(app, vague)["analysis"])["review"]["kinds"]
    first = code_from(submit_photo(client, "plantation", "No trees along the canal path, we can plant some", 3,
                                   lat="32.100000"))
    again = code_from(submit_photo(client, "plantation", "No trees along the canal path, we can plant some", 4,
                                   lat="32.100000"))                       # same place: possible duplicate
    assert report_row(app, first)["status"] == "reviewed"
    assert "suspicious" in json.loads(report_row(app, again)["analysis"])["review"]["kinds"]
    # The reviewer can send an uncertain report down the citizen-led path.
    post(login(app.test_client(), "rev"), f"/r/{vague}/review", decision="approve", route="citizen")
    r = report_row(app, vague)
    assert r["pathway"] == "citizen" and r["route"] == "open" and r["status"] == "reviewed"


# ----------------------------------------------------------------- PDF
def pdf_text(data):
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        try:
            out.append(zlib.decompress(m.group(1)).decode("latin-1"))
        except zlib.error:
            out.append(m.group(1).decode("latin-1"))
    return " ".join(out)


def test_case_pdf_has_classification_resources_and_stakeholders(app):
    add_user(app, "omar")
    reporter = login(app.test_client(), "omar")
    code = code_from(submit(reporter, "cleanup", "Park full of litter, we need volunteers to clean it"))
    data = reporter.get(f"/pdf/{code}?download=1").data
    assert data.startswith(b"%PDF-")
    text = pdf_text(data)
    for words in ("AI classification", "Citizen-led", "Resource requirements", "Garbage bags",
                  "Recommended stakeholders", "Recommended solution", "No money needed", "Original photograph"):
        assert words in text, words
