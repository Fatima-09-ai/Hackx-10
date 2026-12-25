"""SQLite schema, safe migrations and connection helpers.

The database is upgraded in numbered steps (see MIGRATIONS). Each step runs once,
inside one transaction, and copies every existing row: nothing is deleted. A new
database is created at version 1 and then upgraded the same way, so the upgrade
path is exercised by every test run.
"""
import os
import sqlite3
from datetime import datetime
from pathlib import Path

from flask import current_app, g

# WAL lets the background AI workflow write while pages are being served. Network disks
# (PythonAnywhere) lack the shared memory WAL needs: set AQUAGUARD_SQLITE_JOURNAL=DELETE there.
JOURNAL_MODES = {"WAL", "DELETE", "TRUNCATE", "PERSIST"}

# ---------------------------------------------------------------- version 1
SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY,
  username TEXT UNIQUE NOT NULL COLLATE NOCASE,
  pw TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('reviewer','ngo','admin')),
  org TEXT,
  reg_no TEXT, authority TEXT, payment_info TEXT,
  verified_at TEXT, verified_by TEXT,
  created TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS reports(
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  created TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('leak','quality')),
  lat REAL NOT NULL, lng REAL NOT NULL,
  place TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
  source_type TEXT,
  photo TEXT, photo_pub TEXT, photo_hash TEXT,
  photo_public INTEGER NOT NULL DEFAULT 0, faces INTEGER,
  clues TEXT NOT NULL DEFAULT '[]',
  ai_label TEXT, ai_conf REAL,
  ph REAL, tds REAL, turbidity REAL, field_test TEXT,
  spread INTEGER, blocked INTEGER,
  level TEXT NOT NULL, reasons TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'new'
    CHECK(status IN ('new','reviewed','assigned','fixed','confirmed','rejected','merged')),
  dup_of INTEGER REFERENCES reports(id),
  merged_into INTEGER REFERENCES reports(id),
  reporters INTEGER NOT NULL DEFAULT 1,
  cause TEXT,
  ngo_id INTEGER REFERENCES users(id),
  estimate INTEGER, plan TEXT, claimed_at TEXT,
  spent INTEGER, proof TEXT, proof_pub TEXT, retest TEXT, fixed_at TEXT,
  recheck_note TEXT, confirmed_at TEXT,
  reopened INTEGER NOT NULL DEFAULT 0);

CREATE INDEX IF NOT EXISTS reports_status ON reports(status);

CREATE TABLE IF NOT EXISTS pledges(
  id INTEGER PRIMARY KEY,
  report_id INTEGER NOT NULL REFERENCES reports(id),
  amount INTEGER NOT NULL,
  at TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS followups(
  id INTEGER PRIMARY KEY,
  report_id INTEGER NOT NULL REFERENCES reports(id),
  round INTEGER NOT NULL,
  verdict TEXT NOT NULL CHECK(verdict IN ('working','returned')),
  voter TEXT NOT NULL,
  at TEXT NOT NULL,
  UNIQUE(report_id, round, voter));

CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY,
  at TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
  code TEXT NOT NULL, detail TEXT NOT NULL, mac TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS meta(
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL);
"""

# ---------------------------------------------------------------- version 2
# Citizens and authorities get accounts; reports gain categories, routing and AI
# analysis; campaigns, donations, volunteering and the social feed are added.
ROLES = ("citizen", "reviewer", "ngo", "admin", "authority")
REPORT_KINDS = ("leak", "quality", "issue")
REPORT_STATUSES = ("new", "analyzed", "reviewed", "matched", "accepted", "funding",
                   "authority", "assigned", "fixed", "confirmed", "rejected", "merged")

USERS_V2 = f"""
CREATE TABLE users_v2(
  id INTEGER PRIMARY KEY,
  username TEXT UNIQUE NOT NULL COLLATE NOCASE,
  pw TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ({','.join(repr(r) for r in ROLES)})),
  org TEXT,
  reg_no TEXT, authority TEXT, payment_info TEXT,
  verified_at TEXT, verified_by TEXT,
  created TEXT NOT NULL,
  display_name TEXT, city TEXT, bio TEXT,
  interests TEXT NOT NULL DEFAULT '[]', skills TEXT, availability TEXT,
  updates_seen TEXT);
"""

REPORTS_V2 = f"""
CREATE TABLE reports_v2(
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  created TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ({','.join(repr(k) for k in REPORT_KINDS)})),
  lat REAL NOT NULL, lng REAL NOT NULL,
  place TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
  source_type TEXT,
  photo TEXT, photo_pub TEXT, photo_hash TEXT,
  photo_public INTEGER NOT NULL DEFAULT 0, faces INTEGER,
  clues TEXT NOT NULL DEFAULT '[]',
  ai_label TEXT, ai_conf REAL,
  ph REAL, tds REAL, turbidity REAL, field_test TEXT,
  spread INTEGER, blocked INTEGER,
  level TEXT NOT NULL, reasons TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'new'
    CHECK(status IN ({','.join(repr(s) for s in REPORT_STATUSES)})),
  dup_of INTEGER REFERENCES reports(id),
  merged_into INTEGER REFERENCES reports(id),
  reporters INTEGER NOT NULL DEFAULT 1,
  cause TEXT,
  ngo_id INTEGER REFERENCES users(id),
  estimate INTEGER, plan TEXT, claimed_at TEXT,
  spent INTEGER, proof TEXT, proof_pub TEXT, retest TEXT, fixed_at TEXT,
  recheck_note TEXT, confirmed_at TEXT,
  reopened INTEGER NOT NULL DEFAULT 0,
  category TEXT NOT NULL DEFAULT 'water_leak',
  user_id INTEGER REFERENCES users(id),
  route TEXT CHECK(route IN ('ngo','gov','open')),
  authority_name TEXT,
  authority_id INTEGER REFERENCES users(id),
  analysis TEXT,
  pdf TEXT,
  credit TEXT,
  started_at TEXT,
  anonymous INTEGER NOT NULL DEFAULT 0);
"""

V1_REPORT_COLUMNS = (
    "id, code, created, kind, lat, lng, place, description, source_type, photo, photo_pub, "
    "photo_hash, photo_public, faces, clues, ai_label, ai_conf, ph, tds, turbidity, field_test, "
    "spread, blocked, level, reasons, status, dup_of, merged_into, reporters, cause, ngo_id, "
    "estimate, plan, claimed_at, spent, proof, proof_pub, retest, fixed_at, recheck_note, "
    "confirmed_at, reopened")
V1_USER_COLUMNS = ("id, username, pw, role, org, reg_no, authority, payment_info, verified_at, "
                   "verified_by, created")

NEW_TABLES_V2 = """
CREATE INDEX IF NOT EXISTS reports_status ON reports(status);
CREATE INDEX IF NOT EXISTS reports_category ON reports(category);
CREATE INDEX IF NOT EXISTS reports_user ON reports(user_id);

-- Organisation profiles used for NGO matching (and authority accounts).
CREATE TABLE IF NOT EXISTS org_profiles(
  user_id INTEGER PRIMARY KEY REFERENCES users(id),
  city TEXT, lat REAL, lng REAL,
  areas TEXT NOT NULL DEFAULT '[]',          -- [{"name", "lat", "lng", "radius_km"}]
  expertise TEXT NOT NULL DEFAULT '[]',      -- report categories it handles
  capacity INTEGER NOT NULL DEFAULT 3,       -- cases it can run at once
  available INTEGER NOT NULL DEFAULT 1,
  rating REAL NOT NULL DEFAULT 0.7,          -- record before AquaGuard, 0..1
  past_projects INTEGER NOT NULL DEFAULT 0,
  tagline TEXT, bio TEXT,
  demo INTEGER NOT NULL DEFAULT 0);

-- Every step the AI workflow runs, with its real status and result.
CREATE TABLE IF NOT EXISTS agent_steps(
  id INTEGER PRIMARY KEY,
  report_id INTEGER REFERENCES reports(id),
  campaign_id INTEGER REFERENCES campaigns(id),
  phase TEXT NOT NULL, step TEXT NOT NULL, position INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK(status IN ('pending','running','done','failed','skipped')),
  engine TEXT, summary TEXT, output TEXT,
  created TEXT NOT NULL, started TEXT, finished TEXT);
CREATE INDEX IF NOT EXISTS agent_steps_report ON agent_steps(report_id);
CREATE INDEX IF NOT EXISTS agent_steps_campaign ON agent_steps(campaign_id);

-- A case offered to one NGO at a time, best match first.
CREATE TABLE IF NOT EXISTS offers(
  id INTEGER PRIMARY KEY,
  report_id INTEGER NOT NULL REFERENCES reports(id),
  ngo_id INTEGER NOT NULL REFERENCES users(id),
  rank INTEGER NOT NULL, score REAL NOT NULL,
  breakdown TEXT NOT NULL, explanation TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'offered'
    CHECK(status IN ('offered','accepted','declined','withdrawn')),
  note TEXT, created TEXT NOT NULL, responded_at TEXT);
CREATE INDEX IF NOT EXISTS offers_report ON offers(report_id);

CREATE TABLE IF NOT EXISTS campaigns(
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  report_id INTEGER REFERENCES reports(id),
  ngo_id INTEGER NOT NULL REFERENCES users(id),
  category TEXT NOT NULL,
  headline TEXT NOT NULL, caption TEXT NOT NULL DEFAULT '',
  problem TEXT NOT NULL DEFAULT '', plan TEXT NOT NULL DEFAULT '',
  budget TEXT NOT NULL DEFAULT '[]',         -- [{"item", "amount"}]
  funding_target INTEGER NOT NULL DEFAULT 0,
  volunteer_target INTEGER NOT NULL DEFAULT 0,
  timeline TEXT NOT NULL DEFAULT '[]',       -- [{"when", "what"}]
  place TEXT NOT NULL, lat REAL NOT NULL, lng REAL NOT NULL,
  event_date TEXT, event_start TEXT, event_end TEXT,
  eligibility TEXT, safety TEXT,
  photos TEXT NOT NULL DEFAULT '[]',         -- public (face-blurred) upload names
  credit TEXT,
  status TEXT NOT NULL DEFAULT 'draft'
    CHECK(status IN ('draft','submitted','approved','live','closed','rejected')),
  review_note TEXT,
  created TEXT NOT NULL, submitted_at TEXT, approved_at TEXT, approved_by TEXT,
  published_at TEXT, closed_at TEXT,
  ai_engine TEXT, ai_draft TEXT,
  demo INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS campaigns_status ON campaigns(status);

-- Simulated donations: no money moves. The nonce stops double submission.
CREATE TABLE IF NOT EXISTS donations(
  id INTEGER PRIMARY KEY,
  campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  amount INTEGER NOT NULL CHECK(amount > 0),
  nonce TEXT UNIQUE NOT NULL,
  created TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS donations_campaign ON donations(campaign_id);

CREATE TABLE IF NOT EXISTS volunteer_roles(
  id INTEGER PRIMARY KEY,
  campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
  role TEXT NOT NULL,                        -- key such as 'cleanup' or a custom name
  slots INTEGER NOT NULL CHECK(slots > 0),
  qualified_only INTEGER NOT NULL DEFAULT 0, -- technical repairs, hazardous waste
  description TEXT);

CREATE TABLE IF NOT EXISTS volunteer_signups(
  id INTEGER PRIMARY KEY,
  campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
  role_id INTEGER NOT NULL REFERENCES volunteer_roles(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  status TEXT NOT NULL DEFAULT 'applied'
    CHECK(status IN ('applied','approved','declined','attended','no_show','cancelled')),
  qualification TEXT, hours REAL,
  created TEXT NOT NULL, decided_at TEXT,
  UNIQUE(campaign_id, user_id));

CREATE TABLE IF NOT EXISTS reactions(
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  target TEXT NOT NULL CHECK(target IN ('report','campaign')),
  target_id INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('like','save','support')),
  created TEXT NOT NULL,
  UNIQUE(user_id, target, target_id, kind));
CREATE INDEX IF NOT EXISTS reactions_target ON reactions(target, target_id);

CREATE TABLE IF NOT EXISTS comments(
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  target TEXT NOT NULL CHECK(target IN ('report','campaign')),
  target_id INTEGER NOT NULL,
  body TEXT NOT NULL,
  hidden INTEGER NOT NULL DEFAULT 0,
  created TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS comments_target ON comments(target, target_id);

CREATE TABLE IF NOT EXISTS shares(
  target TEXT NOT NULL, target_id INTEGER NOT NULL, n INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(target, target_id));

CREATE TABLE IF NOT EXISTS follows(
  user_id INTEGER NOT NULL REFERENCES users(id),
  org_id INTEGER NOT NULL REFERENCES users(id),
  created TEXT NOT NULL,
  PRIMARY KEY(user_id, org_id));

-- NGO progress updates, receipts and resolution evidence.
CREATE TABLE IF NOT EXISTS updates(
  id INTEGER PRIMARY KEY,
  campaign_id INTEGER REFERENCES campaigns(id),
  report_id INTEGER REFERENCES reports(id),
  author_id INTEGER NOT NULL REFERENCES users(id),
  kind TEXT NOT NULL CHECK(kind IN ('update','receipt','evidence')),
  body TEXT NOT NULL,
  photo TEXT, photo_pub TEXT, amount INTEGER,
  created TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS updates_campaign ON updates(campaign_id);
"""


def _migrate_v2(con):
    """Rebuild users and reports with the wider role/kind/status lists, add new tables."""
    con.executescript("PRAGMA foreign_keys=OFF;")
    try:
        con.execute("BEGIN")
        con.execute(USERS_V2)
        con.execute(f"INSERT INTO users_v2({V1_USER_COLUMNS}) SELECT {V1_USER_COLUMNS} FROM users")
        con.execute("DROP TABLE users")
        con.execute("ALTER TABLE users_v2 RENAME TO users")

        con.execute(REPORTS_V2)
        con.execute(f"INSERT INTO reports_v2({V1_REPORT_COLUMNS}) SELECT {V1_REPORT_COLUMNS} FROM reports")
        # Existing reports keep their meaning: leaks are water leaks, water-source tests
        # are water-quality concerns. Approved ones were opened to all verified NGOs.
        con.execute("UPDATE reports_v2 SET category = CASE kind WHEN 'quality' THEN 'contamination' "
                    "ELSE 'water_leak' END")
        con.execute("UPDATE reports_v2 SET route='open' WHERE status NOT IN ('new','rejected','merged')")
        con.execute("DROP TABLE reports")
        con.execute("ALTER TABLE reports_v2 RENAME TO reports")
        for statement in NEW_TABLES_V2.split(";"):
            if statement.strip():
                con.execute(statement)
        problems = con.execute("PRAGMA foreign_key_check").fetchall()
        if problems:
            raise sqlite3.IntegrityError(f"foreign key problems after upgrade: {problems[:3]}")
        con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('schema_version','2')")
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    finally:
        con.executescript("PRAGMA foreign_keys=ON;")


# ---------------------------------------------------------------- version 3
# Decentralised resolution: each case gets a pathway (citizen-, NGO- or government-led),
# citizens can organise campaigns, campaigns list supplies, and people pledge supplies.
# Only new columns and a new table: existing rows are untouched.
V3_COLUMNS = (
    ("reports", "pathway TEXT"),                                  # citizen | ngo | government
    ("reports", "organizer_id INTEGER REFERENCES users(id)"),     # citizen community organiser
    ("reports", "authority_channel TEXT"),                        # how the case was submitted
    ("reports", "authority_ref TEXT"),                            # complaint / reference number
    ("reports", "authority_submitted_at TEXT"),
    ("reports", "authority_submitted_by INTEGER REFERENCES users(id)"),
    ("campaigns", "organizer_kind TEXT NOT NULL DEFAULT 'ngo'"),  # ngo | citizen
    ("campaigns", "supplies TEXT NOT NULL DEFAULT '[]'"),         # [{"item", "qty", "unit", "have"}]
    ("campaigns", "resources_met_at TEXT"),
)

NEW_TABLES_V3 = """
CREATE TABLE IF NOT EXISTS supply_pledges(
  id INTEGER PRIMARY KEY,
  campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  item TEXT NOT NULL,
  qty INTEGER NOT NULL CHECK(qty > 0),
  note TEXT,
  status TEXT NOT NULL DEFAULT 'pledged' CHECK(status IN ('pledged','received','cancelled')),
  created TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS supply_pledges_campaign ON supply_pledges(campaign_id);
CREATE INDEX IF NOT EXISTS reports_pathway ON reports(pathway)
"""


def _migrate_v3(con):
    con.execute("BEGIN")
    try:
        for table, column in V3_COLUMNS:
            name = column.split()[0]
            have = {row[1] for row in con.execute(f"PRAGMA table_info({table})")}
            if name not in have:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
        for statement in NEW_TABLES_V3.split(";"):
            if statement.strip():
                con.execute(statement)
        # Existing cases keep their meaning: the confirmed route becomes the pathway.
        con.execute("UPDATE reports SET pathway = CASE route WHEN 'gov' THEN 'government' "
                    "WHEN 'ngo' THEN 'ngo' WHEN 'open' THEN 'ngo' END WHERE pathway IS NULL AND route IS NOT NULL")
        con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('schema_version','3')")
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise


def backup(path, version):
    """Copy the database (consistently, with SQLite's backup API) before a schema change.
    Returns the backup path, or None for a database with no data yet."""
    src = sqlite3.connect(path)
    try:
        tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        rows = sum(src.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("users", "reports")
                   if t in tables)
        if not rows:
            return None
        folder = Path(path).parent / "backups"
        folder.mkdir(exist_ok=True)
        out = folder / f"aquaguard-v{version}-before-upgrade-{datetime.now():%Y%m%d-%H%M%S}.db"
        dst = sqlite3.connect(out)
        try:
            src.backup(dst)
        finally:
            dst.close()
        return out
    finally:
        src.close()


MIGRATIONS = {2: _migrate_v2, 3: _migrate_v3}
SCHEMA_VERSION = max(MIGRATIONS)

DEFAULTS = {"followup_days": "30", "reopen_votes": "3"}


def now():
    return datetime.now().isoformat(timespec="seconds")


def connect(path):
    con = sqlite3.connect(path, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def schema_version(con):
    row = con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    return int(row["value"]) if row else 1


def init_db(path):
    con = connect(path)
    con.isolation_level = None          # explicit transactions in migrations
    try:
        mode = os.environ.get("AQUAGUARD_SQLITE_JOURNAL", "WAL").upper()
        con.execute(f"PRAGMA journal_mode={mode if mode in JOURNAL_MODES else 'WAL'}")
        con.executescript(SCHEMA_V1)
        for key, value in DEFAULTS.items():
            con.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (key, value))
        version = schema_version(con)
        if version < SCHEMA_VERSION:
            backup(path, version)
        for target in sorted(MIGRATIONS):
            if version < target:
                MIGRATIONS[target](con)
                version = target
    finally:
        con.close()


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DB_PATH"])
    return g.db


def close_db(_exc=None):
    con = g.pop("db", None)
    if con is not None:
        con.close()


def setting(key):
    row = get_db().execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return int(row["value"] if row else DEFAULTS[key])
