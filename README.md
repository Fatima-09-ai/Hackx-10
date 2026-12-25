# AquaGuard Pakistan (prototype)

AI-assisted water problem reporting, risk screening and NGO action.

Members of the public report a **leak or standing water** (photo + map pin) or a
**water source** such as a well or hand pump (pH, TDS, turbidity, field test).
AquaGuard screens each report, a reviewer approves it, a verified NGO claims and
fixes it, a reviewer checks the fix, and the community confirms 30 days later
that the repair still works.

The full design is in the project documentation (requirements, architecture,
case lifecycle, rules, data model, tests, risks).

## Run it

Needs Python 3.10 or newer. In this folder:

**Windows**

    py -m venv venv
    venv\Scripts\activate
    pip install -r requirements.txt
    python seed.py
    python run.py

**Linux / macOS**

    python3 -m venv venv
    source venv/bin/activate
    pip install -r requirements.txt
    python seed.py
    python run.py

Open http://127.0.0.1:5000.

`seed.py` creates demo accounts and **made-up** sample reports in Lahore and
Tharparkar. It prints the usernames and random passwords and saves them in
`instance/demo_accounts.txt`. Do not share the `instance` folder.
`python seed.py --reset` deletes everything and starts again.

The street map background needs internet. Without it the pins and lists still work.

## Demo walkthrough (about 5 minutes)

Use two browser windows, one private, so you can be the public in one and staff in the other.

1. **Map** (`/`): sample cases, filters, rounded public pins. Say clearly that the data is made up.
2. **Report** (`/report`): send a leak with any street photo. Note the code you get.
   Send a second leak a few metres away: it is flagged as a possible duplicate.
3. **Reviewer** (`reviewer`): open *My work*, open the new report. See the reasons,
   photo clues and the duplicate suggestion. Merge the duplicate, then approve the
   other with a cause and choose whether the face-blurred photo is public.
4. **NGO** (`ngo_lahore`): claim the case with an estimate and plan. The case page now
   shows the NGO's verified registration, payment channel and simulated pledges.
   Report the fix with an after photo and the money spent.
5. **Reviewer again**: check and confirm the fix (or send it back). The NGO cannot confirm its own work.
6. **Follow-up**: `AG-LHR005` was confirmed 40 days ago, so anyone can vote "still working"
   or "problem returned". Three "problem returned" votes reopen the case.
   (Admins can shorten the delay under *Admin > Follow-up settings* for a live demo.)
7. **Admin** (`admin`): verify the unverified NGO (`ngo_new`), create accounts, and show the
   audit log with its chain check.
8. Switch the language to **اردو** or **سنڌي** in the header.

## Train the photo model

1. Put photos in `dataset/water` and `dataset/no_water`. Aim for 150+ in each, from many
   different streets. Take the dry photos in the same kinds of places, light and angles as
   the wet ones. Use only photos you took or have permission to use.
2. Run `python train_model.py`. It prints precision and recall on the 25% of photos it
   did not train on, and saves `model.joblib` and `model_card.json`.
3. Restart the app. New leak photos now get a model result, and reviewers see the scores.

The model is a random forest on colour, edge and brightness features: simple, fast and
explainable. It only detects visible water; it cannot tell a leak from rain, so the
reviewer records the cause. A pretrained image network is the natural next step.
Only load a `model.joblib` you trained yourself (joblib files can run code).

## Measure agreement with an expert

Ask a water-quality expert to categorise sample readings without seeing AquaGuard's
answer, fill a CSV like `data/expert_review_template.csv`, then:

    python evaluate_risk.py data/your_file.csv

## Run the tests

    python -m pytest -q

54 tests cover the rule boundaries, the never-"safe" rule in every language, the full
case workflow, role permissions, privacy (rounded pins, private photos, GPS removal),
duplicates, the audit chain, CSRF and sign-in limits.

## Files

| Path | Contents |
| --- | --- |
| `run.py` | Starts the web server (local only) |
| `seed.py` | Demo accounts and made-up sample data |
| `train_model.py` | Trains and scores the visible-water model |
| `evaluate_risk.py` | Compares risk categories with an expert's |
| `aquaguard/__init__.py` | App factory, request security, language |
| `aquaguard/views.py` | All pages and the case workflow |
| `aquaguard/db.py` | Schema and database helpers |
| `aquaguard/security.py` | Roles, CSRF, rate limits, audit chain |
| `aquaguard/risk.py` | Water limits and leak priority score |
| `aquaguard/vision.py` | Photo cleaning, clues, face blurring, water model |
| `aquaguard/i18n.py` | English, Urdu and Sindhi interface text |
| `aquaguard/templates/`, `aquaguard/static/` | Pages, styles, map script, Leaflet 1.9.4 |
| `tests/` | Automated tests |

## Safety limit

pH, TDS and turbidity cannot show that water is fit to drink: they do not detect
bacteria, arsenic or fluoride. AquaGuard never labels a source "safe". The best a source
can get is "No flag, lab test still needed".

## Limits and open questions

- Reference limits (pH 6.5 to 8.5, TDS 1,000 mg/L, turbidity 5 NTU) follow Pakistan's 2010
  national drinking-water standards and must be checked against the official copy. The
  medium/high boundaries are a project choice that needs an expert's review.
- Urdu and Sindhi text is a draft and needs native-speaker review.
- Face blurring uses OpenCV's frontal-face detector; it misses side-on or small faces, so
  reviewers still check every photo before making it public.
- Follow-up votes are limited to one per browser; someone clearing cookies can vote again.
- Rate limits are kept in memory and reset when the server restarts.
- The audit chain detects edited or deleted older entries, but not deletion of only the
  newest entries, or forgery by someone holding both the database and the secret key.
- Not built yet: SMS and voice reporting, offline entry, live NGO onboarding, authority
  integration. No real payments: donors pay through the NGO's own channel.
- It runs on your own computer only. Going online needs HTTPS, a production server
  (for example Waitress or Gunicorn behind a reverse proxy) and a security review.
- Legal advice is needed before launch, including whether listing NGO appeals counts as fundraising.
