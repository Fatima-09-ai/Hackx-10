"""Rule-based resource estimates: volunteers, supplies, funding (only when needed) and an
action plan for a case, by category, pathway and the reported size.

These are transparent starting points, not measurements or quotes. The organiser or the
responsible NGO reviews and edits every number before a campaign is published. Funding is
only estimated for NGO-led work that needs bought parts or services; the amounts are rough
ranges for planning and must be confirmed after inspection.
"""
import math

ENGINE = "AquaGuard rule-based estimate"

# Volunteers by reported size (1 small, 2 medium, 3 large).
CREW = {1: 8, 2: 20, 3: 40}


def _supplies_cleanup(n):
    return [
        {"item": "Pairs of gloves", "qty": math.ceil(n * 1.5), "unit": "pairs"},
        {"item": "Garbage bags", "qty": math.ceil(n * 2.5), "unit": "bags"},
        {"item": "Rakes or brooms", "qty": max(2, n // 4), "unit": "pieces"},
        {"item": "Face masks", "qty": n, "unit": "pieces"},
        {"item": "First-aid kit", "qty": 1 if n <= 20 else 2, "unit": "kits"},
        {"item": "Drinking water for volunteers", "qty": n, "unit": "bottles"},
    ]


def _cleanup(size):
    n = CREW[size]
    return {
        "roles": {"cleanup": n - max(1, n // 10), "logistics": max(1, n // 10)},
        "supplies": _supplies_cleanup(n),
        "funding": None,
        "hours": 3,
        "plan": ["Agree the date with the park or area management and the neighbours.",
                 "Arrange a pickup of the filled bags with the municipal waste service.",
                 "Brief volunteers on safety: gloves on, no sharp, medical or chemical waste.",
                 "Clean in teams of 5 with a team leader; sort recyclables where possible.",
                 "Hand over the bags, take after photos and share the result."],
    }


def _plantation(size):
    saplings = {1: 25, 2: 60, 3: 150}[size]
    n = max(6, math.ceil(saplings / 3))
    return {
        "roles": {"plantation": n - max(1, n // 8), "logistics": max(1, n // 8)},
        "supplies": [
            {"item": "Saplings of local species", "qty": saplings, "unit": "saplings"},
            {"item": "Spades", "qty": max(3, n // 2), "unit": "pieces"},
            {"item": "Watering cans", "qty": max(2, n // 4), "unit": "pieces"},
            {"item": "Pairs of gloves", "qty": n, "unit": "pairs"},
            {"item": "Compost or manure", "qty": max(1, saplings // 20), "unit": "bags"},
        ],
        "funding": None,
        "hours": 3,
        "plan": ["Get written agreement from the landowner or parks authority for the site.",
                 "Choose local species suited to the soil and water available.",
                 "Mark planting spots and dig pits the day before if possible.",
                 "Plant, water and protect each sapling; name caretakers for watering.",
                 "Check survival after one month and replace saplings that died."],
    }


def _awareness(size):
    n = {1: 6, 2: 12, 3: 25}[size]
    return {
        "roles": {"awareness": n - 1, "documentation": 1},
        "supplies": [
            {"item": "Printed leaflets", "qty": n * 40, "unit": "leaflets"},
            {"item": "Banners", "qty": 1 if size < 3 else 3, "unit": "banners"},
        ],
        "funding": None,
        "hours": 3,
        "plan": ["Agree the key message and check it with a local expert.",
                 "Get permission for the places you will visit (schools, markets, mosques).",
                 "Visit in pairs, share leaflets and answer questions politely.",
                 "Record how many people you reached and share the result."],
    }


def _ngo(category, size):
    plans = {
        "hand_pump": (["Hand pump mechanic"], [
            {"item": "Replacement parts (cylinder, washers, rods, chain)", "qty": 1, "unit": "set"},
            {"item": "Water test after repair (field kit or laboratory)", "qty": 1, "unit": "test"}],
            {"low": 15000, "high": 40000, "lines": [("Repair parts", 20000), ("Mechanic", 5000),
                                                    ("Water test", 3000)]},
            ["Inspect the pump with a mechanic and list the parts needed.",
             "Repair or replace the parts; disinfect the pump.",
             "Test the water before people rely on it again.",
             "Train a community caretaker for routine maintenance."]),
        "contamination": (["Water engineer", "Laboratory"], [
            {"item": "Laboratory test (bacteria, arsenic, fluoride, nitrate)", "qty": 1, "unit": "test"}],
            {"low": 5000, "high": 15000, "lines": [("Laboratory test", 8000), ("Sampling and transport", 2000)]},
            ["Take samples and get a laboratory test before anything else.",
             "If the risk is confirmed, warn users and arrange a temporary safer source.",
             "Choose the treatment with a water engineer (repair, filter or new source).",
             "Retest after the fix."]),
        "sanitation": (["Sanitation engineer", "Mason"], [
            {"item": "Construction materials after assessment", "qty": 1, "unit": "lot"}],
            {"low": 60000, "high": 200000, "lines": [("Materials", 90000), ("Labour", 30000)]},
            ["Assess the facility with a sanitation engineer and the community.",
             "Agree the design and who maintains it.",
             "Repair or build, then run a hygiene awareness session."]),
        "garbage": (["Waste management team"], [
            {"item": "Community bins", "qty": {1: 2, 2: 6, 3: 12}[size], "unit": "bins"}],
            {"low": 15000, "high": 80000, "lines": [("Bins", 8000 * {1: 2, 2: 6, 3: 12}[size] // 2),
                                                    ("Fitting", 4000)]},
            ["Agree bin locations with residents and the municipality.",
             "Install the bins and agree who empties them and when.",
             "Check after a month that collection keeps up."]),
    }
    experts, supplies, money, plan = plans.get(category, (
        ["Specialist team"], [], None,
        ["Inspect the site with a specialist.", "Agree the work with the community and the authority.",
         "Carry out the work and record the result."]))
    return {
        "roles": {"logistics": 2} if category in ("hand_pump", "sanitation") else {},
        "experts": experts,
        "supplies": supplies,
        "funding": money,
        "hours": None,
        "plan": plan,
    }


def _government(category):
    from .categories import RESOURCES
    return {
        "roles": {},
        "experts": RESOURCES.get(category, []),
        "supplies": [],
        "funding": None,
        "hours": None,
        "plan": ["Download the case PDF and submit it to the responsible authority "
                 "(complaint portal, helpline, office or email).",
                 "Record the submission and its reference number on this case.",
                 "Follow up until the authority starts work; record progress here.",
                 "Add an after photo when the problem is fixed."],
    }


def estimate(report, pathway, awareness=False):
    """Suggested resources for a case. Every number is a starting point for a person to edit."""
    size = report["spread"] if report["spread"] in (1, 2, 3) else 2
    category = report["category"]
    if pathway == "government":
        out = _government(category)
    elif pathway == "citizen":
        if awareness:
            out = _awareness(size)
        elif category == "plantation":
            out = _plantation(size)
        else:
            out = _cleanup(size)
    else:
        out = _ngo(category, size)
    volunteers = sum(out["roles"].values())
    funding = out["funding"]
    out.update({
        "engine": ENGINE,
        "pathway": pathway,
        "size": size,
        "volunteers": volunteers,
        "needs_money": bool(funding),
        "funding_note": ("Rough planning range only; confirm the cost after inspection."
                         if funding else "No money needed: volunteers and donated supplies are enough."
                         if pathway == "citizen" else
                         "Public services are paid for by the responsible authority, not by a public appeal."
                         if pathway == "government" else "No funding estimated."),
    })
    if funding:
        out["funding"] = {"low": funding["low"], "high": funding["high"],
                          "lines": [{"item": i, "amount": a} for i, a in funding["lines"]]}
    return out


def gap(supplies, pledged, volunteer_target, volunteers, funding_target, raised):
    """Required minus available, per resource. pledged: {item: qty pledged or received}."""
    rows = []
    for s in supplies:
        have = int(s.get("have") or 0)
        got = int(pledged.get(s["item"], 0))
        need = int(s["qty"])
        rows.append({"item": s["item"], "unit": s.get("unit") or "", "need": need, "have": have,
                     "pledged": got, "missing": max(0, need - have - got)})
    out = {"supplies": rows,
           "volunteers": {"need": volunteer_target, "have": volunteers,
                          "missing": max(0, volunteer_target - volunteers)},
           "funding": {"need": funding_target, "have": raised, "missing": max(0, funding_target - raised)}}
    out["complete"] = (all(r["missing"] == 0 for r in rows) and out["volunteers"]["missing"] == 0
                       and out["funding"]["missing"] == 0)
    return out
