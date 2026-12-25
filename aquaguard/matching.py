"""Rank verified NGOs for a case.

score = 40% expertise + 30% geographic coverage + 20% availability + 10% previous
performance, each part between 0 and 1, shown with a plain-language explanation.
Only verified, available NGOs with related expertise, some coverage, free
capacity and no earlier decline for this case are eligible for an offer.
"""
import json

from . import vision
from .categories import CATEGORIES, group_of

WEIGHTS = {"expertise": 0.40, "coverage": 0.30, "availability": 0.20, "performance": 0.10}
COVERAGE_FADE_KM = 150      # beyond its areas, coverage fades to zero over this distance
ACTIVE = ("matched", "accepted", "funding", "assigned", "fixed")


def _expertise(category, expertise):
    if category in expertise:
        return 1.0, f"Works on {category.replace('_', ' ')} problems"
    group = group_of(category)
    if any(group_of(e) == group for e in expertise if e in CATEGORIES or e == "welfare"):
        return 0.6, f"Works on related {group} problems"
    return 0.0, "No related expertise"


def _coverage(lat, lng, areas):
    best = None
    for a in areas:
        d = vision.distance_m(lat, lng, a["lat"], a["lng"]) / 1000
        gap = max(0.0, d - a.get("radius_km", 20))
        score = 1.0 if gap == 0 else max(0.0, 1 - gap / COVERAGE_FADE_KM)
        if best is None or score > best[0] or (score == best[0] and d < best[2]):
            best = (score, a["name"], d)
    if best is None:
        return 0.0, "No operating areas listed"
    score, name, d = best
    if score == 1.0:
        return 1.0, f"Operates in {name} ({d:.0f} km away)"
    if score > 0:
        return round(score, 2), f"Nearest operating area is {name}, {d:.0f} km away"
    return 0.0, f"Outside its operating areas (nearest: {name}, {d:.0f} km)"


def _performance(rating, confirmed, sent_back, past):
    # Blend the record before AquaGuard (weight 3) with verified results here.
    value = (rating * 3 + confirmed) / (3 + confirmed + sent_back)
    parts = [f"{past} earlier projects (demo record)"] if past else []
    if confirmed or sent_back:
        parts.append(f"{confirmed} fix(es) verified here, {sent_back} sent back")
    return round(value, 2), "; ".join(parts) or "No track record yet"


def rank(con, report):
    """All NGOs scored for this report, best first, each with eligibility and reasons."""
    declined = {row["ngo_id"] for row in con.execute(
        "SELECT ngo_id FROM offers WHERE report_id=? AND status='declined'", (report["id"],))}
    rows = con.execute(
        """SELECT u.id, u.org, u.verified_at, p.* FROM users u
           LEFT JOIN org_profiles p ON p.user_id = u.id
           WHERE u.role='ngo' ORDER BY u.id""").fetchall()
    out = []
    for n in rows:
        expertise = json.loads(n["expertise"] or "[]") if n["user_id"] else []
        areas = json.loads(n["areas"] or "[]") if n["user_id"] else []
        active = con.execute(f"SELECT COUNT(*) FROM reports WHERE ngo_id=? AND status IN "
                             f"({','.join('?' * len(ACTIVE))})", (n["id"], *ACTIVE)).fetchone()[0]
        pending = con.execute("SELECT COUNT(*) FROM offers WHERE ngo_id=? AND status='offered'",
                              (n["id"],)).fetchone()[0]
        capacity = n["capacity"] if n["user_id"] else 0
        free = max(0, capacity - active - pending)
        confirmed = con.execute("SELECT COUNT(*) FROM audit a JOIN reports r ON r.code=a.code "
                                "WHERE a.action='confirmed' AND r.ngo_id=?", (n["id"],)).fetchone()[0]
        sent_back = con.execute("SELECT COUNT(*) FROM audit a JOIN reports r ON r.code=a.code "
                                "WHERE a.action='sent_back' AND r.ngo_id=?", (n["id"],)).fetchone()[0]

        e, e_why = _expertise(report["category"], expertise)
        c, c_why = _coverage(report["lat"], report["lng"], areas)
        available = bool(n["user_id"] and n["available"])
        a = round(free / capacity, 2) if capacity and available else 0.0
        a_why = (f"{free} of {capacity} case slots free" if available else "Marked as not taking new cases")
        p, p_why = _performance(n["rating"] if n["user_id"] else 0.5, confirmed, sent_back,
                                n["past_projects"] if n["user_id"] else 0)
        parts = {"expertise": e, "coverage": c, "availability": a, "performance": p}
        score = round(100 * sum(WEIGHTS[k] * v for k, v in parts.items()), 1)

        why_not = None
        if not n["verified_at"]:
            why_not = "Not verified"
        elif n["id"] in declined:
            why_not = "Declined this case"
        elif not available:
            why_not = "Not taking new cases"
        elif e == 0:
            why_not = "No related expertise"
        elif c == 0:
            why_not = "Outside its operating areas"
        elif free == 0:
            why_not = "No free capacity"
        out.append({
            "ngo_id": n["id"], "org": n["org"], "score": score, "parts": parts,
            "explanation": [f"Expertise {e:.0%} (40%): {e_why}", f"Coverage {c:.0%} (30%): {c_why}",
                            f"Availability {a:.0%} (20%): {a_why}", f"Performance {p:.0%} (10%): {p_why}"],
            "eligible": why_not is None, "why_not": why_not,
        })
    out.sort(key=lambda x: (not x["eligible"], -x["score"], x["ngo_id"]))
    for i, item in enumerate(out, 1):
        item["rank"] = i
    return out
