"""SQLite schema and connection helpers."""
import sqlite3
from datetime import datetime

from flask import current_app, g

SCHEMA = """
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

DEFAULTS = {"followup_days": "30", "reopen_votes": "3"}


def now():
    return datetime.now().isoformat(timespec="seconds")


def connect(path):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def init_db(path):
    con = connect(path)
    try:
        con.executescript(SCHEMA)
        for key, value in DEFAULTS.items():
            con.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (key, value))
        con.commit()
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
