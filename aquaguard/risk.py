"""Transparent screening rules. Every result comes with the reasons behind it.

Reasons are stored as [key, params] pairs so they can be shown in English, Urdu
or Sindhi (see i18n.py). pH, TDS and turbidity can never show that water is fit
to drink: they do not detect bacteria, arsenic or fluoride. No function here
returns a "good" level; the best a source can get is "unflagged", which still
recommends a laboratory or field test.
"""

# Reference limits: Pakistan National Standards for Drinking Water Quality, 2010.
# To be checked against the official copy before any real use.
PH_RANGE = (6.5, 8.5)
TDS_LIMIT = 1000        # mg/L
TURBIDITY_LIMIT = 5     # NTU

# Project choices, NOT part of the national standard. A water-quality expert
# must review these before real use.
PH_FAR = (5.5, 9.5)
FAR_MULTIPLE = 2        # "far" = at least twice the limit

FIELD_TESTS = ("none", "bacteria", "arsenic", "fluoride")
SOURCE_TYPES = ("well", "hand_pump", "tap", "other")
WATER_LEVELS = ("high", "medium", "unflagged", "unknown")
LEAK_LEVELS = ("high", "medium", "low")
HAZARD_KEYS = ("children", "health", "vectors", "traffic", "duration")

# What to do next for each water-risk level (keys into i18n.py).
NEXT_STEPS = {
    "high": ["s.high_1", "s.high_2", "s.high_3"],
    "medium": ["s.medium_1", "s.medium_2"],
    "unflagged": ["s.unflagged_1"],
    "unknown": ["s.unknown_1"],
}

LEAK_HIGH, LEAK_MEDIUM = 5, 3   # score thresholds
NEARBY_METRES = 100
NEARBY_MAX_POINTS = 3


def fmt(value):
    """Short number text: 7.0 -> '7', 1250.0 -> '1250', 6.45 -> '6.45'."""
    return f"{value:g}"


def screen_water(ph=None, tds=None, turbidity=None, field_test="none"):
    """Return (level, reasons) for one set of readings.

    level is one of WATER_LEVELS. reasons is a list of [key, params].
    """
    if field_test not in FIELD_TESTS:
        raise ValueError(f"unknown field test {field_test!r}")
    reasons, level = [], "unflagged"

    def flag(far):
        nonlocal level
        level = "high" if far or level == "high" else "medium"

    if ph is not None:
        low, high = PH_RANGE
        if ph < low or ph > high:
            far = ph < PH_FAR[0] or ph > PH_FAR[1]
            reasons.append(["r.ph_far" if far else "r.ph_out", {"value": fmt(ph)}])
            flag(far)
    if tds is not None and tds > TDS_LIMIT:
        far = tds >= TDS_LIMIT * FAR_MULTIPLE
        reasons.append(["r.tds_far" if far else "r.tds_out", {"value": fmt(tds)}])
        flag(far)
    if turbidity is not None and turbidity > TURBIDITY_LIMIT:
        far = turbidity >= TURBIDITY_LIMIT * FAR_MULTIPLE
        reasons.append(["r.turb_far" if far else "r.turb_out", {"value": fmt(turbidity)}])
        flag(far)

    if field_test != "none":
        reasons.insert(0, [f"r.field_{field_test}", {}])
        level = "high"
    elif ph is None and tds is None and turbidity is None:
        return "unknown", [["r.none", {}]]

    if not reasons:
        reasons.append(["r.inside", {}])
    return level, reasons


def score_leak(spread, blocked, nearby):
    """Return (level, reasons, score) for a leak report.

    score = spread (1-3) + 2 if a road or path is blocked
            + 1 per other open leak within 100 m (up to 3).
    """
    if spread not in (1, 2, 3):
        raise ValueError("spread must be 1, 2 or 3")
    extra = min(max(nearby, 0), NEARBY_MAX_POINTS)
    total = spread + (2 if blocked else 0) + extra
    reasons = [[f"r.spread_{spread}", {}]]
    if blocked:
        reasons.append(["r.blocked", {}])
    if extra:
        reasons.append(["r.nearby", {"count": nearby, "points": extra}])
    reasons.append(["r.total", {"total": total}])
    level = "high" if total >= LEAK_HIGH else "medium" if total >= LEAK_MEDIUM else "low"
    return level, reasons, total


HAZARD_MAX_POINTS = 2


def score_issue(spread, blocked, nearby, hazards=()):
    """Return (level, reasons, score) for garbage, drainage, sanitation, hand pump and
    other non-leak problems. Same thresholds as leaks:

    score = size (1-3) + 2 if a road or path is blocked
            + 1 per other open report of the same category within 100 m (up to 3)
            + 1 per hazard named in the description (up to 2).
    """
    if spread not in (1, 2, 3):
        raise ValueError("spread must be 1, 2 or 3")
    extra = min(max(nearby, 0), NEARBY_MAX_POINTS)
    hazards = list(dict.fromkeys(hazards))[:HAZARD_MAX_POINTS]
    total = spread + (2 if blocked else 0) + extra + len(hazards)
    reasons = [[f"r.size_{spread}", {}]]
    if blocked:
        reasons.append(["r.blocked", {}])
    if extra:
        reasons.append(["r.nearby_issue", {"count": nearby, "points": extra}])
    for h in hazards:
        reasons.append([f"r.hazard_{h}", {}])
    reasons.append(["r.total", {"total": total}])
    level = "high" if total >= LEAK_HIGH else "medium" if total >= LEAK_MEDIUM else "low"
    return level, reasons, total
