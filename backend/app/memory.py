"""SQLite memory: runs, suggested scenarios, and real outcomes reported by the player."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing

from app import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created REAL NOT NULL,
  base_name TEXT, defender_th INTEGER, attacker TEXT, attacker_th INTEGER,
  approved INTEGER NOT NULL, rules TEXT, briefing TEXT,
  layout TEXT, analysis_summary TEXT
);
CREATE TABLE IF NOT EXISTS suggestions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL REFERENCES runs(id),
  rank INTEGER NOT NULL, tactic_id TEXT NOT NULL, name TEXT,
  p1 REAL, p2 REAL, p3 REAL, entry_side TEXT,
  army TEXT, spells TEXT, scenario TEXT
);
CREATE TABLE IF NOT EXISTS outcomes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL REFERENCES runs(id),
  tactic_id TEXT NOT NULL, defender_th INTEGER,
  stars INTEGER NOT NULL, destruction REAL NOT NULL, notes TEXT, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS village_plans (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created REAL NOT NULL, tag TEXT, town_hall INTEGER,
  approved INTEGER NOT NULL, rules TEXT, briefing TEXT,
  levels TEXT, plan TEXT
);
CREATE TABLE IF NOT EXISTS attacks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL REFERENCES runs(id),
  created REAL NOT NULL, mode TEXT, tactic_id TEXT, match REAL,
  brought TEXT, plan TEXT
);
"""


def save_attack(run_id: int, mode: str, tactic_id: str | None, match: float, brought: dict, plan: dict) -> int:
    with closing(connect()) as c, c:
        cur = c.execute("INSERT INTO attacks (run_id, created, mode, tactic_id, match, brought, plan) VALUES (?,?,?,?,?,?,?)",
                        (run_id, time.time(), mode, tactic_id, match, json.dumps(brought), json.dumps(plan)))
        return cur.lastrowid


def latest_run_id() -> int | None:
    with closing(connect()) as c:
        r = c.execute("SELECT id FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    return r["id"] if r else None


def connect() -> sqlite3.Connection:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(suggestions)")}
    if "p1" not in cols:  # DBs created before 1-star estimates existed
        conn.execute("ALTER TABLE suggestions ADD COLUMN p1 REAL")
        conn.commit()
    return conn


def save_run(*, base_name: str, defender_th: int, attacker: str, attacker_th: int, approved: bool,
             rules: list[str], briefing: str, layout: dict, analysis_summary: dict,
             scenarios: list[dict]) -> int:
    with closing(connect()) as c, c:
        cur = c.execute(
            "INSERT INTO runs (created, base_name, defender_th, attacker, attacker_th, approved, rules,"
            " briefing, layout, analysis_summary) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (time.time(), base_name, defender_th, attacker, attacker_th, int(approved), json.dumps(rules),
             briefing, json.dumps(layout), json.dumps(analysis_summary)))
        run_id = cur.lastrowid
        for i, s in enumerate(scenarios):
            c.execute(
                "INSERT INTO suggestions (run_id, rank, tactic_id, name, p1, p2, p3, entry_side, army, spells, scenario)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, i + 1, s["id"], s["name"], s["p1"], s["p2"], s["p3"], s["entry_side"],
                 json.dumps(s["army"]), json.dumps(s["spells"]), json.dumps(s)))
        return run_id


def record_outcome(run_id: int, tactic_id: str, stars: int, destruction: float, notes: str = "") -> None:
    with closing(connect()) as c, c:
        row = c.execute("SELECT defender_th FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(run_id)
        ok = c.execute("SELECT 1 FROM suggestions WHERE run_id=? AND tactic_id=?", (run_id, tactic_id)).fetchone()
        if ok is None:
            raise ValueError(f"tactic {tactic_id} was not suggested in run {run_id}")
        c.execute("INSERT INTO outcomes (run_id, tactic_id, defender_th, stars, destruction, notes, created)"
                  " VALUES (?,?,?,?,?,?,?)",
                  (run_id, tactic_id, row["defender_th"], stars, destruction, notes, time.time()))


def tactic_stats(tactic_id: str, defender_th: int) -> dict:
    with closing(connect()) as c:
        rows = c.execute("SELECT stars FROM outcomes WHERE tactic_id=? AND defender_th=? ORDER BY created",
                         (tactic_id, defender_th)).fetchall()
    stars = [r["stars"] for r in rows]
    if not stars:
        return {"n": 0}
    return {"n": len(stars), "th": defender_th, "avg_stars": sum(stars) / len(stars),
            "three_stars": sum(s == 3 for s in stars), "two_plus": sum(s >= 2 for s in stars),
            "one_plus": sum(s >= 1 for s in stars),
            "last_stars": stars[-1]}


def list_runs(limit: int = 20) -> list[dict]:
    with closing(connect()) as c:
        rows = c.execute(
            "SELECT r.id, r.created, r.base_name, r.defender_th, r.attacker, r.approved,"
            " (SELECT name FROM suggestions s WHERE s.run_id=r.id AND s.rank=1) AS top_tactic,"
            " (SELECT stars FROM outcomes o WHERE o.run_id=r.id ORDER BY o.created DESC LIMIT 1) AS stars"
            " FROM runs r ORDER BY r.id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_run(run_id: int) -> dict | None:
    with closing(connect()) as c:
        r = c.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if r is None:
            return None
        sugg = c.execute("SELECT scenario FROM suggestions WHERE run_id=? ORDER BY rank", (run_id,)).fetchall()
        outs = c.execute("SELECT tactic_id, stars, destruction, notes, created FROM outcomes WHERE run_id=?",
                         (run_id,)).fetchall()
    d = dict(r)
    for k in ("rules", "layout", "analysis_summary"):
        d[k] = json.loads(d[k]) if d[k] else None
    d["scenarios"] = [json.loads(s["scenario"]) for s in sugg]
    d["outcomes"] = [dict(o) for o in outs]
    return d


# ---------- village mode ----------

def save_village_plan(*, tag: str, town_hall: int, approved: bool, rules: list[str], briefing: str,
                      levels: dict, plan: dict) -> int:
    with closing(connect()) as c, c:
        cur = c.execute("INSERT INTO village_plans (created, tag, town_hall, approved, rules, briefing, levels, plan)"
                        " VALUES (?,?,?,?,?,?,?,?)",
                        (time.time(), tag, town_hall, int(approved), json.dumps(rules), briefing,
                         json.dumps(levels), json.dumps(plan)))
        return cur.lastrowid


def last_village_plan(tag: str) -> dict | None:
    with closing(connect()) as c:
        r = c.execute("SELECT * FROM village_plans WHERE tag=? ORDER BY id DESC LIMIT 1", (tag,)).fetchone()
    if r is None:
        return None
    d = dict(r)
    for k in ("rules", "levels", "plan"):
        d[k] = json.loads(d[k]) if d[k] else None
    return d


def list_village_plans(limit: int = 20) -> list[dict]:
    with closing(connect()) as c:
        rows = c.execute("SELECT id, created, tag, town_hall, approved, briefing FROM village_plans"
                         " ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def failed_army_units(limit: int = 30) -> dict[str, int]:
    """Troops/spells that were in attacks the player reported as 0-1 stars: the economist levels them first."""
    with closing(connect()) as c:
        rows = c.execute(
            "SELECT s.army, s.spells FROM outcomes o JOIN suggestions s"
            " ON s.run_id=o.run_id AND s.tactic_id=o.tactic_id WHERE o.stars <= 1"
            " ORDER BY o.created DESC LIMIT ?", (limit,)).fetchall()
    out: dict[str, int] = {}
    for r in rows:
        for col in ("army", "spells"):
            for name in json.loads(r[col] or "{}"):
                out[name] = out.get(name, 0) + 1
    return out
