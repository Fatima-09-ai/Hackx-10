# AquaGuard Pakistan

**Report. Donate. Volunteer. Transform.**

An agentic, AI-assisted environmental welfare platform that connects citizens, NGOs,
donors, volunteers and government authorities. Water stays the flagship use case
(from the LUMS HackX Spades proposal); the same workflow now covers garbage,
sanitation, blocked drainage, community cleanups and tree plantation.

- **Citizens** report a problem in four steps (photo, description, location, submit).
  AI suggests the category; the water-quality rules and their safety limits are unchanged.
- **The AquaGuard agent** analyses each report, screens severity and duplicates, suggests who
  should act (government authority or NGO), writes a case PDF, ranks verified NGOs, offers the
  case to one NGO at a time and drafts campaigns. Every step's real status is stored and shown.
- **Three resolution pathways**: the AI recommends **citizen-led** (cleanups, tree planting,
  awareness), **NGO-led** (specialist work such as pumps and water treatment) or
  **government-led** (public pipes, drains, municipal services), with reasoning, severity, a suggested
  solution, a resource estimate and the stakeholders. Citizens can **lead a campaign themselves**
  when the work is suitable for volunteers; no NGO is needed.
- **Decentralised decisions**: routine, low-risk reports go ahead without a central administrator.
  A person still reviews suspicious reports (possible duplicates, reused photos), uncertain AI
  results, safety-sensitive problems, photos with faces, and any campaign that asks for money.
- **The public feed** shows reviewed citizen posts and approved NGO campaigns, with simulated
  donations, volunteer registration, likes, comments, shares and saves.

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

Open http://127.0.0.1:5000. The street map background needs internet; everything else works offline.

`python seed.py` only **adds** what is missing and never deletes data. It upgrades an older
database in place (every row is kept). `python seed.py --reset` deletes everything and builds a
clean demo. Demo usernames and random passwords are printed and saved in
`instance/demo_accounts.txt` (do not share the `instance` folder).

### Demo accounts (all fictional)

| Username | Role | Use it to |
| --- | --- | --- |
| `citizen` | Citizen (Ayesha) | Donate, volunteer, comment, see My Impact and badges |
| `reviewer` | Reviewer | Review AI-analysed reports, approve campaigns, verify resolutions |
| `admin` | Admin | Dashboard, NGO verification and matching profiles, accounts, audit log |
| `ngo_karachi` | Verified NGO (demo) | Has an AI-matched offer waiting (AG-KHI002) |
| `ngo_green`, `ngo_thar`, `ngo_lahore`, `ngo_trees` | Verified NGOs | Manage live campaigns and volunteers |
| `ngo_new` | Unverified NGO | Shows what verification blocks |
| `authority_lhr` | Government office (demo) | Works a government-route case (AG-LHR010) |

## Decentralised resolution

| Pathway | Who leads | Timeline (each stage only completes on a real event) |
| --- | --- | --- |
| Citizen-led | The reporting citizen as community organiser | Reported, AI analysed, Campaign published, Resources gathered, Action started, Resolved |
| NGO-led | The best-matched verified NGO that accepts | Reported, AI analysed, NGO matched, NGO accepted, Action started, Resolved |
| Government-led | The responsible authority | Reported, AI analysed, PDF generated, Submitted to authority, In progress, Resolved |

- **Classification and estimates are rule-based** (`aquaguard/ai.py` `classify_pathway`,
  `aquaguard/resources.py`) and labelled as such. Claude, when switched on, still only does the photo
  analysis and campaign wording. Funding is estimated only for NGO work that needs parts or services,
  as a rough range to confirm after inspection.
- **Low-risk check** (`ai.review_gate`): routine reports move on automatically. Suspicious, uncertain,
  safety-sensitive or face-containing reports wait for a reviewer, who can choose any pathway.
- **Community campaigns**: the organiser edits the AI's volunteers, supplies and plan, previews the
  AI-drafted post and publishes it. With no money and no hazardous roles, nobody else must approve it.
  Citizens never collect money ("We don't need money. We need you."). Donations go only to verified
  organisations and are still simulated.
- **Supplies**: people pledge supplies or equipment; organisers mark them received. Each campaign
  shows what is needed, available and still missing (volunteers, supplies, money).
- **Government cases are never marked submitted by the app** unless the authority has an AquaGuard
  account (in-app delivery). Otherwise the reporter or staff submit the case PDF themselves and record
  the channel and reference number.
- **Resolution**: a routine case without money is resolved by the organiser's or organisation's
  after photo, and the community can still reopen it. Money, drinking water, flagged reports and fixes
  recorded on an authority's behalf go to a reviewer.
- **Database**: schema version 3 adds columns and a `supply_pledges` table. Nothing is rebuilt, and the
  app copies the database to `instance/backups/` before upgrading.

## Recommended hackathon demo (about 8 minutes)

Use two browser windows (one private) so you can be the public in one and staff in the other.

1. **Feed** (`/`): the Instagram-style home. Point out the verified badges, funding and volunteer
   bars, category stories, For You / Nearby / Following. Say clearly that NGOs and payments are fictional.
2. **Campaign page**: open "Cleaner streets for Lahore". Show About (plan, budget, timeline, roles),
   Updates and Impact tabs.
3. **Citizen** (`citizen`): donate Rs 500 (simulated, labelled), register as a volunteer for
   "Plant today. Shade tomorrow." (she is already on the Lahore cleanup team), then open
   **My Impact** to see the donation, upcoming activities and badges.
4. **Citizen-led** (`citizen`): open `AG-LHR020` and its live campaign: "We don't need money. We need
   you.", volunteers and supplies with needed/available/missing, no Donate button. Open `AG-LHR021`
   and click **Become the community organiser**: the AI's volunteers, supplies and plan are prefilled;
   edit, draft the post, preview and **Publish now**, with no admin involved. Pledge supplies from another
   account and watch the gap close.
5. **Government-led**: open `AG-RWP001` as `citizen`: the PDF is generated, but "Submitted to authority"
   stays open until you record a real submission (channel and reference number). Report a new problem
   (`/report`), for example "burst pipe on the main road", to see the AI choose the pathway live.
6. **Reviewer** (`reviewer`): open `AG-LHR009`, or report something unclear or unsafe (for example
   "syringes in the park") to see it held for review. Show the AI analysis (predictions
   labelled apart from facts), missing information, duplicates, the case PDF and the suggested route.
   Approve with the **NGO** route for the bins report: the agent ranks NGOs (40/30/20/10) and offers it.
   Approve a pipe leak with the **government** route: no fundraiser is created.
7. **NGO** (`ngo_karachi`): open the NGO portal, see the match score and explanation, download the PDF,
   accept with a plan, budget, target and volunteer roles. The agent drafts the campaign from those
   facts only; edit and submit it. (Decline instead to show the offer moving to the next NGO.)
8. **Reviewer or admin**: approve the campaign; the NGO publishes it and it appears in the feed.
9. **NGO**: approve volunteers, mark attendance, post an update or receipt, mark work started and
   submit the resolution with an after photo. **Reviewer** verifies it; the campaign closes.
10. **Admin** (`admin`): dashboard statistics, campaign approval, government routing, funding and
   volunteer monitoring, NGO verification, PDFs, and the tamper-evident audit log.
11. Switch to **اردو** or **سنڌي**: the whole public app turns right-to-left.

## Put it online (free, no card)

The app is split across two free hosts:

- **Backend, PythonAnywhere** (`pythonanywhere_app.py`): the Flask app with its SQLite database
  and photos on one always-on server, so data is kept.
- **Frontend, Vercel** (`vercel.json`): serves `aquaguard/static` (CSS, JS, fonts, map files, demo
  photos) from Vercel's CDN and forwards every other request to the backend. Visitors use the
  Vercel address. `.vercelignore` uploads only the static folder, so the database and keys
  never reach Vercel.

Steps:

1. Sign up for a free **Beginner** account on pythonanywhere.com and open a **Bash console**:

       git clone -b deploy https://github.com/Fatima-09-ai/Hackx-10.git
       cd Hackx-10
       python3.12 pythonanywhere_app.py

   This installs the packages, seeds the demo (passwords are printed and saved in
   `instance/demo_accounts.txt`) and prints three lines for the WSGI file.
2. **Web** tab: Add a new web app > Manual configuration > Python 3.12. Open the WSGI
   configuration file, replace its contents with the three printed lines, save, and Reload.
3. Put `https://<username>.pythonanywhere.com` in the `rewrites` in `vercel.json`, then run
   `npx vercel login` once and `python deploy_vercel.py`.

To update the backend: `git pull` in `~/Hackx-10`, then Reload. Free web apps must be renewed
every three months on the Web tab.

Online settings, all off unless set: `AQUAGUARD_PUBLIC_HOST` (the address visitors use),
`AQUAGUARD_SECURE_COOKIES`, `AQUAGUARD_AGENT_SYNC` (no background threads), `AQUAGUARD_SQLITE_JOURNAL`
(`DELETE` on network disks), `AQUAGUARD_MAX_UPLOAD_MB` (browsers shrink bigger photos first),
`AQUAGUARD_PROXY_HOPS`, `AQUAGUARD_FRESH_SESSIONS` and `AQUAGUARD_DEMO_PASSWORD`.

Limits: PythonAnywhere's free plan can only reach approved websites, so the local AI engine is
used; one worker serves one request at a time; all visitors arrive through Vercel, so rate limits
are shared between them. `deploy_vercel.py backend`, `Dockerfile` and `render.yaml` set up the
backend on Vercel, Hugging Face or Render instead (see each file for its limits).

## The AI and how to turn on Claude

By default everything runs locally and offline: a keyword classifier (English, Roman Urdu, Urdu)
and simple photo cues for the category, the trained visible-water model if present, the published
priority and water-quality rules, a routing rule base, and factual campaign templates.

To use Claude for photo/description analysis and campaign wording, set an API key before starting:

    set ANTHROPIC_API_KEY=...      (Windows)       export ANTHROPIC_API_KEY=...   (Linux/macOS)
    python run.py

Set `AQUAGUARD_AI=local` to force the local engine. Claude only sees the face-blurred photo with
location data removed. Its text is filtered so it never claims water is safe, campaign drafts that
add numbers not in the NGO's facts are rejected, and any error falls back to the local engine.

Train the visible-water photo model as before: put photos in `dataset/water` and `dataset/no_water`
(150+ each) and run `python train_model.py`.

## Case lifecycle

- **NGO route:** Reported → AI analysed → Human reviewed → NGO matched → NGO accepted → Campaign
  approved → Fundraising & volunteers → In progress → Resolution submitted → Resolution verified.
- **Government route:** Reported → AI analysed → Human reviewed → Authority assigned → In progress →
  Resolution submitted → Resolution verified.
- **Open route** (the original flow): approved cases any verified NGO can claim; also used when no
  NGO is eligible.

Reaching a funding target never resolves a case: only verified evidence does. Three "problem
returned" votes after the follow-up period still reopen a verified case.

## Tests

    python -m pytest -q

89 tests cover the three resolution pathways end to end, the low-risk check, supply pledges,
the database upgrade with its backup and the new PDF sections, plus the original rules, privacy, security and workflow, plus the database upgrade
keeping every row, the agent steps and PDF, smart routing, the matching formula, the full NGO and
government lifecycles, campaign approval, donation validation and idempotency, volunteer
overbooking and qualified-only roles, the feed and reactions, sign-up, the Claude fallbacks, and
the online settings behind proxies.

## Files

| Path | Contents |
| --- | --- |
| `run.py`, `seed.py` | Start the server; demo data (add-only, or `--reset`) |
| `aquaguard/views.py` | Reporting, case pages, review, claim, start, fix, verify, sign-in |
| `aquaguard/social.py` | Feed, explore, campaigns, donations, volunteering, reactions, profiles, My Impact |
| `aquaguard/portal.py` | NGO portal, offers, campaign editor and approval, PDFs, admin dashboard |
| `aquaguard/agent.py` | The stateful AI workflow and its stored step progress |
| `aquaguard/ai.py` | Local analysis, optional Claude, routing and campaign drafting |
| `aquaguard/resources.py` | Rule-based resource estimates (volunteers, supplies, funding) and the needed/available gap |
| `aquaguard/matching.py` | NGO ranking (expertise 40%, coverage 30%, availability 20%, performance 10%) |
| `aquaguard/pdfgen.py` | Case report PDFs |
| `aquaguard/categories.py` | Categories, feed groups, authorities, volunteer roles, keywords |
| `aquaguard/risk.py` | Water limits, leak score and the general priority score |
| `aquaguard/db.py` | Schema and the numbered, data-preserving migrations |
| `aquaguard/i18n.py`, `i18n_extra.py` | English, Urdu and Sindhi text |
| `aquaguard/static/demo/` | Openly licensed demo photos with `CREDITS.json` (shown at `/credits`) |
| `tests/` | Automated tests |

## Safety limit

pH, TDS and turbidity cannot show that water is fit to drink: they do not detect bacteria, arsenic
or fluoride. AquaGuard never labels a source "safe" (tested in every language, and Claude's text is
filtered). The best a source can get is "No flag, lab test still needed".

## Limits and open questions

- **Demo payments only.** No money moves and no card data is collected. Real donations must go
  through each verified NGO's official channel; get legal advice on whether listing appeals counts
  as fundraising before any launch.
- **Fictional organisations.** All NGOs and the authority account are invented. Suggested authority
  types (e.g. WASA) are suggestions for a reviewer; nothing is sent to any government office.
- **Demo photos** are Wikimedia Commons images used for illustration; they were not taken at those
  projects. Replace them with the NGO's own photos for real use.
- The local AI is simple and explainable, not a deep model; the photo cues are weak. Claude improves
  analysis but still needs human review. The visible-water model is untrained until you add photos.
- Water limits (pH 6.5–8.5, TDS 1,000 mg/L, turbidity 5 NTU) must be checked against the official
  2010 NSDWQ copy, and the medium/high boundaries need an expert's review.
- Urdu and Sindhi text is a draft for native-speaker review. Staff and NGO portals are English only.
  The case PDF prints Urdu or Sindhi descriptions as a note pointing to the case page.
- Offers have no time limit yet; an admin can reassign by changing the NGO's availability.
- Follow-up votes are one per browser; rate limits are in memory and reset on restart.
- The online demo (above) is for showing the prototype with fictional data. Real use still needs
  a persistent database, a background job queue instead of threads, and a security review.
