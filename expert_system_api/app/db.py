"""
قاعدة البيانات (SQLite) — Database layer.

SQLite is one file (imar.db) and needs no installation, so the team can run
everything locally. All SQL is in this file, so moving to PostgreSQL/PostGIS
later only means rewriting this file.

Tables
------
projects  : one row per reconstruction project (an area the planner studies)
assets    : one row per building/road; the facts the expert system reads
runs      : one row per expert-system run (audit trail: who, when, settings, results)
"""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "imar.db"

# facts kept as real columns (the rest of the facts go in facts_json)
CORE = ["asset_id", "name", "asset_type", "governorate", "district", "damage_level",
        "admin_approval_status"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    governorate     TEXT NOT NULL,
    description     TEXT,
    default_budget  REAL NOT NULL DEFAULT 5000000,
    default_profile TEXT NOT NULL DEFAULT 'heavily_destroyed',
    created_at      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assets (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id            INTEGER NOT NULL REFERENCES projects(id),
    asset_id              TEXT NOT NULL,
    name                  TEXT NOT NULL,
    asset_type            TEXT NOT NULL,
    governorate           TEXT NOT NULL,
    district              TEXT,
    damage_level          TEXT NOT NULL,
    admin_approval_status TEXT NOT NULL DEFAULT 'pending',
    facts_json            TEXT NOT NULL DEFAULT '{}',
    UNIQUE (project_id, asset_id)
);
CREATE TABLE IF NOT EXISTS runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id    INTEGER NOT NULL REFERENCES projects(id),
    run_by        TEXT,
    created_at    TEXT NOT NULL,
    settings_json TEXT NOT NULL,
    results_json  TEXT NOT NULL
);
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def init_db():
    with connect() as con:
        con.executescript(SCHEMA)


# ----------------------------------------------------------------- projects
def list_projects():
    with connect() as con:
        rows = con.execute("""
            SELECT p.*, COUNT(a.id) AS n_assets,
                   SUM(a.admin_approval_status = 'approved') AS n_approved,
                   SUM(a.admin_approval_status = 'pending')  AS n_pending,
                   (SELECT MAX(created_at) FROM runs r WHERE r.project_id = p.id) AS last_run
            FROM projects p LEFT JOIN assets a ON a.project_id = p.id
            GROUP BY p.id ORDER BY p.id""").fetchall()
    return [dict(r) for r in rows]


def get_project(project_id):
    return next((p for p in list_projects() if p["id"] == project_id), None)


def add_project(name, governorate, description="", default_budget=5_000_000,
                default_profile="heavily_destroyed"):
    with connect() as con:
        cur = con.execute(
            "INSERT INTO projects (name, governorate, description, default_budget, default_profile, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (name, governorate, description, default_budget, default_profile, now()))
        return cur.lastrowid


# ------------------------------------------------------------------- assets
def add_asset(project_id, facts):
    facts = {k: v for k, v in facts.items() if v not in (None, "")}
    core = {k: facts.get(k) for k in CORE}
    extra = {k: v for k, v in facts.items() if k not in CORE}
    with connect() as con:
        con.execute(
            "INSERT INTO assets (project_id, asset_id, name, asset_type, governorate, district,"
            " damage_level, admin_approval_status, facts_json) VALUES (?,?,?,?,?,?,?,?,?)",
            (project_id, core["asset_id"], core["name"], core["asset_type"], core["governorate"],
             core["district"], core["damage_level"], core["admin_approval_status"] or "pending",
             json.dumps(extra, ensure_ascii=False)))


def get_asset_facts(project_id):
    """All facts of all assets of a project, as plain dicts of strings (what the engine reads)."""
    with connect() as con:
        rows = con.execute("SELECT * FROM assets WHERE project_id = ? ORDER BY asset_id",
                           (project_id,)).fetchall()
    out = []
    for r in rows:
        facts = {k: r[k] for k in CORE if r[k] is not None}
        facts.update(json.loads(r["facts_json"]))
        out.append({k: str(v) for k, v in facts.items()})
    return out


# --------------------------------------------------------------------- runs
def save_run(project_id, run_by, settings, results):
    with connect() as con:
        cur = con.execute(
            "INSERT INTO runs (project_id, run_by, created_at, settings_json, results_json) VALUES (?,?,?,?,?)",
            (project_id, run_by, now(), json.dumps(settings, ensure_ascii=False),
             json.dumps(results, ensure_ascii=False)))
        return cur.lastrowid


def list_runs(project_id=None):
    sql = "SELECT id, project_id, run_by, created_at, settings_json FROM runs"
    args = ()
    if project_id is not None:
        sql += " WHERE project_id = ?"
        args = (project_id,)
    with connect() as con:
        rows = con.execute(sql + " ORDER BY id DESC", args).fetchall()
    return [dict(id=r["id"], project_id=r["project_id"], run_by=r["run_by"], created_at=r["created_at"],
                 settings=json.loads(r["settings_json"])) for r in rows]


def get_run(run_id):
    with connect() as con:
        r = con.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    if not r:
        return None
    return dict(id=r["id"], project_id=r["project_id"], run_by=r["run_by"], created_at=r["created_at"],
                settings=json.loads(r["settings_json"]), results=json.loads(r["results_json"]))
