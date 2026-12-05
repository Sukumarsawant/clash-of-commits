"""Agent sessions: the full conversation of every run (who said what, what the critics rejected), kept so the
dashboard can look back at past runs, not just the live one."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing

from app import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created REAL NOT NULL,
  kind TEXT NOT NULL,          -- battle | village
  title TEXT,
  agents TEXT,                 -- {agent: {"messages": n, "rejected": n}}
  events TEXT NOT NULL         -- list of AgentEvent dicts
);
"""


def _connect() -> sqlite3.Connection:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _roster(events: list[dict]) -> dict:
    out: dict[str, dict] = {}
    for e in events:
        a = out.setdefault(e["agent"], {"messages": 0, "rejected": 0})
        a["messages"] += 1
        a["rejected"] += 1 if e.get("rejected") else 0
    return out


def save(kind: str, title: str, events: list[dict]) -> int | None:
    if not events:
        return None
    slim = [{k: v for k, v in e.items() if k != "data"} for e in events]   # the text conversation, not the payloads
    with closing(_connect()) as c, c:
        cur = c.execute("INSERT INTO agent_sessions (created, kind, title, agents, events) VALUES (?,?,?,?,?)",
                        (time.time(), kind, title, json.dumps(_roster(slim)), json.dumps(slim)))
        return cur.lastrowid


def list_sessions(limit: int = 30) -> list[dict]:
    with closing(_connect()) as c:
        rows = c.execute("SELECT id, created, kind, title, agents FROM agent_sessions ORDER BY id DESC LIMIT ?",
                         (limit,)).fetchall()
    return [{"id": r["id"], "ts": r["created"], "kind": r["kind"], "title": r["title"],
             "agents": json.loads(r["agents"] or "{}")} for r in rows]


def get(session_id: int) -> dict | None:
    with closing(_connect()) as c:
        r = c.execute("SELECT * FROM agent_sessions WHERE id = ?", (session_id,)).fetchone()
    if r is None:
        return None
    return {"id": r["id"], "ts": r["created"], "kind": r["kind"], "title": r["title"],
            "agents": json.loads(r["agents"] or "{}"), "events": json.loads(r["events"])}
