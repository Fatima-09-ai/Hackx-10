"""Problem categories, feed groups and the routing knowledge the AI workflow uses.

Water stays the flagship: the four water categories keep the original screening
rules (leak priority score and water-quality limits). The other categories use the
general priority score in risk.score_issue.
"""

# kind: which scoring rules apply ("leak", "quality" or "issue").
# route: the usual responsible party ("gov" = public authority, "ngo" = NGO / volunteers).
# authority: suggested authority type (key into AUTHORITIES) when the route is "gov".
CATEGORIES = {
    "water_leak":    {"group": "water", "kind": "leak", "route": "gov", "authority": "water", "icon": "drop"},
    "hand_pump":     {"group": "water", "kind": "issue", "route": "ngo", "authority": "phed", "icon": "pump"},
    "contamination": {"group": "water", "kind": "quality", "route": "ngo", "authority": "phed", "icon": "flask"},
    "waterlogging":  {"group": "water", "kind": "leak", "route": "gov", "authority": "drainage", "icon": "waves"},
    "garbage":       {"group": "garbage", "kind": "issue", "route": "gov", "authority": "waste", "icon": "trash"},
    "drainage":      {"group": "sanitation", "kind": "issue", "route": "gov", "authority": "drainage", "icon": "grate"},
    "sanitation":    {"group": "sanitation", "kind": "issue", "route": "ngo", "authority": "municipal", "icon": "home"},
    "cleanup":       {"group": "garbage", "kind": "issue", "route": "ngo", "authority": "waste", "icon": "broom"},
    "plantation":    {"group": "environment", "kind": "issue", "route": "ngo", "authority": "forest", "icon": "leaf"},
}
WATER = ("water_leak", "hand_pump", "contamination", "waterlogging")

# Feed filter groups, in display order. "welfare" exists only for NGO campaigns.
GROUPS = ("water", "garbage", "sanitation", "environment", "welfare")
GROUP_ICONS = {"water": "drop", "garbage": "trash", "sanitation": "grate",
               "environment": "leaf", "welfare": "heart"}
CAMPAIGN_CATEGORIES = tuple(CATEGORIES) + ("welfare",)


def group_of(category):
    return "welfare" if category == "welfare" else CATEGORIES.get(category, {}).get("group", "water")


def categories_in(group):
    if group == "welfare":
        return ("welfare",)
    return tuple(c for c, info in CATEGORIES.items() if info["group"] == group)


# Suggested authority types. These are suggestions for a human reviewer, not
# integrations: AquaGuard does not send anything to any government office.
AUTHORITIES = {
    "water": "City water and sanitation agency (WASA) or the local municipal committee",
    "drainage": "City water and sanitation agency (WASA) or the municipal drainage department",
    "waste": "Municipal solid-waste management company or the local municipal committee",
    "phed": "District Public Health Engineering Department",
    "municipal": "Local municipal committee or union council",
    "forest": "District forest department or the parks and horticulture authority",
}

# Main cities, used to tell urban reports from rural ones (centre, radius in km).
CITIES = {
    "Karachi": (24.8607, 67.0011, 35), "Lahore": (31.5204, 74.3587, 25),
    "Islamabad": (33.6844, 73.0479, 20), "Rawalpindi": (33.5651, 73.0169, 15),
    "Faisalabad": (31.4504, 73.1350, 15), "Multan": (30.1575, 71.5249, 15),
    "Peshawar": (34.0151, 71.5249, 15), "Quetta": (30.1798, 66.9750, 15),
    "Hyderabad": (25.3960, 68.3578, 15), "Gujranwala": (32.1877, 74.1945, 12),
    "Sialkot": (32.4945, 74.5229, 10), "Sukkur": (27.7052, 68.8574, 10),
}

# Volunteer role templates offered to NGOs. qualified_only roles need a declared
# qualification and NGO approval (technical repairs, hazardous waste).
VOLUNTEER_ROLES = {
    "cleanup": {"qualified_only": False},
    "plantation": {"qualified_only": False},
    "awareness": {"qualified_only": False},
    "documentation": {"qualified_only": False},
    "logistics": {"qualified_only": False},
    "technical": {"qualified_only": True},
    "hazardous": {"qualified_only": True},
}

# Preliminary resources by category, for the case PDF. No costs: those come from
# the responsible organisation after inspection.
RESOURCES = {
    "water_leak": ["Pipe fitter or plumbing crew", "Replacement pipe section, clamps and joints",
                   "Excavation and road reinstatement", "Coordination with the water utility"],
    "hand_pump": ["Hand pump mechanic", "Replacement parts (cylinder, washers, rods, chain) after inspection",
                  "Water quality test after repair (field kit or laboratory)", "Caretaker training for the community"],
    "contamination": ["Laboratory test (bacteria, arsenic, fluoride, nitrate)", "Field test kit",
                      "Temporary alternative water source if risk is confirmed",
                      "Treatment option chosen by a water engineer"],
    "waterlogging": ["Drain clearing crew and suction equipment", "Inspection of blocked inlets",
                     "Coordination with the drainage authority"],
    "garbage": ["Waste collection vehicle and crew", "Gloves, bags and tools for any community help",
                "Bins or collection point if the problem keeps returning"],
    "drainage": ["Drain clearing crew and tools", "Proper disposal of removed silt and waste",
                 "Grate or cover repair if broken"],
    "sanitation": ["Sanitation engineer assessment", "Materials for repair or construction",
                   "Hygiene awareness sessions"],
    "cleanup": ["Volunteer team with team leader", "Gloves, bags, rakes and first-aid kit",
                "Pickup arranged with the waste collection service"],
    "plantation": ["Saplings of local species", "Digging tools and watering plan",
                   "Agreement with the landowner or authority", "Volunteer team and caretakers"],
}

# Keywords for the local text classifier (English, Roman Urdu and Urdu script).
KEYWORDS = {
    "water_leak": ["leak", "leaking", "burst", "pipe", "pipeline", "main", "bubbling", "spray", "spraying",
                   "paani beh", "pani beh", "pipe phat", "لیک", "پائپ", "پانی بہہ"],
    "hand_pump": ["hand pump", "handpump", "pump", "nalka", "naalka", "handle", "pump broken",
                  "ہینڈ پمپ", "نلکا", "هينڊ پمپ"],
    "contamination": ["dirty water", "smell", "smelly", "colour", "color", "taste", "salty", "brown water",
                      "yellow", "cloudy", "muddy", "contaminated", "sick", "diarrhoea", "diarrhea",
                      "arsenic", "fluoride", "bacteria", "ganda pani", "gandah", "گندا پانی", "آلودہ"],
    "waterlogging": ["standing water", "waterlogged", "waterlogging", "flooded", "flood", "rainwater",
                     "puddle", "pond", "knee deep", "barish", "بارش", "کھڑا پانی", "جمع پانی"],
    "garbage": ["garbage", "rubbish", "trash", "waste", "litter", "dump", "dumping", "plastic", "kachra",
                "kooda", "kuda", "bins", "dustbin", "کچرا", "کوڑا", "ڪچرو"],
    "drainage": ["drain", "drainage", "nullah", "nala", "naala", "sewer", "manhole", "gutter", "clogged",
                 "blocked drain", "overflowing", "نالہ", "نالی", "گٹر", "سیوریج"],
    "sanitation": ["toilet", "latrine", "sanitation", "open defecation", "washroom", "hygiene", "sewage",
                   "بیت الخلا", "لیٹرین", "صفائی"],
    "cleanup": ["clean up", "cleanup", "clean-up", "volunteers", "cleaning drive", "park cleaning",
                "beach", "safai", "صفائی مہم"],
    "plantation": ["tree", "trees", "plant", "plantation", "sapling", "saplings", "green", "deforestation",
                   "shade", "darakht", "پودے", "درخت", "شجرکاری"],
}

# Hazards mentioned in a description raise priority (+1 each, up to 2).
HAZARDS = {
    "children": ["child", "children", "kids", "school", "bachay", "bachche", "بچے", "اسکول"],
    "health": ["sick", "ill", "disease", "diarrhoea", "diarrhea", "cholera", "typhoid", "dengue",
               "fever", "بیمار", "بیماری"],
    "vectors": ["mosquito", "mosquitoes", "flies", "rats", "snake", "مچھر", "مکھی"],
    "traffic": ["road", "accident", "traffic", "motorbike", "cars", "سڑک", "حادثہ"],
    "duration": ["week", "weeks", "month", "months", "days", "ہفتے", "مہینے", "دن"],
}
