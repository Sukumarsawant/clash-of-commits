"""Who is the enemy? Official-API facts (TH, heroes) that make scouting personal.

1. If the player gives an enemy tag: fetch that profile.
2. Else, from the attacker's clan, fetch the current war / CWL enemy roster. Gemini reads the enemy's
   name and map number off the scout screen, we match it to the roster and fetch the profile.
"""
from __future__ import annotations

import re
import time

from app import coc_api, config

_roster_cache: dict[str, tuple[float, dict | None]] = {}
ROSTER_TTL = 300  # seconds


def summarize(p: dict) -> dict:
    """Only what the agents need from GET /players/{tag}: TH + home heroes (and their equipment)."""
    heroes = []
    for h in p.get("heroes", []):
        if h.get("village", "home") != "home":
            continue
        heroes.append({"name": h["name"], "level": h.get("level"), "max_level": h.get("maxLevel"),
                       "equipment": [e.get("name") for e in h.get("equipment", []) if e.get("name")]})
    return {"tag": p.get("tag"), "name": p.get("name"), "town_hall": p.get("townHallLevel"),
            "th_weapon": p.get("townHallWeaponLevel"), "heroes": heroes,
            "clan": (p.get("clan") or {}).get("name"), "war_stars": p.get("warStars")}


def hero_strength(enemy: dict | None) -> float | None:
    """Average hero level / max level of the defender (their heroes defend the base)."""
    if not enemy:
        return None
    r = [h["level"] / h["max_level"] for h in enemy.get("heroes", []) if h.get("level") and h.get("max_level")]
    return sum(r) / len(r) if r else None


def roster_for(clan_tag: str | None) -> dict | None:
    if not clan_tag or not config.COC_API_KEY:
        return None
    key = coc_api.clean_tag(clan_tag)
    hit = _roster_cache.get(key)
    if hit and time.time() - hit[0] < ROSTER_TTL:
        return hit[1]
    roster = coc_api.war_roster(clan_tag)
    _roster_cache[key] = (time.time(), roster)
    return roster


def _norm(s: str) -> str:
    return re.sub(r"[^0-9a-z]", "", (s or "").casefold())


def match(roster: dict | None, name: str | None, map_position: int | None) -> dict | None:
    """Find the scouted enemy in the war roster: exact name, then fuzzy name, then map number."""
    if not roster:
        return None
    ms = roster["members"]
    n = _norm(name or "")
    if n:
        for m in ms:
            if _norm(m["name"]) == n:
                return m
        part = [m for m in ms if n in _norm(m["name"]) or (_norm(m["name"]) and _norm(m["name"]) in n)]
        if len(part) == 1:
            return part[0]
    if isinstance(map_position, int):
        for m in ms:
            if m["map_position"] == map_position:
                return m
    return None


def roster_hint(roster: dict | None) -> str:
    if not roster:
        return ""
    lines = [f"{m['map_position']}. {m['name']} (TH{m['th']})" for m in roster["members"]]
    return "Enemy war roster (map position. name (TH)): " + "; ".join(lines)
