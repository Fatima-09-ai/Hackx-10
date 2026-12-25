"""AI analysis and campaign drafting.

Two engines:

* "local" (default, works offline): keyword classifier for the description,
  simple photo cues, the visible-water model if trained, and the transparent
  screening rules in risk.py.
* "claude" (optional): if ANTHROPIC_API_KEY is set (or AQUAGUARD_AI=claude), the
  face-blurred photo and the description are sent to Claude for observations and
  a category suggestion, and campaign text is drafted by Claude. Any failure falls
  back to the local engine.

Everything here is a prediction for a human to check. Priority levels always come
from the published rules in risk.py; an AI severity estimate can only ask for a
priority review, never change the level by itself. Nothing here may say that water
is safe: Claude's text is filtered for that claim.
"""
import base64
import json
import os
import re

import numpy as np
from PIL import Image

from . import vision
from .categories import AUTHORITIES, CATEGORIES, CITIES, HAZARDS, KEYWORDS, WATER

CLAUDE_MODEL = "claude-opus-5-5"
LOCAL = "local"
CLAUDE = "claude"
ENGINE_NAMES = {LOCAL: "AquaGuard local rules + photo cues", CLAUDE: f"Claude ({CLAUDE_MODEL})"}


class AIUnavailable(RuntimeError):
    pass


def engine(setting=None):
    """Which engine to use. setting (or env AQUAGUARD_AI) is local, claude or auto;
    auto means Claude when ANTHROPIC_API_KEY is set."""
    choice = (setting or os.environ.get("AQUAGUARD_AI") or "auto").lower()
    if choice == LOCAL:
        return LOCAL
    if choice == CLAUDE or os.environ.get("ANTHROPIC_API_KEY"):
        try:
            import anthropic  # noqa: F401  (only checks that the optional package is installed)
            return CLAUDE
        except ImportError:
            return LOCAL
    return LOCAL


# ------------------------------------------------------------ text cues
def _pattern(word):
    if word.isascii():
        return re.compile(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", re.I)
    return re.compile(re.escape(word))


_KEYWORDS = {cat: [_pattern(w) for w in words] for cat, words in KEYWORDS.items()}
_HAZARDS = {h: [_pattern(w) for w in words] for h, words in HAZARDS.items()}


def text_scores(text):
    """Keyword hits per category, e.g. {"garbage": 2, "drainage": 1}."""
    out = {}
    for cat, pats in _KEYWORDS.items():
        hits = sum(1 for p in pats if p.search(text or ""))
        if hits:
            out[cat] = hits
    return out


def hazards_in(text):
    return [h for h, pats in _HAZARDS.items() if any(p.search(text or "") for p in pats)]


# ----------------------------------------------------------- photo cues
def photo_cues(path):
    """Weak, explainable cues from colours and edges. Returns (cues, boosts)."""
    cues, boosts = [], {}
    try:
        with Image.open(path) as img:
            small = img.convert("RGB").resize((160, 160))
    except OSError:
        return cues, boosts
    hsv = np.asarray(small.convert("HSV"), dtype=np.float32)
    h, s, v = hsv[..., 0] * 360 / 255, hsv[..., 1] / 255, hsv[..., 2] / 255
    lower = slice(80, 160)
    green = ((h > 60) & (h < 170) & (s > 0.25) & (v > 0.2))
    green_share = float(green.mean())
    grey = np.asarray(small.convert("L"), dtype=np.float32) / 255
    gy, gx = np.gradient(grey[lower])
    edges = float(np.hypot(gx, gy).mean())
    hue_bins = np.histogram(h[lower][s[lower] > 0.3], bins=12, range=(0, 360))[0]
    variety = int((hue_bins > 0.02 * hue_bins.sum()).sum()) if hue_bins.sum() else 0
    if green_share > 0.35:
        cues.append(f"Much of the photo is green vegetation ({green_share:.0%}).")
        boosts["plantation"] = 0.5
    if edges > 0.06 and variety >= 5:
        cues.append("The lower half is cluttered with many small, many-coloured objects (possible litter).")
        boosts["garbage"] = boosts["cleanup"] = 0.5
    label, conf = vision.detect_water(path)
    if label == "water":
        cues.append(f"Visible-water model: water detected ({conf:.0%} confidence).")
        for c in ("water_leak", "waterlogging", "drainage"):
            boosts[c] = boosts.get(c, 0) + 0.7
    elif label == "no_water":
        cues.append(f"Visible-water model: no visible water ({conf:.0%} confidence).")
    elif not vision.model_ready():
        cues.append("Visible-water model not trained yet, so it was not used.")
    return cues, boosts


# ------------------------------------------------------------ location
def nearest_city(lat, lng):
    best = None
    for name, (clat, clng, radius) in CITIES.items():
        d = vision.distance_m(lat, lng, clat, clng) / 1000
        if best is None or d < best[1]:
            best = (name, d, radius)
    name, km, radius = best
    return {"city": name, "km": round(km, 1), "urban": km <= radius}


# ------------------------------------------------------------ analysis
ACTIONS = {
    "water_leak": "Send a pipe crew from the water utility to find and repair the leak; reinstate the road afterwards.",
    "hand_pump": "Have a hand pump mechanic inspect and repair the pump, then test the water before people rely on it again.",
    "contamination": "Arrange a laboratory test (bacteria, arsenic, fluoride). Until then, advise people to use another source or boil and filter the water.",
    "waterlogging": "Clear the blocked inlets and pump out the standing water; find out why the drain fails.",
    "garbage": "Ask the municipal waste service to clear the dump and add the spot to its regular collection route.",
    "drainage": "Clear the blocked drain, remove the silt safely, and repair broken grates or covers.",
    "sanitation": "Have a sanitation engineer assess the facility and plan repair or construction with the community.",
    "cleanup": "Organise a supervised community cleanup with gloves, bags and a confirmed pickup by the waste service.",
    "plantation": "Agree a planting site with the landowner or authority, choose local species and arrange watering and caretakers.",
}
URGENT = {"high": "Treat as urgent: ", "medium": "", "low": "", "unflagged": "", "unknown": ""}


def missing_information(r, analysis_text):
    missing = []
    if not r["photo"]:
        missing.append("A photo of the problem.")
    if len((r["description"] or "").strip()) < 20:
        missing.append("A fuller description: what is wrong, since when, and who is affected.")
    if r["category"] in ("contamination", "hand_pump") and r["ph"] is None and r["tds"] is None \
            and r["turbidity"] is None and r["field_test"] in (None, "none"):
        missing.append("Water test readings (pH, TDS, turbidity) or a field test kit result.")
    if r["category"] == "hand_pump" and not re.search(r"broken|not work|no water|dirty|handle|chain|ground|خراب",
                                                      analysis_text, re.I):
        missing.append("Whether the pump gives no water at all, or gives dirty or salty water.")
    clues = json.loads(r["clues"] or "[]")
    if any("no date" in c for c in clues):
        missing.append("When the photo was taken (the photo has no date).")
    return missing


def local_analysis(r, photo_path):
    text = f"{r['description'] or ''} {r['place'] or ''}"
    scores = {k: float(v) for k, v in text_scores(text).items()}
    cues, boosts = photo_cues(photo_path) if photo_path else ([], {})
    for k, v in boosts.items():
        scores[k] = scores.get(k, 0) + v
    if r["kind"] == "quality":
        scores["contamination"] = scores.get("contamination", 0) + 1.5
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    if ranked:
        top, top_score = ranked[0]
        second = ranked[1][1] if len(ranked) > 1 else 0
        confidence = round(min(0.9, 0.35 + 0.12 * top_score + 0.1 * (top_score - second)), 2)
    else:
        top, confidence = r["category"], 0.3
    observations = list(cues)
    if r["description"]:
        hits = ", ".join(f"{c.replace('_', ' ')} ({int(n) if n == int(n) else n})" for c, n in ranked[:3])
        if hits:
            observations.append(f"Description keywords point to: {hits}.")
    return {
        "category": top, "confidence": confidence, "observations": observations,
        "severity": None, "severity_reason": None,
        "recommended_action": ACTIONS.get(r["category"], ""), "hazards": hazards_in(text),
    }


ANALYSIS_SCHEMA = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": list(CATEGORIES)},
        "confidence": {"type": "number"},
        "observations": {"type": "array", "items": {"type": "string"}},
        "severity": {"type": "string", "enum": ["high", "medium", "low"]},
        "severity_reason": {"type": "string"},
        "recommended_action": {"type": "string"},
        "missing_information": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["category", "confidence", "observations", "severity", "severity_reason",
                 "recommended_action", "missing_information"],
    "additionalProperties": False,
}

ANALYSIS_SYSTEM = """You help AquaGuard Pakistan triage community reports about water, garbage, drainage, sanitation and the environment.
You see one citizen report: a photo (faces are blurred) and a short description, which may be in English, Urdu, Sindhi or Roman Urdu.
Describe only what is visible in the photo or stated in the description. Do not guess people's identities, invent numbers, or add details you cannot see.
Observations are short factual sentences (at most 5). Confidence is between 0 and 1.
Never say water is safe or fit to drink: a photo and basic readings cannot show that. If drinking water is involved, recommend a laboratory test.
A human reviewer checks everything you write before anything is published."""


def _without_safe_claims(text):
    """Drop any sentence that calls something 'safe' (the platform never makes that claim)."""
    parts = re.split(r"(?<=[.!?])\s+", text or "")
    return " ".join(p for p in parts if not re.search(r"\bsafe\b", p, re.I)).strip()


def _claude_json(system, content, schema, max_tokens=3000):
    try:
        import anthropic
    except ImportError as exc:
        raise AIUnavailable("anthropic package not installed") from exc
    try:
        client = anthropic.Anthropic(timeout=90.0, max_retries=1)
        resp = client.beta.messages.create(
            model=CLAUDE_MODEL, max_tokens=max_tokens, system=system,
            messages=[{"role": "user", "content": content}],
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        )
    except anthropic.APIConnectionError as exc:
        raise AIUnavailable(f"network error: {exc}") from exc
    except anthropic.RateLimitError as exc:
        raise AIUnavailable("rate limited") from exc
    except anthropic.APIStatusError as exc:
        raise AIUnavailable(f"API error {exc.status_code}") from exc
    if resp.stop_reason == "refusal":
        raise AIUnavailable("the model declined this request")
    if resp.stop_reason == "max_tokens":
        raise AIUnavailable("the answer was cut off")
    text = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        return json.loads(text)
    except ValueError as exc:
        raise AIUnavailable("the answer was not valid JSON") from exc


def claude_analysis(r, photo_path):
    content = []
    if photo_path:
        with open(photo_path, "rb") as f:
            data = base64.standard_b64encode(f.read()).decode()
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}})
    facts = {"citizen_category": r["category"], "description": r["description"], "place": r["place"],
             "readings": {"ph": r["ph"], "tds_mg_l": r["tds"], "turbidity_ntu": r["turbidity"],
                          "field_test": r["field_test"]} if r["kind"] == "quality" else None,
             "categories": {c: c.replace("_", " ") for c in CATEGORIES}}
    content.append({"type": "text", "text": "Report:\n" + json.dumps(facts, ensure_ascii=False)})
    out = _claude_json(ANALYSIS_SYSTEM, content, ANALYSIS_SCHEMA)
    out["observations"] = [o for o in (_without_safe_claims(x)[:240] for x in out["observations"][:5]) if o]
    out["recommended_action"] = _without_safe_claims(out["recommended_action"])[:400]
    out["severity_reason"] = _without_safe_claims(out["severity_reason"])[:240]
    out["missing_information"] = [m[:200] for m in out["missing_information"][:5]]
    out["confidence"] = max(0.0, min(1.0, float(out["confidence"])))
    out["hazards"] = hazards_in(f"{r['description']} {r['place']}")
    return out


def analyse(r, photo_path, ai_engine=LOCAL):
    """Structured analysis of one report. Returns (analysis dict, engine used, note)."""
    note = None
    used = LOCAL
    result = local_analysis(r, photo_path)
    if ai_engine == CLAUDE:
        try:
            claude = claude_analysis(r, photo_path)
            # Keep the local photo cues next to Claude's observations.
            claude["observations"] = claude["observations"] + [o for o in result["observations"]
                                                               if o.startswith("Visible-water model")]
            result, used = claude, CLAUDE
        except AIUnavailable as exc:
            note = f"Claude was not available ({exc}); the local engine was used instead."
    text = f"{r['description']} {r['place']}"
    missing = missing_information(r, text)
    for m in result.pop("missing_information", []) or []:
        if m not in missing:
            missing.append(m)
    result["missing_information"] = missing
    if not result.get("recommended_action"):
        result["recommended_action"] = ACTIONS.get(r["category"], "")
    if r["level"] == "high":
        result["recommended_action"] = URGENT["high"] + result["recommended_action"]
    return result, used, note


# -------------------------------------------------------------- routing
GOV_WORDS = re.compile(r"main road|main line|supply line|municipal|government|public pipe|street pipe|"
                       r"manhole|sewer|road|سڑک|سرکاری", re.I)
COMMUNITY_WORDS = re.compile(r"bins?|dustbins?|volunteer|cleanup|clean-up|community|village|"
                             r"school|plant|trees?|awareness|گاؤں|کمیونٹی", re.I)


def suggest_route(r, location):
    """(route, authority type or None, reasons). A reviewer confirms or changes it."""
    cat = r["category"]
    info = CATEGORIES.get(cat, CATEGORIES["water_leak"])
    text = f"{r['description']} {r['place']}"
    reasons = []
    route = info["route"]
    where = (f"within {location['city']}" if location["urban"]
             else f"rural, about {location['km']:.0f} km from {location['city']}")
    if cat == "water_leak":
        reasons.append("Public water pipes are the water utility's responsibility, so this should not be a charity appeal.")
    elif cat == "waterlogging":
        reasons.append("Clearing street drains and standing water is the municipal drainage service's job.")
    elif cat == "drainage":
        reasons.append("Public drains are maintained by the city water and sanitation agency or municipality.")
    elif cat == "garbage":
        if re.search(r"bins?|dustbins?", text, re.I):
            route = "ngo"
            reasons.append("The report asks for bins: installing community bins can be an NGO project, "
                           "while routine collection stays with the municipality.")
        else:
            reasons.append("Routine garbage collection is the municipal waste service's job, "
                           "so it goes to the authority rather than a fundraiser.")
    elif cat == "hand_pump":
        if location["urban"] and GOV_WORDS.search(text):
            route = "gov"
            reasons.append("An urban, publicly installed pump is maintained by the public health engineering department.")
        else:
            reasons.append("Community hand pumps in rural areas are often repaired by NGOs with local volunteers.")
    elif cat == "contamination":
        if r["source_type"] == "tap" or (location["urban"] and GOV_WORDS.search(text)):
            route = "gov"
            reasons.append("Piped supply is the responsibility of the water utility or public health engineering department.")
        else:
            reasons.append("Community wells and pumps can be tested and treated by an NGO; "
                           "a confirmed risk should also be reported to the public health engineering department.")
    elif cat == "sanitation":
        if GOV_WORDS.search(text) and not COMMUNITY_WORDS.search(text):
            route = "gov"
            reasons.append("Public sewers and municipal facilities are the municipality's responsibility.")
        else:
            reasons.append("Community sanitation facilities are often built or repaired by NGOs with the community.")
    elif cat == "cleanup":
        reasons.append("A community cleanup drive suits an NGO with volunteers; the waste service should still collect the bags.")
    elif cat == "plantation":
        reasons.append("Tree planting suits an NGO with volunteers, with the landowner's or authority's agreement.")
    reasons.append(f"Location: {where}.")
    authority = info["authority"] if route == "gov" else None
    if route == "gov":
        reasons.append(f"Suggested authority: {AUTHORITIES[info['authority']]}.")
    return route, authority, reasons


# ------------------------------------------------------------- pathways
PATHWAYS = ("citizen", "ngo", "government")
PATHWAY_ENGINE = "AquaGuard rule-based classifier"
# Things volunteers must never handle: these cases go to professionals or the authority.
UNSAFE_FOR_CITIZENS = re.compile(
    r"\b(?:medical waste|hospital waste|syringes?|needles?|chemicals?|acid|toxic|asbestos|industrial|"
    r"electric\w*|live wires?|wires?|sewage|sewers?|manholes?|gutters?|deep water|drown\w*|dead animals?|"
    r"carcass\w*|fire|burning|smoke|snakes?|collapsed?|سیوریج|گٹر|کیمیکل|بجلی)\b", re.I)
AWARENESS = re.compile(r"\b(?:awareness|aagahi|educate|آگاہی)\b", re.I)
MUNICIPAL_GARBAGE = re.compile(r"\b(?:dump(?:ed|ing|s)?|every day|daily|municipal|trucks?|landfill|"
                               r"collection point|heaps?|mountain of)\b", re.I)
WATER_HEALTH = ("contamination",)


def classify_pathway(r, location, analysis):
    """Recommend who should resolve the case: citizen-, NGO- or government-led.

    Returns {"pathway", "reasons", "citizen_safe", "unsafe", "confidence", "uncertain", "engine"}.
    Rule-based and explained; a person can change it."""
    cat = r["category"]
    text = f"{r['description'] or ''} {r['place'] or ''}"
    size = r["spread"] or 2
    route, _authority, route_reasons = suggest_route(r, location)
    unsafe = sorted({m.group(0).lower() for m in UNSAFE_FOR_CITIZENS.finditer(text)})
    awareness = bool(AWARENESS.search(text))
    citizen_safe = (cat in ("cleanup", "plantation", "garbage") or awareness) and not unsafe \
        and cat not in WATER_HEALTH
    reasons = []
    if cat in ("cleanup", "plantation") and citizen_safe:
        pathway = "citizen"
        reasons.append("A cleanup or tree planting is a low-risk community activity that volunteers can run "
                       "themselves with basic supplies.")
    elif cat == "garbage" and citizen_safe and not re.search(r"bins?|dustbins?", text, re.I) \
            and size < 3 and not MUNICIPAL_GARBAGE.search(text):
        pathway = "citizen"
        reasons.append("Scattered litter in a small area can be cleared safely by volunteers, "
                       "with the municipal waste service collecting the bags.")
    elif awareness and citizen_safe:
        pathway = "citizen"
        reasons.append("An awareness campaign is a low-risk community activity.")
    elif route == "ngo":
        pathway = "ngo"
        reasons.append("This needs specialised skills, equipment or funding, so a verified NGO should lead it.")
    else:
        pathway = "government"
        reasons.append("This involves public infrastructure or a municipal service, so the responsible "
                       "authority must fix it; it should not become a citizen fundraiser.")
    if unsafe:
        reasons.append(f"Not suitable for volunteers: the report mentions {', '.join(unsafe)}. "
                       "Professional or government intervention is recommended.")
    if cat in WATER_HEALTH:
        reasons.append("Drinking water quality needs a laboratory test and professional treatment.")
    if pathway != "citizen" and citizen_safe:
        reasons.append("If no organisation takes it on, volunteers could still help safely.")
    reasons += [x for x in route_reasons if x.startswith("Location")]
    confidence = float(analysis.get("confidence") or 0)
    from .categories import group_of
    # Uncertain when the AI points to a different kind of problem (garbage and cleanup are the
    # same kind), or when nothing in the description supports the citizen's choice.
    same_kind = not analysis.get("category") or group_of(analysis["category"]) == group_of(cat)
    supported = text_scores(text).get(cat, 0) > 0 or (analysis.get("category") == cat and confidence >= 0.5)
    uncertain = not same_kind or not supported
    return {"pathway": pathway, "reasons": reasons, "citizen_safe": citizen_safe, "unsafe": unsafe,
            "awareness": awareness, "confidence": round(confidence, 2), "uncertain": uncertain,
            "engine": PATHWAY_ENGINE}


def review_gate(r, analysis, pathway_info):
    """Does this report need a person before it moves on? Routine, low-risk reports do not.

    Human review stays for suspicious reports (possible duplicates, a reused photo, a photo taken
    far away), uncertain AI results, safety-sensitive problems and photos that may show faces.
    Returns (required, [(kind, reason)]). Financial campaigns are checked later, at publishing."""
    out = []
    for d in analysis.get("duplicates", []):
        out.append(("suspicious", f"Possible duplicate of {d['code']} ({d['why']})."))
    clues = json.loads(r["clues"] or "[]")
    for c in clues:
        if "km from the reported place" in c:
            try:
                km = float(re.search(r"([\d.]+) km", c).group(1))
            except (AttributeError, ValueError):
                km = 99
            if km > 1:
                out.append(("suspicious", c))
        if c.startswith("Looks like the same photo"):
            out.append(("suspicious", c))
    if pathway_info["uncertain"]:
        if analysis.get("category") and analysis["category"] != r["category"]:
            out.append(("uncertain", f"The AI suggests '{analysis['category'].replace('_', ' ')}' "
                                     f"but the citizen chose '{r['category'].replace('_', ' ')}'."))
        else:
            out.append(("uncertain", "Nothing in the description supports the chosen category."))
    if len((r["description"] or "").strip()) < 20:
        out.append(("uncertain", "The description is too short to act on without a person checking it."))
    if pathway_info["unsafe"]:
        out.append(("safety", "Safety-sensitive: " + ", ".join(pathway_info["unsafe"]) + "."))
    if r["category"] in WATER_HEALTH or r["kind"] == "quality":
        out.append(("safety", "Drinking water quality affects health."))
    if "health" in analysis.get("hazards", []):
        out.append(("safety", "The report mentions illness."))
    if r["photo"] and r["faces"] is None:
        out.append(("privacy", "Face blurring was not available: a person must check the photo."))
    elif r["faces"]:
        out.append(("privacy", f"{r['faces']} face(s) were blurred: check the public copy."))
    return bool(out), out


# ------------------------------------------------------- campaign drafts
HEADLINES = {
    "hand_pump": "One village. One pump. A better tomorrow.",
    "contamination": "Clean water shouldn't be a luxury.",
    "water_leak": "Every drop counts.",
    "waterlogging": "Our streets deserve better.",
    "garbage": "Our streets deserve better.",
    "drainage": "Clear drains, healthier streets.",
    "sanitation": "Dignity starts with sanitation.",
    "cleanup": "Don't just wish for change. Be the change.",
    "plantation": "Plant today. Shade tomorrow.",
    "welfare": "Give your time. Change your community.",
}

CAMPAIGN_SCHEMA = {
    "type": "object",
    "properties": {"headline": {"type": "string"}, "caption": {"type": "string"}},
    "required": ["headline", "caption"],
    "additionalProperties": False,
}

CAMPAIGN_SYSTEM = """You write short social media campaign posts for verified NGOs and citizen community organisers on AquaGuard Pakistan.
Use ONLY the facts given. Do not invent beneficiaries, numbers, costs, quotes, stories, dates or evidence.
Every number you write must appear in the facts. Do not say water is safe.
headline: catchy, factual, at most 60 characters. caption: warm, clear and factual, at most 260 characters, no hashtags, no emoji."""


def _numbers(text):
    return {n.replace(",", "") for n in re.findall(r"\d[\d,]*", text or "")}


NO_MONEY = "We don't need money. We need you."
CITIZEN_HEADLINES = {
    "garbage": "Our street, our pride. Let's clean it together.",
    "cleanup": "Don't just wish for change. Be the change.",
    "plantation": "Plant today. Shade tomorrow.",
}


def local_campaign_text(facts):
    citizen = facts.get("organizer_kind") == "citizen"
    headline = (CITIZEN_HEADLINES.get(facts["category"]) if citizen else None) or \
        HEADLINES.get(facts["category"], "Together we can fix this.")
    parts = []
    if facts.get("problem"):
        parts.append(facts["problem"].rstrip(".") + ".")
    if facts.get("plan"):
        parts.append(f"{facts['ngo']} plans to {facts['plan'][0].lower() + facts['plan'][1:].rstrip('.')}.")
    asks = []
    if facts.get("funding_target"):
        asks.append(f"raise Rs {facts['funding_target']:,}")
    if facts.get("volunteer_target"):
        asks.append(f"find {facts['volunteer_target']} volunteers")
    supplies = [s for s in facts.get("supplies") or [] if s.get("qty")]
    if supplies:
        listed = ", ".join(f"{s['qty']} {s['item'].lower()}" for s in supplies[:3])
        asks.append(f"collect {listed}")
    if asks:
        parts.append("Help us " + (", ".join(asks[:-1]) + " and " + asks[-1] if len(asks) > 1 else asks[0]) + ".")
    if not facts.get("funding_target"):
        parts.append(NO_MONEY)
    return headline, " ".join(parts)[:600]


def draft_campaign_text(facts, ai_engine=LOCAL):
    """(headline, caption, engine used, note). Claude output that adds numbers not in the
    facts is rejected and the factual template is used instead."""
    headline, caption = local_campaign_text(facts)
    if ai_engine != CLAUDE:
        return headline, caption, LOCAL, None
    try:
        out = _claude_json(CAMPAIGN_SYSTEM, [{"type": "text", "text": "Facts:\n" + json.dumps(facts, ensure_ascii=False)}],
                           CAMPAIGN_SCHEMA, max_tokens=2000)
        h, c = _without_safe_claims(out["headline"])[:80], _without_safe_claims(out["caption"])[:400]
        allowed = _numbers(json.dumps(facts))
        if not h or not c or not (_numbers(h + " " + c) <= allowed):
            return headline, caption, LOCAL, "Claude's draft added details that are not in the facts, so the factual template was used."
        if not facts.get("funding_target") and NO_MONEY not in c:
            c = f"{c} {NO_MONEY}"
        return h, c, CLAUDE, None
    except AIUnavailable as exc:
        return headline, caption, LOCAL, f"Claude was not available ({exc}); the factual template was used."


def is_water(category):
    return category in WATER
