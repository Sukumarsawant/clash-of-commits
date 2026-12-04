"""Loads the static reference data in data/gamedata and data/tactics (cached)."""
from __future__ import annotations

import json
import re
from functools import lru_cache

from app import config


@lru_cache
def _load(rel: str) -> dict:
    return json.loads((config.DATA_DIR / rel).read_text(encoding="utf-8"))


def defenses() -> dict[str, dict]:
    return _load("gamedata/defenses.json")["defenses"]


def footprint(building_type: str) -> int | None:
    info = defenses().get(building_type)
    if info:
        return info["footprint"]
    return _load("gamedata/defenses.json")["other_footprints"].get(building_type)


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


@lru_cache
def _alias_map() -> dict[str, str]:
    data = _load("gamedata/defenses.json")
    out: dict[str, str] = {}
    for canon, info in data["defenses"].items():
        out[_key(canon)] = canon
        for a in info.get("aliases", []):
            out[_key(a)] = canon
    for canon in data["other_footprints"]:
        out[_key(canon)] = canon
    return out


def canonical_building(name: str) -> str:
    """Map a free-form building name ('Air Defense', 'x-bow') to our canonical type, else 'Other'."""
    return _alias_map().get(_key(name), "Other")


def troops() -> dict[str, dict]:
    return _load("gamedata/army.json")["troops"]


def spells() -> dict[str, int]:
    return _load("gamedata/army.json")["spells"]


def sieges() -> list[str]:
    return _load("gamedata/army.json")["sieges"]


def heroes() -> list[str]:
    return _load("gamedata/army.json")["heroes"]


def capacity(th: int) -> dict[str, int]:
    table = _load("gamedata/army.json")["capacity_by_th"]
    known = sorted(int(k) for k in table)
    th = min(max(th, known[0]), known[-1])
    return table[str(th)]


def th_factor(th: int) -> float:
    """Rough scaling of defense dps by Town Hall level (values in defenses.json are high-level)."""
    return min(1.0, max(0.3, (th - 5) / 12))


def tactics() -> list[dict]:
    return _load("tactics/tactics.json")["tactics"]


def tactic(tactic_id: str) -> dict | None:
    return next((t for t in tactics() if t["id"] == tactic_id), None)
