"""Village Finder: the player's own village, scouted from screenshots and kept in the backend database.

Scouting your own village costs several vision reads (resource bar, buildings, builders, Build list, Laboratory),
so the result is saved here and reused by every plan, the Economist and the autopilot, until the player scouts
again (manually any time, or when the 2-day reminder fires)."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing

from app import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS village_snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created REAL NOT NULL,
  tag TEXT, town_hall INTEGER, source TEXT,
  village TEXT NOT NULL,     -- the Village (JSON): buildings, resources, builders, lab, upgradable, lab_options
  summary TEXT               -- what the scout read, for the overlay and history
);
"""


def _connect() -> sqlite3.Connection:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def save(village: dict, summary: dict, source: str = "screen") -> int:
    with closing(_connect()) as c, c:
        cur = c.execute("INSERT INTO village_snapshots (created, tag, town_hall, source, village, summary) VALUES (?,?,?,?,?,?)",
                        (time.time(), village.get("tag"), village.get("town_hall"), source,
                         json.dumps(village), json.dumps(summary)))
        return cur.lastrowid


def _row(r: sqlite3.Row) -> dict:
    return {"id": r["id"], "ts": r["created"], "town_hall": r["town_hall"], "tag": r["tag"], "source": r["source"],
            "village": json.loads(r["village"]), "summary": json.loads(r["summary"] or "{}")}


def latest() -> dict | None:
    with closing(_connect()) as c:
        r = c.execute("SELECT * FROM village_snapshots ORDER BY id DESC LIMIT 1").fetchone()
    return _row(r) if r else None


def history(limit: int = 20) -> list[dict]:
    with closing(_connect()) as c:
        rows = c.execute("SELECT * FROM village_snapshots ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [{k: v for k, v in _row(r).items() if k != "village"} for r in rows]


def age_days(snap: dict | None, now: float | None = None) -> float | None:
    return None if snap is None else ((now or time.time()) - snap["ts"]) / 86400


def scout_alert(now: float | None = None) -> list[dict]:
    """The reminder to scout again: never scouted, or the last scout is older than SCOUT_REMINDER_DAYS."""
    snap = latest()
    age = age_days(snap, now)
    if snap is None:
        return [{"kind": "scout", "key": "scout-never",
                 "text": "You haven't scouted your village yet: Defense > Scout My Village, so I know your builders, "
                         "Laboratory and storages."}]
    if age is not None and age >= config.SCOUT_REMINDER_DAYS:
        return [{"kind": "scout", "key": f"scout-old:{snap['id']}",
                 "text": f"Your village scout is {age:.0f} days old: scout again (Defense > Scout My Village) so "
                         "upgrades and timers stay accurate."}]
    return []
