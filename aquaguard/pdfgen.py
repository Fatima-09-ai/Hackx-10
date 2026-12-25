"""Case report PDFs for NGOs, authorities and staff (fpdf2).

The PDF uses the built-in Helvetica font, which covers Latin text only. Text in
Urdu or Sindhi is replaced by a note pointing to the online case page.
"""
import json
from datetime import datetime
from pathlib import Path

from fpdf import FPDF

from .categories import AUTHORITIES, RESOURCES

GREEN = (6, 95, 70)
INK = (20, 38, 45)
MUTED = (96, 110, 115)
TINT = (236, 245, 240)
CATEGORY_NAMES = {
    "water_leak": "Water leakage", "hand_pump": "Broken hand pump",
    "contamination": "Suspected water contamination", "waterlogging": "Waterlogging",
    "garbage": "Garbage accumulation", "drainage": "Blocked drainage", "sanitation": "Poor sanitation",
    "cleanup": "Community cleanup need", "plantation": "Tree plantation / restoration",
}
LEVELS = {"high": "High", "medium": "Medium", "low": "Low",
          "unflagged": "No flag (lab test still needed)", "unknown": "Not enough data"}
ROUTES = {"ngo": "NGO (AI matching)", "gov": "Government authority", "open": "Open to all verified NGOs",
          "citizen": "Citizen-led (community organiser)"}
PATHWAYS = {"citizen": "Citizen-led", "ngo": "NGO-led", "government": "Government-led"}
REPLACE = {"–": "-", "—": "-", "‘": "'", "’": "'", "“": '"', "”": '"',
           "•": "-", "…": "...", " ": " ", "≥": ">=", "≤": "<="}


def clean(text, note="[Written in Urdu or Sindhi: see the online case page]"):
    """Make text printable with the Latin-1 core font."""
    text = "".join(REPLACE.get(ch, ch) for ch in str(text or ""))
    bad = sum(1 for ch in text if ord(ch) > 255)
    if bad and bad > len(text) * 0.3:
        return note
    return "".join(ch if ord(ch) <= 255 else "?" for ch in text)


class CasePDF(FPDF):
    def __init__(self, code):
        super().__init__(format="A4")
        self.code = code
        self.set_auto_page_break(True, margin=18)
        self.set_margins(16, 16, 16)

    def header(self):
        self.set_fill_color(*GREEN)
        self.rect(0, 0, 210, 12, "F")
        self.set_text_color(255, 255, 255)
        self.set_font("Helvetica", "B", 10)
        self.set_xy(16, 3)
        self.cell(0, 6, "AquaGuard Pakistan  |  Case report", align="L")
        self.set_xy(-76, 3)
        self.cell(60, 6, self.code, align="R")
        self.set_text_color(*INK)
        self.set_y(18)

    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", "", 7.5)
        self.set_text_color(*MUTED)
        self.cell(0, 5, f"Generated {datetime.now():%d %b %Y %H:%M} by the AquaGuard AI workflow. "
                        f"AI output is a prediction for a human to check.  Page {self.page_no()}", align="C")

    def h2(self, text):
        self.ln(3)
        self.set_font("Helvetica", "B", 12)
        self.set_text_color(*GREEN)
        self.cell(0, 7, clean(text), new_x="LMARGIN", new_y="NEXT")
        self.set_draw_color(*GREEN)
        self.line(16, self.get_y(), 194, self.get_y())
        self.ln(2)
        self.set_text_color(*INK)

    def para(self, text, size=9.5, style="", colour=INK):
        self.set_font("Helvetica", style, size)
        self.set_text_color(*colour)
        self.multi_cell(0, 5, clean(text), new_x="LMARGIN", new_y="NEXT")
        self.set_text_color(*INK)

    def bullets(self, items, size=9.5):
        self.set_font("Helvetica", "", size)
        for item in items:
            self.set_x(18)
            self.multi_cell(0, 5, "-  " + clean(item), new_x="LMARGIN", new_y="NEXT")

    def facts(self, rows):
        for label, value in rows:
            if value in (None, ""):
                continue
            self.set_font("Helvetica", "B", 9)
            self.set_text_color(*MUTED)
            self.cell(48, 5.5, clean(label))
            self.set_font("Helvetica", "", 9.5)
            self.set_text_color(*INK)
            self.multi_cell(0, 5.5, clean(value), new_x="LMARGIN", new_y="NEXT")


def is_valid_pdf(path):
    """True when the file exists, is not trivially small, starts with the PDF header and
    ends with the PDF end-of-file marker (what a complete fpdf2 write produces)."""
    try:
        path = Path(path)
        size = path.stat().st_size
        if size < 500:
            return False
        with path.open("rb") as fh:
            head = fh.read(5)
            fh.seek(max(0, size - 1024))
            tail = fh.read()
        return head == b"%PDF-" and b"%%EOF" in tail
    except OSError:
        return False


def build(report, analysis, ranking, photo_path, out_dir, version, extra=None):
    """Write the PDF and return its file name. extra: {"route", "authority", "offer"}."""
    extra = extra or {}
    pdf = CasePDF(report["code"])
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 18)
    pdf.multi_cell(0, 9, clean(CATEGORY_NAMES.get(report["category"], report["category"])),
                   new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(*MUTED)
    pdf.cell(0, 6, clean(f"{report['place']}  |  reported {report['created'][:10]}  |  status: {report['status']}"),
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(*INK)

    if photo_path and Path(photo_path).exists():
        y = pdf.get_y() + 2
        pdf.image(str(photo_path), x=16, y=y, w=90)
        img_h = pdf.get_y() - y
        pdf.set_xy(112, y)
    else:
        img_h = 0
        pdf.ln(2)
        pdf.set_x(16)

    # Key facts box beside the photo
    left = pdf.get_x()
    pdf.set_fill_color(*TINT)
    box_y = pdf.get_y()
    pdf.set_font("Helvetica", "B", 9)
    info = analysis.get("pathway") or {}
    confirmed = report["pathway"] if "pathway" in report.keys() else None
    rows = [("Case ID", report["code"]),
            ("Severity (rules)", LEVELS.get(report["level"], report["level"])),
            ("AI classification", PATHWAYS.get(info.get("pathway"), ROUTES.get(analysis.get("route", {}).get("route"), "-"))),
            ("Confirmed pathway", PATHWAYS.get(confirmed) or ROUTES.get(report["route"], "Waiting for review")),
            ("Reporters", str(report["reporters"])),
            ("Location (exact)", f"{report['lat']:.5f}, {report['lng']:.5f}")]
    width = 194 - left
    for label, value in rows:
        pdf.set_x(left)
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.set_text_color(*MUTED)
        pdf.cell(width, 4.5, clean(label), new_x="LMARGIN", new_y="NEXT", fill=True)
        pdf.set_x(left)
        pdf.set_font("Helvetica", "", 10)
        pdf.set_text_color(*INK)
        pdf.multi_cell(width, 5.5, clean(value), new_x="LMARGIN", new_y="NEXT", fill=True)
    pdf.set_y(max(pdf.get_y(), box_y + img_h) + 4)
    if photo_path:
        pdf.para("Original photograph as submitted, with faces blurred and location data removed.", size=7.5,
                 colour=MUTED)
    pdf.facts([("Place", report["place"]), ("Coordinates", f"{report['lat']:.5f}, {report['lng']:.5f}")])

    pdf.h2("Problem description (from the citizen)")
    pdf.para(report["description"] or "No description given.")
    if report["kind"] == "quality":
        readings = [f"pH {report['ph']:g}" if report["ph"] is not None else None,
                    f"TDS {report['tds']:g} mg/L" if report["tds"] is not None else None,
                    f"Turbidity {report['turbidity']:g} NTU" if report["turbidity"] is not None else None,
                    f"Field test: {report['field_test']}" if report["field_test"] not in (None, "none") else None]
        pdf.facts([("Readings (citizen)", ", ".join(r for r in readings if r) or "None given")])

    pdf.h2("AI analysis (predictions, not verified facts)")
    pdf.facts([("Engine", analysis.get("engine_name", "")),
               ("Suggested category", f"{CATEGORY_NAMES.get(analysis.get('category'), analysis.get('category'))} "
                                      f"({analysis.get('confidence', 0):.0%} confidence)"),
               ("Citizen chose", CATEGORY_NAMES.get(report["category"], report["category"]))])
    if analysis.get("observations"):
        pdf.para("Observations", style="B")
        pdf.bullets(analysis["observations"])
    if analysis.get("severity_reason"):
        pdf.para(f"AI severity estimate: {analysis.get('severity')} - {analysis['severity_reason']}", size=9)

    if info:
        pdf.h2("AI classification (rule-based, a person can change it)")
        pdf.facts([("Recommended", PATHWAYS.get(info.get("pathway"), "-")),
                   ("Classifier", info.get("engine", "")),
                   ("Volunteers could help", "Yes" if info.get("citizen_safe") else "No: needs professionals")])
        pdf.bullets(info.get("reasons", []))
        review = analysis.get("review") or {}
        pdf.para("Routine and low-risk: no central approval needed." if review.get("auto") else
                 "Human review: " + " ".join(review.get("reasons", [])), size=9)

    pdf.h2("Severity (published rules)")
    pdf.bullets(analysis.get("reasons_text", []))

    pdf.h2("Recommended solution")
    pdf.para(analysis.get("recommended_action", ""))
    route = analysis.get("route", {})
    if route.get("reasons"):
        pdf.para("Why this route", style="B")
        pdf.bullets(route["reasons"])

    pdf.h2("Suggested responsible organisation")
    if extra.get("route") == "gov" or (not extra.get("route") and route.get("route") == "gov"):
        pdf.para(extra.get("authority") or AUTHORITIES.get(route.get("authority"), "Local authority"))
    elif ranking:
        top = [r for r in ranking if r["eligible"]][:3]
        if not top:
            pdf.para("No eligible verified NGO was found; the case is open to all verified NGOs.")
        for r in top:
            pdf.para(f"{r['rank']}. {r['org']} - match score {r['score']:.0f}/100", style="B")
            pdf.bullets(r["explanation"], size=8.5)
    else:
        pdf.para("NGO matching runs after a human reviewer approves the case.")

    pdf.h2("Resource requirements")
    est = analysis.get("resources") or {}
    if est:
        pdf.facts([("Volunteers", str(est.get("volunteers") or "None")),
                   ("Funding", (f"Rough range Rs {est['funding']['low']:,} to Rs {est['funding']['high']:,}"
                                if est.get("needs_money") else "No money needed")),
                   ("Professionals", ", ".join(est.get("experts") or []) or None)])
        if est.get("supplies"):
            pdf.para("Equipment and materials", style="B")
            pdf.bullets([f"{x['qty']} {x.get('unit') or ''} - {x['item']}".replace("  ", " ") for x in est["supplies"]])
        if est.get("plan"):
            pdf.para("Suggested action plan", style="B")
            pdf.bullets(est["plan"])
        pdf.para(f"{est.get('engine', 'Rule-based estimate')}: {est.get('funding_note', '')} "
                 "The organiser or NGO confirms every number before publishing.", size=8.5, colour=MUTED)
    else:
        pdf.bullets(RESOURCES.get(report["category"], []))

    if analysis.get("stakeholders"):
        pdf.h2("Recommended stakeholders")
        pdf.bullets([f"{x['who']} - {x['role']}" for x in analysis["stakeholders"]])

    pdf.h2("Uncertainties and review requirements")
    items = list(analysis.get("missing_information", []))
    items += analysis.get("review", {}).get("reasons", [])
    if report["kind"] == "quality" or report["category"] in ("hand_pump", "contamination"):
        items.append("pH, TDS and turbidity cannot show that water is fit to drink; a laboratory test is needed.")
    items.append("AI output is a suggestion: the people responsible at each step check it and can change it.")
    pdf.bullets(dict.fromkeys(items))
    clues = json.loads(report["clues"] or "[]")
    if clues:
        pdf.para("Photo clues for the reviewer", style="B")
        pdf.bullets(clues, size=8.5)

    name = f"{report['code']}-v{version}.pdf"
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    pdf.output(str(Path(out_dir) / name))
    return name
