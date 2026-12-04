"""Build an Armory from an official-API player JSON or from a custom army."""
from __future__ import annotations

from app import gamedata
from app.schemas import Armory, Unit


def _unit(d: dict) -> Unit:
    return Unit(name=d["name"], level=d.get("level"), max_level=d.get("maxLevel"))


def from_player(p: dict, source: str = "api") -> Armory:
    """`p` is the JSON of GET /v1/players/{tag}. Only home-village units are used."""
    th = int(p["townHallLevel"])
    cap = gamedata.capacity(th)
    siege_names = set(gamedata.sieges())
    troops, sieges = {}, {}
    for t in p.get("troops", []):
        if t.get("village", "home") != "home":
            continue
        (sieges if t["name"] in siege_names else troops)[t["name"]] = _unit(t)
    spells = {s["name"]: _unit(s) for s in p.get("spells", []) if s.get("village", "home") == "home"}
    heroes = {h["name"]: _unit(h) for h in p.get("heroes", []) if h.get("village", "home") == "home"}
    return Armory(source=source, name=p.get("name", ""), tag=p.get("tag"), town_hall=th,
                  troops=troops, spells=spells, heroes=heroes, sieges=sieges,
                  capacity_troops=cap["troops"], capacity_spells=cap["spells"])


def from_custom(c: dict) -> Armory:
    """Custom army JSON:
    {"town_hall": 16, "troops": {"Hog Rider": 22, ...}, "spells": {"Rage Spell": 2},
     "heroes": ["Archer Queen"], "siege": "Log Launcher", "levels": {"Hog Rider": 13},
     "capacity_troops": 320, "capacity_spells": 11}   # capacities optional
    """
    th = int(c["town_hall"])
    cap = gamedata.capacity(th)
    levels = c.get("levels", {})
    army = {k: int(v) for k, v in c.get("troops", {}).items() if int(v) > 0}
    spells = {k: int(v) for k, v in c.get("spells", {}).items() if int(v) > 0}
    siege = c.get("siege")
    return Armory(
        source="custom", name=c.get("name", "Custom army"), town_hall=th,
        troops={n: Unit(name=n, level=levels.get(n)) for n in army},
        spells={n: Unit(name=n, level=levels.get(n)) for n in spells},
        heroes={n: Unit(name=n, level=levels.get(n)) for n in c.get("heroes", [])},
        sieges={siege: Unit(name=siege)} if siege else {},
        capacity_troops=int(c.get("capacity_troops", cap["troops"])),
        capacity_spells=int(c.get("capacity_spells", cap["spells"])),
        fixed_army=army, fixed_spells=spells, fixed_siege=siege,
    )


def troop_housing(army: dict[str, int]) -> int:
    table = gamedata.troops()
    return sum(table.get(n, {}).get("housing", 0) * c for n, c in army.items())


def spell_housing(spells: dict[str, int]) -> int:
    table = gamedata.spells()
    return sum(table.get(n, 0) * c for n, c in spells.items())
