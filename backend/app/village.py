"""Deterministic core of the village Defense section.

1. Placement: where every building goes, with defenses placed greedily so that every base tile is
   reached by at least one air-hitting and one ground-hitting defense (coverage is measured, not assumed).
2. Resources: gold / elixir / dark elixir against the storage cap (what is about to overflow).
3. Builders: how many are free and when the busy ones free up.
4. Upgrade sequence: candidates scored with category weights computed for THIS village (how far behind
   defense / army / heroes are, which resource is full, war timing, the player's rules), then scheduled
   onto builders. Every score term adds a line to `reasons`.
5. War timing: whether each upgrade finishes before the attacking period (battle day) and what it affects.

All numbers come from data/gamedata (approximate, see village.json `_note`).
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone

from app import gamedata
from app.schemas import (GRID, BuilderStatus, Coverage, LabStatus, PlacedBuilding, Point, ResourceStatus, UpgradeStep,
                         Village, WarSchedule)

NOT_BUILT = ("TownHall", "BuilderHut")  # never "missing": one TH; huts are bought with gems
WAR_NEAR_DAYS = 3   # Laboratory research that would still be running on war day waits when the war is this close
RESOURCES = ("gold", "elixir", "dark_elixir")
LABEL = {"gold": "Gold", "elixir": "Elixir", "dark_elixir": "Dark Elixir"}
CENTER = GRID / 2
EDGE = 0  # the whole 44x44 grid is buildable; troops deploy outside it


# ---------- data helpers ----------

def data() -> dict:
    return gamedata._load("gamedata/village.json")


def _floor_lookup(table: dict, th: int) -> int | None:
    """Value for the highest listed TH <= th (tables only list the THs where something changes)."""
    keys = sorted(int(k) for k in table if not k.startswith("_"))
    best = None
    for k in keys:
        if k <= th:
            best = table[str(k)]
    return best


def max_level(btype: str, th: int) -> int | None:
    other = data()["other_buildings"].get(btype)
    if other:
        return _floor_lookup(other["max_level"], th)
    return gamedata.max_level_at(btype, th)


def expected_count(btype: str, th: int) -> int:
    other = data()["other_buildings"].get(btype)
    if other:
        return _floor_lookup(other["count"], th) or 0
    return gamedata.expected_count(btype, th) or 0


def top_level(btype: str) -> int:
    """Highest level of this building at any Town Hall (the cost curve's reference)."""
    other = data()["other_buildings"].get(btype)
    if other:
        return max(other["max_level"].values())
    table = gamedata._th_table(btype, "max_level")
    return max(table.values()) if table else (gamedata.defenses().get(btype, {}).get("max_level") or 1)


def footprint(btype: str) -> int:
    other = data()["other_buildings"].get(btype)
    if other:
        return other["footprint"]
    return gamedata.footprint(btype) or 3


def all_types() -> list[str]:
    return list(gamedata.th_buildings()) + list(data()["other_buildings"])


def upgrade_cost(btype: str, to_level: int) -> tuple[str, int, float]:
    """(resource, cost, hours) to reach `to_level`. Approximate curve, see village.json."""
    u = data()["upgrades"].get(btype) or {"resource": "gold", "cost_top": 5_000_000, "hours_top": 168}
    f = max(0.02, min(1.0, to_level / top_level(btype)))
    return u["resource"], int(u["cost_top"] * f ** 1.6), round(u["hours_top"] * f ** 1.3, 1)


def hero_cost(name: str, to_level: int) -> tuple[str, int, float]:
    h = data()["heroes"].get(name) or {"resource": "dark_elixir", "cost_top": 300_000, "hours_top": 168, "top_level": 90}
    f = max(0.02, min(1.0, to_level / h["top_level"]))
    return h["resource"], int(h["cost_top"] * f ** 1.6), round(h["hours_top"] * f ** 1.3, 1)


def category(btype: str) -> str:
    return data()["upgrades"].get(btype, {}).get("category", "defense" if btype in gamedata.defenses() else "army")


# ---------- time helpers ----------

def parse_time(s: str | None) -> datetime | None:
    if not s:
        return None
    s = s.strip()
    if re.fullmatch(r"\d{8}T\d{6}(\.\d+)?Z", s):  # CoC API format 20261207T080000.000Z
        return datetime.strptime(s[:15], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fmt_hours(h: float) -> str:
    return f"{h / 24:.1f}d" if h >= 24 else f"{h:.0f}h"


def _fmt_amount(n: int) -> str:
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k" if n >= 1e3 else str(n)


def normalize_war(war: WarSchedule) -> WarSchedule:
    """Fill the missing war times from the ones we have (prep 23h, battle 24h; CWL = 7 rounds)."""
    if war.type == "none":
        return war
    w = data()["war"]
    prep, battle, end = parse_time(war.prep_start), parse_time(war.battle_start), parse_time(war.battle_end)
    if battle is None and prep is not None:
        battle = prep + timedelta(hours=w["prep_hours"])
    if battle is None:
        return WarSchedule(type="none")
    prep = prep or battle - timedelta(hours=w["prep_hours"])
    if end is None:
        end = battle + timedelta(hours=w["battle_hours"] * (7 if war.type == "CWL" else 1))
    return WarSchedule(type=war.type, prep_start=iso(prep), battle_start=iso(battle), battle_end=iso(end))


# ---------- 2. resources ----------

def storage_cap(village: Village, res: str) -> int:
    if village.storage_cap.get(res):
        return int(village.storage_cap[res])
    return int(_floor_lookup(data()["storage_cap"][res], village.town_hall) or 1)


def income(village: Village, res: str) -> float:
    return float(_floor_lookup(data()["income_per_day"][res], village.town_hall) or 1)


def resource_status(village: Village) -> list[ResourceStatus]:
    out = []
    for r in RESOURCES:
        if r == "dark_elixir" and village.town_hall < 7:
            continue
        amount, cap = int(village.resources.get(r, 0)), storage_cap(village, r)
        fill = round(amount / cap, 3) if cap else 0.0
        if fill >= 0.98:
            status, note = "full", f"{LABEL[r]} is full: new loot is wasted. Spend it first."
        elif fill >= 0.85:
            status, note = "near_full", f"{LABEL[r]} is {fill:.0%} full: favour upgrades that spend it."
        elif fill < 0.2:
            status, note = "low", f"{LABEL[r]} is low ({fill:.0%}): {LABEL[r]} upgrades must wait for farming."
        else:
            status, note = "ok", f"{LABEL[r]} {fill:.0%} full."
        out.append(ResourceStatus(resource=r, amount=amount, cap=cap, fill=fill, status=status, note=note))
    return out


# ---------- 3. builders ----------

def builder_status(village: Village, now: datetime) -> list[BuilderStatus]:
    builders = village.builders or [{"id": i + 1} for i in range(data()["builders_default"])]
    out = []
    for b in builders:
        b = b if isinstance(b, dict) else b.model_dump()
        until = parse_time(b.get("busy_until"))
        busy = until is not None and until > now
        out.append(BuilderStatus(id=b["id"], busy=busy, free_at=iso(until if busy else now),
                                 task=b.get("task") if busy else None))
    return out


def lab_status(village: Village, now: datetime) -> LabStatus:
    lab = village.laboratory
    lab = lab if isinstance(lab, dict) else lab.model_dump()
    until = parse_time(lab.get("busy_until"))
    busy = until is not None and until > now
    return LabStatus(idle=not busy, free_at=iso(until if busy else now), task=lab.get("task") if busy else None)


def lab_cost(to_level: int, top: int | None = None) -> tuple[str, int, float]:
    """(resource, cost, hours) to research one troop level (approximate curve, see village.json "lab")."""
    lab = data()["lab"]
    f = max(0.05, min(1.0, to_level / (lab["top_level"] if not top else max(top, lab["top_level"]))))
    return lab["resource"], int(lab["cost_top"] * f ** 1.6), round(lab["hours_top"] * f ** 1.3, 1)


# ---------- 1. placement and coverage ----------

def _armed(btype: str, th: int) -> dict | None:
    info = gamedata.defenses().get(btype)
    if not info or th < info.get("armed_from_th", 0) or info.get("pushback") or btype == "AirSweeper":
        return None  # Air Sweeper only pushes back: it doesn't count as air coverage
    return info


def coverage(buildings: list[tuple[str, float, float]], th: int, target: set[tuple[int, int]] | None = None) -> Coverage:
    """How many air / ground defenses reach each tile; `target` = the tiles that must be covered
    (default: every tile inside the base outline)."""
    air = [[0] * GRID for _ in range(GRID)]
    ground = [[0] * GRID for _ in range(GRID)]
    for btype, x, y in buildings:
        info = _armed(btype, th)
        if not info:
            continue
        for (i, j) in _reach(info, x, y):
            if info["targets"] in ("air", "both"):
                air[i][j] += 1
            if info["targets"] in ("ground", "both"):
                ground[i][j] += 1
    if target is None:
        target = base_tiles(buildings)
    n = max(1, len(target))
    ua = sorted(t for t in target if air[t[0]][t[1]] == 0)
    ug = sorted(t for t in target if ground[t[0]][t[1]] == 0)
    return Coverage(tiles=len(target), air_pct=round(100 * (1 - len(ua) / n), 1),
                    ground_pct=round(100 * (1 - len(ug) / n), 1),
                    uncovered_air=[Point(x=i + 0.5, y=j + 0.5) for i, j in ua],
                    uncovered_ground=[Point(x=i + 0.5, y=j + 0.5) for i, j in ug],
                    air_grid=air, ground_grid=ground)


def _reach(info: dict, x: float, y: float) -> list[tuple[int, int]]:
    rmin, rmax = info["range"]
    rmax = min(rmax, GRID)
    out = []
    for i in range(max(0, int(x - rmax)), min(GRID, int(x + rmax) + 1)):
        for j in range(max(0, int(y - rmax)), min(GRID, int(y + rmax) + 1)):
            if rmin <= math.hypot(i + 0.5 - x, j + 0.5 - y) <= rmax:
                out.append((i, j))
    return out


def base_tiles(buildings: list[tuple[str, float, float]]) -> set[tuple[int, int]]:
    """Every tile inside the base outline: the convex disc around the centre that holds all buildings."""
    if not buildings:
        return set()
    cx = sum(b[1] for b in buildings) / len(buildings)
    cy = sum(b[2] for b in buildings) / len(buildings)
    r = max(math.hypot(x - cx, y - cy) + footprint(t) / 2 for t, x, y in buildings)
    return {(i, j) for i in range(GRID) for j in range(GRID) if math.hypot(i + 0.5 - cx, j + 0.5 - cy) <= r}


# rings: (name, min radius, max radius) of the building's centre from the Town Hall
# rings: (min, max) distance of a building's centre from the TH. Gaps between them hold the wall rings.
RINGS = {"core": (3.0, 5.4), "inner": (8.6, 10.9), "outer": (14.2, 16.4), "edge": (19.6, 30.0)}
BANDS = {**RINGS, "any": (2.5, 30.0)}
WALL_RINGS = (7.3, 12.8, 18.3)        # wall circle radii (core / inner / outer compartments)
WALL_SPOKES = ((0, 60), (30, 60))     # (start angle, step) of the radial walls between ring 1-2 and 2-3
RING_OF = {
    # core: the TH's last line: the strongest single-target and splash defenses + CC
    "ClanCastle": "core", "InfernoTower": "core", "EagleArtillery": "core", "Scattershot": "core",
    "Monolith": "core", "SpellTower": "core", "DarkElixirStorage": "core",
    # inner: air defense and splash spread around, storages as shields
    "AirDefense": "inner", "WizardTower": "inner", "XBow": "inner", "BombTower": "inner", "HiddenTesla": "inner",
    "MultiArcherTower": "inner", "RicochetCannon": "inner", "GoldStorage": "inner", "ElixirStorage": "inner",
    # outer: point defenses next to the outer buildings so nothing out there is free %
    "Cannon": "outer", "ArcherTower": "outer", "Mortar": "outer", "AirSweeper": "outer",
    "Laboratory": "outer", "Blacksmith": "outer", "SpellFactory": "outer", "DarkSpellFactory": "outer",
    "Barracks": "outer", "DarkBarracks": "outer", "Workshop": "outer", "PetHouse": "outer",
}
WHY = {
    "TownHall": "centre of the base: everything protects it",
    "ClanCastle": "core: CC troops must be lured deep, and its 12-tile range covers the whole core",
    "InfernoTower": "core: melts tanks and heroes that reach the middle",
    "EagleArtillery": "core: huge range, needs to be deep so it can't be taken early",
    "Scattershot": "core: splash vs air and ground swarms at the centre",
    "Monolith": "core: punishes high-HP units at the end of their path",
    "XBow": "core: long range covers both air and ground lanes",
    "SpellTower": "core: its spell supports the core defenses",
    "DarkElixirStorage": "core: protect the scarcest loot",
    "AirDefense": "inner ring, spread out so no one side is free of air defense",
    "WizardTower": "inner ring: splash covers the ADs against swarms",
    "BombTower": "inner ring: splash where ground armies converge",
    "HiddenTesla": "inner ring: surprise damage on paths to the core",
    "Mortar": "inner ring: its 4-tile blind spot is covered by neighbours",
    "MultiArcherTower": "inner ring: high dps vs air and ground",
    "RicochetCannon": "inner ring: bouncing shots on ground paths",
    "GoldStorage": "inner ring: storages soak damage and slow attackers",
    "ElixirStorage": "inner ring: storages soak damage and slow attackers",
    "Cannon": "outer ring: covers the edge buildings against ground",
    "ArcherTower": "outer ring: covers the edge against air and ground",
    "AirSweeper": "outer ring facing the open side: pushes air armies back",
    "Laboratory": "outer ring: a meat shield for the outer defenses",
    "Blacksmith": "outer ring: a meat shield for the outer defenses",
}
PLACE_ORDER = ["ClanCastle", "EagleArtillery", "InfernoTower", "Scattershot", "Monolith", "XBow", "SpellTower",
               "AirDefense", "WizardTower", "MultiArcherTower", "BombTower", "RicochetCannon", "HiddenTesla",
               "Mortar", "ArcherTower", "Cannon", "AirSweeper"]


class _Grid:
    def __init__(self, reserved: set | None = None):
        self.used = [[False] * GRID for _ in range(GRID)]
        for i, j in reserved or ():
            self.used[i][j] = True

    def free(self, tx: int, ty: int, fp: int) -> bool:
        if tx < EDGE or ty < EDGE or tx + fp > GRID - EDGE or ty + fp > GRID - EDGE:
            return False
        return all(not self.used[i][j] for i in range(tx, tx + fp) for j in range(ty, ty + fp))

    def take(self, tx: int, ty: int, fp: int) -> None:
        for i in range(tx, tx + fp):
            for j in range(ty, ty + fp):
                self.used[i][j] = True


def _slots(g: _Grid, fp: int, ring: str) -> list[tuple[float, float, int, int]]:
    lo, hi = BANDS[ring]
    out = []
    for tx in range(EDGE, GRID - EDGE - fp + 1):
        for ty in range(EDGE, GRID - EDGE - fp + 1):
            cx, cy = tx + fp / 2, ty + fp / 2
            if lo <= math.hypot(cx - CENTER, cy - CENTER) <= hi and g.free(tx, ty, fp):
                out.append((cx, cy, tx, ty))
    return out


def _counts(village: Village) -> dict[str, list[int | None]]:
    """Levels per building type to place: the village's buildings, else a full set for its TH."""
    out: dict[str, list[int | None]] = {}
    for b in village.buildings:
        out.setdefault(b.type, []).append(b.level)
    if not out:
        for t in all_types():
            n = expected_count(t, village.town_hall)
            if n:
                out[t] = [None] * n
    out.setdefault("TownHall", [village.town_hall])
    builders = len(village.builders) or data()["builders_default"]
    out.setdefault("BuilderHut", [None] * builders)
    return out


def _ring_slots(g: _Grid, fp: int, ring: str) -> list[tuple[float, float, int, int]]:
    """Free spots in this ring, else the next rings outward, else inward."""
    names = list(RINGS)
    i = names.index(ring)
    for r in names[i:] + names[:i][::-1]:
        found = _slots(g, fp, r)
        if found:
            return found
    return _slots(g, fp, "any")  # between the rings, as long as it's free (walls are reserved already)


def wall_plan(th: int) -> tuple[list[tuple[int, int]], set[tuple[int, int]]]:
    """Wall tiles in build order (core ring, its spokes, inner ring, spokes, outer ring), trimmed to the
    number of walls this TH has; also every tile reserved for them (kept free of buildings)."""
    def ring(r: float) -> list[tuple[int, int]]:
        tiles = [(i, j) for i in range(EDGE, GRID - EDGE) for j in range(EDGE, GRID - EDGE)
                 if abs(math.hypot(i + 0.5 - CENTER, j + 0.5 - CENTER) - r) <= 0.5]
        return sorted(tiles, key=lambda t: math.atan2(t[1] + 0.5 - CENTER, t[0] + 0.5 - CENTER))

    def spokes(r1: float, r2: float, start: int, step: int) -> list[tuple[int, int]]:
        out = []
        for a in range(start, 360 + start, step):
            ang = math.radians(a)
            r = r1 + 0.6
            while r < r2 - 0.6:
                t = (int(CENTER + r * math.cos(ang)), int(CENTER + r * math.sin(ang)))
                if t not in out:
                    out.append(t)
                r += 0.5
        return out

    order: list[tuple[int, int]] = []
    r1, r2, r3 = WALL_RINGS
    for part in (ring(r1), spokes(r1, r2, *WALL_SPOKES[0]), ring(r2), spokes(r2, r3, *WALL_SPOKES[1]), ring(r3)):
        order += [t for t in part if t not in order]
    budget = _floor_lookup(data()["walls"], th) or 0
    return order[:budget], set(order)


def place(village: Village) -> tuple[list[PlacedBuilding], Coverage]:
    """Recommended position for every building plus the walls.

    TH in the middle; core / inner / outer / edge rings with wall rings between them. Defenses are spread
    over ALL rings and each goes where it adds the most protection to building tiles (every building counts
    for destruction %), with diminishing value for tiles that are already covered, so the outer buildings
    are defended too instead of stacking everything in the core."""
    th = village.town_hall
    counts = _counts(village)
    walls, reserved = wall_plan(th)
    g = _Grid(reserved)
    placed: list[PlacedBuilding] = []

    def put(btype: str, cx: float, cy: float, tx: int, ty: int, ring: str, level, why: str) -> None:
        fp = footprint(btype)
        g.take(tx, ty, fp)
        placed.append(PlacedBuilding(type=btype, x=cx, y=cy, footprint=fp, category=category(btype),
                                     level=level, ring=ring, why=why))

    fp = footprint("TownHall")
    t0 = int(CENTER - fp / 2)
    put("TownHall", CENTER, CENTER, t0, t0, "core", counts["TownHall"][0], WHY["TownHall"])

    # non-defense buildings first, spread evenly around their ring
    others = [t for t in counts if t not in gamedata.defenses() and t != "TownHall"]
    for t in sorted(others, key=lambda t: (list(RINGS).index(RING_OF.get(t, "edge")), t)):
        ring = RING_OF.get(t, "edge")
        n = len(counts[t])
        offset = (sum(map(ord, t)) * 37 % 360) * math.pi / 180
        for k, lvl in enumerate(counts[t]):
            ang = offset + 2 * math.pi * k / n
            lo, hi = RINGS[ring]
            r = min((lo + hi) / 2, 21.0)
            px, py = CENTER + r * math.cos(ang), CENTER + r * math.sin(ang)
            slots = _ring_slots(g, footprint(t), ring)
            if not slots:
                continue
            cx, cy, tx, ty = min(slots, key=lambda s: math.hypot(s[0] - px, s[1] - py))
            put(t, cx, cy, tx, ty, ring, lvl, WHY.get(t, f"{ring} ring: soaks damage and fills the outline"))

    # defenses: greedy on building tiles, diminishing returns for tiles already covered
    order = [t for t in PLACE_ORDER if t in counts] + [t for t in counts if t in gamedata.defenses()
                                                       and t not in PLACE_ORDER and t != "TownHall"]
    n_def = sum(len(counts[t]) for t in order)
    target = _outline(placed, n_def)
    air = {t: 0 for t in target}
    ground = {t: 0 for t in target}
    weight = {t: 1.0 for t in target}
    for p in placed:
        _mark_building(p, weight)
        info = _armed(p.type, th)
        if info:
            _add(info, p.x, p.y, air, ground)
    for t in order:
        ring = RING_OF.get(t, "outer")
        info = _armed(t, th) or gamedata.defenses().get(t, {})
        for lvl in counts[t]:
            slots = _ring_slots(g, footprint(t), ring)
            if not slots:
                continue
            best, best_gain, best_new = None, -1.0, 0
            for s in slots[::2] if len(slots) > 400 else slots:
                gain, new = _gain(t, info, s[0], s[1], air, ground, weight)
                if gain > best_gain:
                    best, best_gain, best_new = s, gain, new
            cx, cy, tx, ty = best
            if _armed(t, th):
                _add(info, cx, cy, air, ground)
            why = WHY.get(t, f"{ring} ring")
            if best_new:
                why += f"; this spot protects {best_new} building tiles no other defense reached"
            put(t, cx, cy, tx, ty, ring, lvl, why)
            _mark_building(placed[-1], weight)

    _repair(placed, g, th, target)
    cov = coverage([(p.type, p.x, p.y) for p in placed], th, target)
    _grade_buildings(placed, cov)
    for i, j in walls:
        placed.append(PlacedBuilding(type="Wall", x=i + 0.5, y=j + 0.5, footprint=1, category="wall",
                                     ring="core" if math.hypot(i + 0.5 - CENTER, j + 0.5 - CENTER) < 10 else "outer",
                                     why="wall: splits the base into compartments"))
    return placed, cov


def _outline(placed: list[PlacedBuilding], n_def: int) -> set[tuple[int, int]]:
    """Every tile inside the base: up to the outermost building (defenses will fill the inner rings)."""
    r = max(math.hypot(p.x - CENTER, p.y - CENTER) + p.footprint / 2 for p in placed)
    if n_def and r < RINGS["outer"][1] + 2:
        r = RINGS["outer"][1] + 2
    return {(i, j) for i in range(GRID) for j in range(GRID) if math.hypot(i + 0.5 - CENTER, j + 0.5 - CENTER) <= r}


def _tiles(p: PlacedBuilding) -> list[tuple[int, int]]:
    tx, ty = int(p.x - p.footprint / 2), int(p.y - p.footprint / 2)
    return [(i, j) for i in range(tx, tx + p.footprint) for j in range(ty, ty + p.footprint)]


def _mark_building(p: PlacedBuilding, weight: dict) -> None:
    for t in _tiles(p):
        if t in weight:
            weight[t] = 3.0  # building tiles are what destruction % is made of


def _grade_buildings(placed: list[PlacedBuilding], cov: Coverage) -> None:
    """Share of buildings (destruction % is counted per building) reached by >=1 air and >=2 ground defenses."""
    ok, weak = 0, []
    real = [p for p in placed if p.type != "Wall"]
    for p in real:
        ts = [t for t in _tiles(p) if 0 <= t[0] < GRID and 0 <= t[1] < GRID]
        a = max(cov.air_grid[i][j] for i, j in ts)
        gr = max(cov.ground_grid[i][j] for i, j in ts)
        if a >= 1 and gr >= 2:
            ok += 1
        else:
            weak.append(p.type)
    cov.buildings = len(real)
    cov.buildings_protected_pct = round(100 * ok / max(1, len(real)), 1)
    cov.weak_buildings = weak


def _repair(placed: list[PlacedBuilding], g: _Grid, th: int, target: set, budget_s: float = 3.0) -> None:
    """If some base tile is still out of reach, move outer defenses to spots that close the gap.
    Incremental (only the tiles a defense reaches are recounted) and time-capped, so a big or odd
    village can't stall the request."""
    import time
    deadline = time.time() + budget_s
    air = {t: 0 for t in target}
    ground = {t: 0 for t in target}
    reach: dict[int, list] = {}
    for k, p in enumerate(placed):
        info = _armed(p.type, th)
        if info:
            reach[k] = _reach(info, p.x, p.y)
            _bump(info, reach[k], air, ground, +1)

    def missing() -> int:
        return sum(1 for c in air.values() if c == 0) + sum(1 for c in ground.values() if c == 0)

    for _ in range(3):
        if missing() == 0 or time.time() > deadline:
            return
        improved = False
        order = sorted((k for k, p in enumerate(placed) if k in reach and p.ring in ("outer", "inner")),
                       key=lambda k: -math.hypot(placed[k].x - CENTER, placed[k].y - CENTER))
        for k in order:
            if time.time() > deadline:
                return
            p, info = placed[k], _armed(placed[k].type, th)
            _bump(info, reach[k], air, ground, -1)
            lost = sum(_zero(info, t, air, ground) for t in reach[k] if t in air)
            fp = p.footprint
            tx0, ty0 = int(p.x - fp / 2), int(p.y - fp / 2)
            for i in range(tx0, tx0 + fp):  # lift it off the grid
                for j in range(ty0, ty0 + fp):
                    g.used[i][j] = False
            best = (lost, p.x, p.y, tx0, ty0, reach[k])
            for ring in ("outer", "edge"):
                for cx, cy, tx, ty in _slots(g, fp, ring)[::2]:
                    r = _reach(info, cx, cy)
                    gain = sum(_zero(info, t, air, ground) for t in r if t in air)
                    if gain > best[0]:
                        best = (gain, cx, cy, tx, ty, r)
            gain, cx, cy, tx, ty, r = best
            g.take(tx, ty, fp)
            if gain > lost:
                p.x, p.y = cx, cy
                p.why += "; moved here so no base tile is left uncovered"
                improved = True
            reach[k] = r if gain > lost else reach[k]
            _bump(info, reach[k], air, ground, +1)
            if missing() == 0:
                return
        if not improved:
            return


def _zero(info: dict, t, air: dict, ground: dict) -> int:
    """How many of this defense's target kinds (air/ground) have no coverage on tile t (0, 1 or 2)."""
    n = 0
    if info["targets"] in ("air", "both") and air[t] == 0:
        n += 1
    if info["targets"] in ("ground", "both") and ground[t] == 0:
        n += 1
    return n


def _bump(info: dict, tiles: list, air: dict, ground: dict, d: int) -> None:
    for t in tiles:
        if t in air:
            if info["targets"] in ("air", "both"):
                air[t] += d
            if info["targets"] in ("ground", "both"):
                ground[t] += d


def _add(info: dict, x: float, y: float, air: dict, ground: dict) -> None:
    for t in _reach(info, x, y):
        if t in air:
            if info["targets"] in ("air", "both"):
                air[t] += 1
            if info["targets"] in ("ground", "both"):
                ground[t] += 1


def _gain(btype: str, info: dict, x: float, y: float, air: dict, ground: dict,
          weight: dict | None = None) -> tuple[float, int]:
    """Value of a spot: sum over reached tiles of tile weight (building 3, empty 1) x a diminishing value
    of one more defense there (0 -> 10, 1 -> 5, 2 -> 2, 3 -> 0.3, more -> 0.05). Overlap is worth little."""
    if not info or btype == "AirSweeper":  # sweeper: face the side with the least air coverage
        weak = sum(1 for t, c in air.items() if c <= 1 and math.hypot(t[0] - x, t[1] - y) <= 15)
        return float(weak), 0
    value = (10.0, 5.0, 2.0, 0.3)
    gain, new = 0.0, 0
    hits_air, hits_ground = info["targets"] in ("air", "both"), info["targets"] in ("ground", "both")
    for t in _reach(info, x, y):
        if t not in air:
            continue
        wt = weight.get(t, 1.0) if weight else 1.0
        for hit, grid in ((hits_air, air), (hits_ground, ground)):
            if hit:
                c = grid[t]
                gain += wt * (value[c] if c < len(value) else 0.05)
                new += c == 0 and wt > 1
    return gain, new


# ---------- 4 + 5. upgrade candidates, weights and sequence ----------

def _ratio(pairs: list[tuple[int, int]]) -> float:
    pairs = [(lv, mx) for lv, mx in pairs if mx]
    return sum(min(1.0, lv / mx) for lv, mx in pairs) / len(pairs) if pairs else 1.0


def progress(village: Village) -> dict[str, float]:
    """How built-up each category is for this TH (1 = maxed)."""
    th = village.town_hall
    cats: dict[str, list[tuple[int, int]]] = {"defense": [], "army": [], "resource": [], "hero": []}
    have: dict[str, int] = {}
    for b in village.buildings:
        have[b.type] = have.get(b.type, 0) + 1
        c = category(b.type)
        if c in cats:
            cats[c].append((b.level, max_level(b.type, th) or b.level or 1))
    for t in all_types():  # missing buildings count as level 0
        if t in NOT_BUILT or t not in data()["upgrades"]:
            continue
        miss = expected_count(t, th) - have.get(t, 0)
        if village.buildings and miss > 0 and not village.scouted_at:
            cats.setdefault(category(t), []).extend([(0, max_level(t, th) or 1)] * miss)
    cats["hero"] = [(h.get("level", 0), h.get("maxLevel") or 1) for h in village.heroes]
    troops = [(t.get("level", 0), t.get("maxLevel") or 1) for t in village.troops]
    out = {c: round(_ratio(v), 3) for c, v in cats.items()}
    if troops:  # lab progress (troop levels from the API) is part of offense
        out["army"] = round((out["army"] + _ratio(troops)) / 2, 3)
    return out


RULE_PATTERNS = {
    "offense_first": re.compile(r"(prioriti[sz]e|focus( on)?|first)\s*(offen[cs]e|army|attack)|offen[cs]e first"),
    "defense_first": re.compile(r"(prioriti[sz]e|focus( on)?)\s*(defen[cs]e)|defen[cs]e first"),
    "no_heroes_war": re.compile(r"no hero(es)? upgrades? (during|in) (cwl|war|league)"),
    "no_heroes": re.compile(r"^no hero(es)? upgrades?$"),
}


def parse_rules(rules: list[str]) -> dict:
    out = {"flags": set(), "no": set()}
    for raw in rules:
        r = raw.strip().lower()
        for flag, pat in RULE_PATTERNS.items():
            if pat.search(r):
                out["flags"].add(flag)
        m = re.fullmatch(r"(?:no|don'?t upgrade|skip) (.+?)(?: upgrades?)?", r)
        if m and "hero" not in m.group(1):
            name = m.group(1).strip().rstrip("s")
            if name in ("defense", "army", "resource", "townhall", "town hall"):
                out["no"].add(name.replace(" ", ""))
            else:
                canon = gamedata.canonical_building(name)
                key = re.sub(r"[^a-z]", "", name)
                canon = canon if canon != "Other" else next(
                    (t for t in all_types() if re.sub(r"[^a-z]", "", t.lower()) == key), None)
                if canon:
                    out["no"].add(canon)
    return out


def weights(village: Village, prog: dict[str, float], res: list[ResourceStatus], war: WarSchedule,
            now: datetime, rules: dict) -> tuple[dict[str, float], list[str]]:
    """Category priority for THIS village: the furthest-behind category leads, adjusted for war and rules."""
    w, why = {}, []
    for c in ("defense", "army", "hero", "resource"):
        gap = 1 - prog.get(c, 1.0)
        base = 0.3 if c == "resource" else 0.6
        w[c] = round(base + 2.0 * gap, 2)
        why.append(f"{c}: {prog.get(c, 1.0):.0%} built for TH{village.town_hall} -> weight {w[c]:.2f}")
    behind = max(("defense", "army", "hero"), key=lambda c: 1 - prog.get(c, 1.0))
    why.append(f"Furthest behind: {behind}, so it leads the queue.")
    rushed = min(prog.get("defense", 1), prog.get("army", 1), prog.get("hero", 1))
    w["townhall"] = 1.5 if rushed >= 0.9 else 0.05
    why.append("Town Hall: ready to go up (everything ≥90%)" if rushed >= 0.9 else
               f"Town Hall: hold (lowest category {rushed:.0%}; going up now would rush the base)")
    battle = parse_time(war.battle_start)
    if war.type != "none" and battle and battle - now <= timedelta(days=7):
        w["defense"] = round(w["defense"] + 0.3, 2)
        why.append(f"{war.type} war battle day in {(battle - now).total_seconds() / 3600:.0f}h: defense +0.30 "
                   f"(upgrades finished before then count in the war base)")
    if "offense_first" in rules["flags"]:
        w["army"], w["hero"] = round(w["army"] * 1.5, 2), round(w["hero"] * 1.5, 2)
        why.append("Your rule: offense first -> army and heroes x1.5")
    if "defense_first" in rules["flags"]:
        w["defense"] = round(w["defense"] * 1.5, 2)
        why.append("Your rule: defense first -> defense x1.5")
    for r in res:
        if r.status in ("full", "near_full"):
            why.append(f"{LABEL[r.resource]} {r.fill:.0%} full: upgrades paid in {LABEL[r.resource]} get a bonus")
    return w, why


def candidates(village: Village, now: datetime) -> list[dict]:
    th = village.town_hall
    real_rows = {(canon(r["name"]) or r["name"], r.get("level")): r for r in village.upgradable if r.get("name")}
    out: list[dict] = []
    seen: dict[str, int] = {}
    for b in village.buildings:
        seen[b.type] = seen.get(b.type, 0) + 1
        if b.type == "TownHall":
            continue
        idx = seen[b.type]
        until = parse_time(b.upgrading_until)
        if until and until > now:
            continue  # already being upgraded
        mx = max_level(b.type, th)
        if mx and b.level < mx:
            res, cost, hours = upgrade_cost(b.type, b.level + 1)
            real = real_rows.get((b.type, b.level + 1))   # read from the game's own Build list by the scout
            if real:
                res, cost, hours = real.get("resource") or res, real.get("cost") or cost, real.get("hours") or hours
            out.append({"id": f"{b.type}#{idx}", "building": b.type, "category": category(b.type), "new": False,
                        "from": b.level, "to": b.level + 1, "max": mx, "resource": res, "cost": cost, "hours": hours,
                        "verified": bool(real)})
    new_in_list = {canon(r["name"]) for r in village.upgradable if r.get("name") and r.get("level") == 1}
    if village.buildings:  # buildings this TH unlocks that the player hasn't built yet
        for t in all_types():
            if t in NOT_BUILT or t not in data()["upgrades"]:
                continue
            if village.scouted_at and t not in new_in_list:
                continue   # a scout read the layout from a screenshot, which misses buildings (e.g. an Eagle
                           # Artillery you already have): only the game's own list may say "build a new one"
            for k in range(seen.get(t, 0), expected_count(t, th)):
                res, cost, hours = upgrade_cost(t, 1)
                out.append({"id": f"{t}#{k + 1}", "building": t, "category": category(t), "new": True,
                            "from": 0, "to": 1, "max": max_level(t, th) or 1, "resource": res, "cost": cost,
                            "hours": hours})
    have = {(c["building"], c["to"]) for c in out}
    for r in village.upgradable:   # rows the game offers that the (screenshot-read) layout didn't produce
        t, lv = canon(r.get("name") or ""), r.get("level")
        if not t or not lv or t in NOT_BUILT or t in data()["heroes"] or t not in data()["upgrades"] or (t, lv) in have:
            continue
        have.add((t, lv))
        res, cost, hours = upgrade_cost(t, lv)
        out.append({"id": f"{t}@{lv}", "building": t, "category": category(t), "new": lv == 1, "from": lv - 1, "to": lv,
                    "max": max_level(t, th) or lv, "resource": r.get("resource") or res, "cost": r.get("cost") or cost,
                    "hours": r.get("hours") or hours, "verified": True})
    for h in village.heroes:
        until = parse_time(h.get("upgrading_until"))
        lv, mx = h.get("level", 0), h.get("maxLevel") or 0
        if until and until > now or lv >= mx:
            continue
        res, cost, hours = hero_cost(h["name"], lv + 1)
        out.append({"id": f"{h['name']}#1", "building": h["name"], "category": "hero", "new": False, "from": lv,
                    "to": lv + 1, "max": mx, "resource": res, "cost": cost, "hours": hours})
    for r in village.lab_options:  # what the Laboratory itself offers (read by the scout): real cost and time
        lv = r.get("level")
        if not r.get("name") or not lv:
            continue
        res, cost, hours = lab_cost(lv)
        api_max = next((t.get("maxLevel") for t in village.troops if t.get("name") == r["name"]), None)
        out.append({"id": f"{r['name']}#lab", "building": r["name"], "category": "army", "new": False, "from": lv - 1,
                    "to": lv, "max": max(lv, api_max or lv), "resource": r.get("resource") or res, "cost": r.get("cost") or cost,
                    "hours": r.get("hours") or hours, "lab": True, "verified": True})
    for t in [] if village.lab_options else village.troops:  # else: estimate from troop levels (API / file)
        lv, mx = t.get("level", 0), t.get("maxLevel") or 0
        if lv >= mx:
            continue
        res, cost, hours = lab_cost(lv + 1, mx)
        out.append({"id": f"{t['name']}#lab", "building": t["name"], "category": "army", "new": False, "from": lv,
                    "to": lv + 1, "max": mx, "resource": res, "cost": cost, "hours": hours, "lab": True})
    if th < 17:
        u = data()["upgrades"]["TownHall"]
        f = (th + 1) / 17
        out.append({"id": "TownHall#1", "building": "TownHall", "category": "townhall", "new": False, "from": th,
                    "to": th + 1, "max": 17, "resource": u["resource"], "cost": int(u["cost_top"] * f ** 1.6),
                    "hours": round(u["hours_top"] * f ** 1.3, 1)})
    return out


def war_effect(c: dict, start: datetime, end: datetime, war: WarSchedule) -> tuple[str, str]:
    """What this upgrade does around the war (or to the village if there is no war)."""
    if c.get("lab"):
        battle_ = parse_time(war.battle_start)
        if war.type == "none" or not battle_:
            return "none", "Research only; the troop stays usable at its old level meanwhile."
        if end <= battle_:
            return "ready_for_war", "Research done before attacks start: the new troop level is ready for the war."
        return "none", "Still researching on war day: that troop attacks at its old level."
    kind = "hero" if c["category"] == "hero" else data()["upgrades"].get(c["building"], {}).get("war_effect", "none")
    battle, b_end = parse_time(war.battle_start), parse_time(war.battle_end)
    ends = f"ends {iso(end)}"
    if war.type == "none" or not battle:
        if kind == "home_defense":
            return "home_defense_offline", f"No war. Offline for home defense for {_fmt_hours(c['hours'])} ({ends})."
        if kind == "hero":
            return "hero_unavailable", f"No war. {c['building']} can't attack for {_fmt_hours(c['hours'])}."
        if kind == "lab":
            return "lab_blocked", "No war. Research pauses while the Laboratory upgrades."
        return "none", f"No war. {ends}; nothing else is affected."
    overlaps = start < b_end and end > battle
    if kind == "hero":
        if overlaps:
            return "hero_unavailable", (f"{c['building']} is still upgrading during the {war.type} attacks "
                                        f"({ends}, battle day starts {iso(battle)}): he/she can't attack.")
        return "none", f"Done before the {war.type} attacks start ({iso(battle)})." if end <= battle else \
            f"Starts after the {war.type} ends."
    if c["category"] in ("defense", "townhall") or kind == "home_defense":
        if end <= battle:
            return "ready_for_war", "Done before attacks start: the new level defends in this war."
        return "old_level_in_war", "Not done by battle day: war uses the old level (no loss); offline at home meanwhile."
    if kind == "lab" and overlaps:
        return "lab_blocked", "Research pauses during the war; plan war armies with current troop levels."
    if kind == "training" and overlaps:
        return "training_slowed", "Upgrading during the war: check you can still train your war army (approximate)."
    return "none", f"{ends}; does not affect the war."


def sequence(village: Village, now: datetime, war: WarSchedule, w: dict[str, float], res: list[ResourceStatus],
             builders: list[BuilderStatus], rules: dict, excluded: set[str] = frozenset(),
             max_steps: int | None = None, lab: LabStatus | None = None) -> list[UpgradeStep]:
    """Greedy over two kinds of slots: every builder (buildings, heroes) and the Laboratory (troop research).
    At each step the slot that frees first takes the best-scoring candidate given money and the war schedule.
    A hero upgrade that would still run on war day is delayed until the war is over (heroes can't attack)."""
    cands = [c for c in candidates(village, now) if c["id"] not in excluded
             and c["building"] not in rules["no"] and c["category"] not in rules["no"]]
    lab = lab or lab_status(village, now)
    fill = {r.resource: r.fill for r in res}
    cap = {r.resource: r.cap for r in res}
    spent = {r: 0 for r in RESOURCES}
    free_at = {b.id: parse_time(b.free_at) for b in builders}
    free_at[0] = parse_time(lab.free_at)          # slot 0 = the Laboratory
    idle_lab = lab.idle
    battle, b_end = parse_time(war.battle_start), parse_time(war.battle_end)
    n = max_steps or max(8, min(24, 3 * len(builders) + 4 + 3 * len(village.heroes)))
    steps: list[UpgradeStep] = []
    while cands and len(steps) < n:
        slots = [k for k in free_at if any(bool(c.get("lab")) == (k == 0) for c in cands)]
        if not slots:
            break
        bid = min(slots, key=lambda k: free_at[k])
        best = None
        for c in cands:
            if bool(c.get("lab")) != (bid == 0):
                continue
            r = c["resource"]
            have = village.resources.get(r, 0) - spent[r]
            wait_days = max(0.0, (c["cost"] - have) / income(village, r))
            start = max(free_at[bid], now + timedelta(days=wait_days))
            end = start + timedelta(hours=c["hours"])
            extra = []
            if c["category"] == "hero" and war.type != "none" and battle and end > battle and start < b_end:
                start = b_end                      # key hero must be able to attack: wait until the war is over
                end = start + timedelta(hours=c["hours"])
                extra.append(f"delayed to {iso(start)[5:16].replace('T', ' ')} UTC: upgrading now would disable "
                             f"{c['building']} for the {war.type} attacks")
            score, reasons = _score(c, w, fill, cap, start, end, now, war, battle, b_end, rules, wait_days)
            reasons += extra
            if c.get("verified"):
                score += 0.5
                reasons.append("+0.50 offered by the game right now (cost and time read from your own screen)")
            if c.get("lab"):
                if battle and war.type != "none" and (battle - now) <= timedelta(days=WAR_NEAR_DAYS)                         and end > battle and start < b_end:
                    score -= 8.0
                    reasons.append("-8.00 the war is near and this research would still be running when the attacks "
                                   "start: research a shorter troop, or wait until the war is over")
                elif battle and war.type != "none" and end <= battle:
                    reasons.append("research is done before the attacks start")
                if idle_lab and free_at[0] <= now:
                    score += 2.0
                    reasons.append("+2.00 your Laboratory is idle: every idle hour is wasted research")
                if battle and war.type != "none" and end <= battle:
                    score += 1.5
                    reasons.append("+1.50 finishes before the war attacks: a stronger army on war day")
            if best is None or score > best[0]:
                best = (score, reasons, c, start, end, wait_days)
        score, reasons, c, start, end, wait_days = best
        cands.remove(c)
        free_at[bid] = end
        spent[c["resource"]] += c["cost"]
        impact, note = war_effect(c, start, end, war)
        steps.append(UpgradeStep(
            order=len(steps) + 1, id=c["id"], building=c["building"], category=c["category"], new_building=c["new"],
            from_level=c["from"], to_level=c["to"], resource=c["resource"], cost=c["cost"], hours=c["hours"],
            builder=bid, slot="lab" if bid == 0 else "builder", start=iso(start), end=iso(end),
            affordable_now=wait_days == 0, score=round(score, 2), reasons=reasons, war_impact=impact, war_note=note))
    return steps


def _score(c, w, fill, cap, start, end, now, war, battle, b_end, rules, wait_days) -> tuple[float, list[str]]:
    reasons = []
    u = data()["upgrades"].get(c["building"], {})
    impact = u.get("impact", 4 if c["category"] == "hero" else 2)
    gap = 1 - c["from"] / max(1, c["max"])
    wc = w.get(c["category"], 0.5)
    s = wc * impact * (0.5 + gap)
    reasons.append(f"{c['category']} weight {wc:.2f} x impact {impact} x (0.5 + {gap:.0%} below max) = {s:.2f}")
    if c["new"]:
        s += 3 * wc
        reasons.append(f"+{3 * wc:.2f} new building this TH unlocks (biggest jump per builder hour)")
    r = c["resource"]
    if fill.get(r, 0) >= 0.85:
        s += 1.5
        reasons.append(f"+1.50 spends {LABEL[r]} ({fill[r]:.0%} full, otherwise wasted)")
    if c["cost"] > cap.get(r, 1e12):
        s -= 10
        reasons.append(f"-10 costs {_fmt_amount(c['cost'])} {LABEL[r]}, more than your storage holds: upgrade storages")
    if wait_days > 0:
        pen = min(3.0, wait_days * 0.5)
        s -= pen
        reasons.append(f"-{pen:.2f} not affordable yet: ~{wait_days:.1f} days of farming {LABEL[r]}")
    else:
        reasons.append(f"affordable now ({_fmt_amount(c['cost'])} {LABEL[r]})")
    s -= 0.004 * c["hours"]
    reasons.append(f"-{0.004 * c['hours']:.2f} takes {_fmt_hours(c['hours'])} of a builder")
    if war.type != "none" and battle:
        overlaps = start < b_end and end > battle
        if c["category"] == "hero" and overlaps:
            pen = 6.0 if ("no_heroes_war" in rules["flags"] or war.type == "CWL") else 3.0
            s -= pen
            reasons.append(f"-{pen:.2f} hero would be upgrading during the {war.type} attacks")
        elif c["category"] == "defense" and end <= battle:
            s += 1.0
            reasons.append("+1.00 finishes before battle day: counts in the war base")
    if c["category"] == "hero" and "no_heroes" in rules["flags"]:
        s -= 20
        reasons.append("-20 your rule: no hero upgrades")
    return s, reasons


# ---------- input ----------

def load(raw: dict) -> Village:
    """A village JSON (inputs/villages) -> Village. Accepts the older sample keys too
    (townHallLevel, war_schedule.next_war_start)."""
    raw = dict(raw)
    if "town_hall" not in raw and "townHallLevel" in raw:
        raw["town_hall"] = raw.pop("townHallLevel")
    ws = raw.pop("war_schedule", None)
    if ws and "war" not in raw:
        kind = ws.get("type", "regular")
        raw["war"] = {"type": "CWL" if kind.lower() == "cwl" else "regular" if kind else "none",
                      "battle_start": ws.get("battle_start") or ws.get("next_war_start"),
                      "prep_start": ws.get("prep_start")}
    buildings = []
    for b in raw.get("buildings", []):
        canon = gamedata.canonical_building(b["type"])
        if canon == "Other":
            key = re.sub(r"[^a-z]", "", b["type"].lower())
            canon = next((t for t in all_types() if t.lower() == key), b["type"])
        buildings.append({**b, "type": canon})
    raw["buildings"] = buildings
    return Village.model_validate({k: v for k, v in raw.items() if k in Village.model_fields})


def refresh_from_player(v: Village, player: dict) -> Village:
    """Official API data wins for what it knows: TH level, heroes, troops (home village only)."""
    heroes_now = {h["name"]: h for h in v.heroes}
    heroes = [{**heroes_now.get(h["name"], {}), "name": h["name"], "level": h["level"], "maxLevel": h.get("maxLevel")}
              for h in player.get("heroes", []) if h.get("village", "home") == "home"]
    troops = [{"name": t["name"], "level": t["level"], "maxLevel": t.get("maxLevel")}
              for t in player.get("troops", []) if t.get("village", "home") == "home"]
    return v.model_copy(update={"town_hall": int(player.get("townHallLevel", v.town_hall)),
                                "heroes": heroes or v.heroes, "troops": troops or v.troops,
                                "name": v.name or player.get("name", ""), "tag": player.get("tag", v.tag)})


# ---------- overlay output ----------

def default_calibration(width: int, height: int, iso: float = 0.75):
    """Grid -> screen without vision: assumes the village is fully zoomed out and centred
    (the 44-tile diamond fills ~85% of the screen height)."""
    from app.schemas import Calibration
    tile_h = 0.85 * height / GRID
    tile_w = tile_h / iso
    return Calibration(image_w=width, image_h=height, origin_x=width / 2, origin_y=height / 2 - CENTER * tile_h,
                       tile_w=tile_w, tile_h=tile_h)


def apply_hud(v: Village, hud: dict, now: datetime) -> tuple[Village, list[str]]:
    """Merge what vision read from the screen (resource bar, builder counter) into the village."""
    notes, upd = [], {}
    res = {r: hud[r] for r in RESOURCES if r in hud}
    if res:
        upd["resources"] = {**v.resources, **res}
        notes.append("Read from screen: " + ", ".join(f"{LABEL[r]} {_fmt_amount(n)}" for r, n in res.items()))
    caps = {r: hud[f"{r}_cap"] for r in RESOURCES if f"{r}_cap" in hud}
    if caps:
        upd["storage_cap"] = {**v.storage_cap, **caps}
    total, free = hud.get("builders_total"), hud.get("builders_free")
    if total:
        known = {b.id: b for b in v.builders}
        busy_ids = [b.id for b in v.builders if (parse_time(b.busy_until) or now) > now]
        n_busy = total - (free if free is not None else total - len(busy_ids))
        builders = []
        for i in range(1, total + 1):
            b = known.get(i)
            if i <= n_busy and b and (parse_time(b.busy_until) or now) > now:
                builders.append(b)
            elif i <= n_busy:  # busy on screen but we don't know until when: assume 1 day
                builders.append({"id": i, "busy_until": iso(now + timedelta(days=1)), "task": "unknown (from screen)"})
            else:
                builders.append({"id": i})
        upd["builders"] = builders
        notes.append(f"Builders on screen: {free if free is not None else '?'}/{total} free")
    if hud.get("town_hall_level") and not v.buildings:
        upd["town_hall"] = hud["town_hall_level"]
    return (Village.model_validate({**v.model_dump(), **upd}) if upd else v), notes


# level-1 building art for the overlay's ghost base (ClashKing asset host; same host the attack overlay uses).
# A type with no art is drawn as a plain block instead (NO_IMAGE).
IMAGE_SLUG = {"MultiArcherTower": "multi-archer_tower", "XBow": "x-bow", "ElixirCollector": "elixir_collector",
              "BuilderHut": "builder%27s_hut"}
NO_IMAGE: set[str] = set()


def image_url(btype: str, level: int = 1) -> str | None:
    if btype in NO_IMAGE:
        return None
    slug = IMAGE_SLUG.get(btype) or re.sub(r"(?<!^)(?=[A-Z])", "_", btype).lower()
    return f"https://assets.clashk.ing/buildings/home-village/{slug}/level_{level}.webp"


def screen_markers(placement: list[PlacedBuilding], cal) -> list[dict]:
    """Each recommended building as a footprint diamond in screen fractions (u, v in 0..1)."""
    out = []
    for p in sorted(placement, key=lambda p: p.x + p.y):  # far to near: near sprites overlap far ones
        h = p.footprint / 2
        corners = [(p.x - h, p.y - h), (p.x + h, p.y - h), (p.x + h, p.y + h), (p.x - h, p.y + h)]
        pts = [cal.to_image(x, y) for x, y in corners]
        cx, cy = cal.to_image(p.x, p.y)
        out.append({"type": p.type, "category": p.category, "ring": p.ring,
                    "u": round(cx / cal.image_w, 4), "v": round(cy / cal.image_h, 4),
                    "poly": [[round(px / cal.image_w, 4), round(py / cal.image_h, 4)] for px, py in pts],
                    "image": image_url(p.type),
                    "label": "" if p.type == "Wall" else SHORT.get(p.type, p.type[:3].upper())})
    return out


SHORT = {"TownHall": "TH", "ClanCastle": "CC", "AirDefense": "AD", "AirSweeper": "SW", "InfernoTower": "INF",
         "Scattershot": "SS", "EagleArtillery": "EA", "Monolith": "MON", "XBow": "XB", "WizardTower": "WT",
         "BombTower": "BT", "HiddenTesla": "HT", "ArcherTower": "AT", "Cannon": "C", "Mortar": "M",
         "SpellTower": "ST", "BuilderHut": "BH", "MultiArcherTower": "MAT", "RicochetCannon": "RC",
         "ArmyCamp": "Camp", "Barracks": "Bar", "DarkBarracks": "DBar", "Laboratory": "Lab", "SpellFactory": "SF",
         "DarkSpellFactory": "DSF", "Workshop": "WS", "PetHouse": "Pet", "Blacksmith": "BS", "GoldMine": "Au",
         "ElixirCollector": "Ex", "DarkElixirDrill": "DE", "GoldStorage": "GS", "ElixirStorage": "ES",
         "DarkElixirStorage": "DES"}


def overlay_lines(plan) -> list[str]:
    """The overlay panel's text, shared by the Android and desktop overlays."""
    L = []
    L.append("STORAGES")
    for r in plan.resources:
        L.append(f"  {LABEL[r.resource]:<11} {_fmt_amount(r.amount):>6} / {_fmt_amount(r.cap):<6} {r.fill:>4.0%}  {r.status}")
    L.append(f"BUILDERS  {plan.free_builders}/{len(plan.builders)} free" + "".join(
        f"\n  #{b.id} busy until {b.free_at[5:16].replace('T', ' ')} ({b.task})" for b in plan.builders if b.busy))
    if plan.lab is not None:
        L.append("LAB  idle now" if plan.lab.idle else
                 f"LAB  busy until {plan.lab.free_at[5:16].replace('T', ' ')} ({plan.lab.task})")
    if plan.war.type != "none":
        L.append(f"WAR  {plan.war.type}: attacks {plan.war.battle_start[5:16].replace('T', ' ')} -> "
                 f"{plan.war.battle_end[5:16].replace('T', ' ')} UTC")
    else:
        L.append("WAR  none scheduled")
    lead = sorted(((w, c) for c, w in plan.weights.items() if c != "townhall"), reverse=True)
    L.append("PRIORITY for you: " + " > ".join(c for _, c in lead))
    L.append("")
    L.append("UPGRADE NEXT")
    icon = {"ready_for_war": "✔ war", "old_level_in_war": "old lvl in war", "hero_unavailable": "⚠ hero out",
            "lab_blocked": "lab paused", "home_defense_offline": "offline (home)", "training_slowed": "⚠ training",
            "none": ""}
    for s in plan.sequence:
        what = f"BUILD {s.building}" if s.new_building else f"{s.building} {s.from_level}->{s.to_level}"
        if s.slot == "lab":
            what = f"LAB {what}"
        L.append(f" {s.order:>2}. {what}  {_fmt_amount(s.cost)} {LABEL[s.resource]}, {_fmt_hours(s.hours)}, "
                 f"{'Lab' if s.slot == 'lab' else 'B' + str(s.builder)} {s.start[5:16].replace('T', ' ')}→{s.end[5:16].replace('T', ' ')}  {icon[s.war_impact]}")
        if s.war_note:
            L.append(f"     {s.war_note}")
    for i in plan.issues:
        L.append(f"{'⛔' if i.severity == 'block' else '⚠'} {i.message}")
    if plan.coverage:
        L.append("")
        L.append(f"PLACEMENT  coverage air {plan.coverage.air_pct:.0f}% / ground {plan.coverage.ground_pct:.0f}%"
                 + (f" (your layout now: air {plan.current_coverage.air_pct:.0f}% / ground "
                    f"{plan.current_coverage.ground_pct:.0f}%)" if plan.current_coverage else ""))
        cv = plan.coverage
        L.append(f"  {cv.buildings_protected_pct:.0f}% of {cv.buildings} buildings protected (>=1 air and >=2 ground"
                 " defenses reach them: no free % for a 1-star)"
                 + (f"; weak: {', '.join(sorted(set(cv.weak_buildings)))}" if cv.weak_buildings else ""))
        n_walls = sum(p.type == "Wall" for p in plan.placement)
        if n_walls:
            L.append(f"  WALLS: {n_walls} in 3 rings (core, inner, outer) with spokes between them; "
                     "camps/collectors outside the last ring slow attackers down")
        for ring in ("core", "inner", "outer", "edge"):
            group: dict[str, int] = {}
            for p in plan.placement:
                if p.ring == ring and p.type != "Wall":
                    group[p.type] = group.get(p.type, 0) + 1
            if group:
                L.append(f"  {ring}: " + ", ".join(f"{n}× {t}" if n > 1 else t for t, n in group.items()))
    return L


# ---------- guided flows for the overlay ----------

def canon(name: str) -> str | None:
    """'Air Defense', 'army camp', 'X-Bow' -> our type; hero names stay hero names; None if unknown."""
    key = re.sub(r"[^a-z]", "", name.lower())
    for h in data()["heroes"]:
        if re.sub(r"[^a-z]", "", h.lower()) == key:
            return h
    c = gamedata.canonical_building(name)
    if c != "Other":
        return c
    return next((t for t in all_types() if t.lower() == key or t.lower().rstrip("s") == key.rstrip("s")), None)


def _level_ratio(village: Village, btype: str) -> float | None:
    """Built level / max level across every building of this type the TH allows (missing ones count 0)."""
    n, mx = expected_count(btype, village.town_hall), max_level(btype, village.town_hall)
    if not n or not mx:
        return None
    levels = sorted((b.level for b in village.buildings if b.type == btype), reverse=True)[:n]
    if village.scouted_at:   # read from a screenshot: unseen buildings are unknown, not level 0
        return sum(min(1.0, lv / mx) for lv in levels) / len(levels) if levels else None
    return sum(min(1.0, lv / mx) for lv in levels) / n


def base_needs(village: Village) -> dict | None:
    """Where the base is weak: air defense, ground defense, troop capacity (army camps). Each 0..1 (1 = maxed
    for this TH); defenses weighted by their dps. None when we don't know the buildings."""
    if not village.buildings:
        return None
    th = village.town_hall
    acc = {"air": [0.0, 0.0], "ground": [0.0, 0.0]}
    for t, info in gamedata.defenses().items():
        if th < info.get("armed_from_th", 0) or t == "TownHall":
            continue
        r = _level_ratio(village, t)
        n = expected_count(t, th)
        if r is None or not n:
            continue
        w = info["dps"] * n
        for kind, hit in (("air", info["targets"] in ("air", "both")), ("ground", info["targets"] in ("ground", "both"))):
            if hit:
                acc[kind][0] += w * r
                acc[kind][1] += w
    out = {k: round(a / b, 3) for k, (a, b) in acc.items() if b}
    camps = _level_ratio(village, "ArmyCamp")
    if camps is not None:
        out["troops"] = round(camps, 3)
    return out


def _war_clash(c: dict, start: datetime, end: datetime, war: WarSchedule) -> bool:
    """A defense / Clan Castle / Town Hall upgrade still running when the war attacks begin (or during them)
    would be offline or at its old level when the enemy hits."""
    battle, b_end = parse_time(war.battle_start), parse_time(war.battle_end)
    if war.type == "none" or not battle:
        return False
    sensitive = c["category"] in ("defense", "townhall")
    return sensitive and end > battle and start < b_end


def merge_rows(pages: list[list[dict]]) -> list[dict]:
    """Rows read from several screens of the (scrolled) Builders list -> one list: the same upgrade seen on two
    overlapping screens is kept once. Each row remembers its screen (`page`)."""
    seen: dict[tuple, dict] = {}
    for pi, rows in enumerate(pages):
        for r in rows:
            key = (canon(r["name"]) or re.sub(r"[^a-z]", "", r["name"].lower()), r.get("level"))
            seen.setdefault(key, {**r, "page": pi})
    return list(seen.values())


def find_row(rows: list[dict], target: str) -> dict | None:
    """The row of the Builders list that is `target` (a building / hero name) on the current screen."""
    want = canon(target) or target
    return next((r for r in rows if (canon(r["name"]) or r["name"]) == want), None)


def rank_upgrade_rows(rows: list[dict], village: Village, now: datetime) -> dict:
    """The Builders menu rows read from the screen -> best one to tap, or advice to wait.
    Uses the same weights and score terms as the planned queue (every term explained in `reasons`)."""
    war = normalize_war(village.war)
    res = resource_status(village)
    builders = builder_status(village, now)
    rules = parse_rules(village.rules)
    w, why = weights(village, progress(village), res, war, now, rules)
    fill = {r.resource: r.fill for r in res}
    cap = {r.resource: r.cap for r in res}
    battle, b_end = parse_time(war.battle_start), parse_time(war.battle_end)
    needs = base_needs(village)
    free = [b for b in builders if not b.busy]
    start = now if free else min(parse_time(b.free_at) for b in builders)
    ranked = []
    for row in rows:
        t = canon(row["name"])
        if t is None:
            continue
        hero = t in data()["heroes"]
        to = row.get("level") or 1
        if hero:
            r_, cost, hours = hero_cost(t, to)
            cat, mx = "hero", data()["heroes"][t]["top_level"]
        else:
            r_, cost, hours = upgrade_cost(t, to)
            cat, mx = category(t), max_level(t, village.town_hall) or to
        r_ = row.get("resource") or r_
        cost = row.get("cost") or cost
        hours = row.get("hours") or hours
        c = {"id": f"{t}@{to}", "building": t, "category": cat, "new": False, "from": max(0, to - 1), "to": to,
             "max": mx, "resource": r_, "cost": cost, "hours": hours}
        have = village.resources.get(r_, 0)
        wait_days = max(0.0, (cost - have) / income(village, r_)) if village.resources else 0.0
        end = start + timedelta(hours=hours)
        score, reasons = _score(c, w, fill, cap, start, end, now, war, battle, b_end, rules, wait_days)
        if t in rules["no"] or cat in rules["no"]:
            score -= 20
            reasons.append("-20 your rule excludes it")
        clash = _war_clash(c, start, end, war)
        if clash:
            score -= 12
            reasons.append(f"-12 would still be upgrading when the war attacks start ({war.battle_start[5:16].replace('T', ' ')} UTC): "
                           "your defense would be broken")
        elif war.type != "none" and cat not in ("defense", "townhall") and not (cat == "hero"):
            score += 1.0
            reasons.append("+1.00 safe during the war: not a defense or Clan Castle")
        if needs:
            info = gamedata.defenses().get(t)
            if info and t not in ("ClanCastle", "TownHall") and info["targets"] in ("air", "ground", "both"):
                kinds = ["air", "ground"] if info["targets"] == "both" else [info["targets"]]
                gap = sum(1 - needs.get(k, 1.0) for k in kinds) / len(kinds)
                bonus = round(4 * gap, 2)
                score += bonus
                reasons.append(f"+{bonus:.2f} base is weakest vs {'/'.join(kinds)} "
                               f"({'/'.join(f'{needs.get(k, 1):.0%}' for k in kinds)} of max for TH{village.town_hall})")
            if t == "ArmyCamp" and "troops" in needs:
                bonus = round(4 * (1 - needs["troops"]), 2)
                score += bonus
                reasons.append(f"+{bonus:.2f} troop capacity is {needs['troops']:.0%} of max")
        reasons.append(f"cost {_fmt_amount(cost)} {LABEL[r_]}, you have {_fmt_amount(village.resources.get(r_, 0))}")
        impact, note = war_effect(c, start, end, war)
        ranked.append({"name": row["name"], "type": t, "to_level": to, "resource": r_, "cost": cost, "hours": hours,
                       "score": round(score, 2), "reasons": reasons, "war_impact": impact, "war_note": note,
                       "affordable": wait_days == 0, "war_clash": clash, "box": row["box"],
                       "page": row.get("page", 0)})
    ranked.sort(key=lambda x: -x["score"])
    best = ranked[0] if ranked else None
    if not free:
        verdict = "wait"
        advice = f"No free builder until {min(b.free_at for b in builders)[5:16].replace('T', ' ')}: don't start anything now."
    elif best is None:
        verdict, advice = "unknown", "Couldn't read the Builders menu: open it fully and try again."
    elif best["score"] < 0.5 or not best["affordable"] or best["war_clash"]:
        verdict = "wait"
        why_ = ("you can't afford it yet" if not best["affordable"] else
                "it would break your defense during the war" if best["war_clash"] else "it isn't worth a builder now")
        advice = f"Best option is {best['name']} but {why_}: keep farming / save, or pick a non-defense upgrade."
    else:
        verdict = "upgrade"
        advice = f"Tap {best['name']} (to level {best['to_level']}): {best['war_note']}"
    return {"verdict": verdict, "advice": advice, "best": best, "ranked": ranked, "free_builders": len(free),
            "weight_reasons": why, "needs": needs}


def plan_moves(seen: list, placement: list[PlacedBuilding], min_dist: float = 1.5) -> list[dict]:
    """Home village: which of your buildings to move where (same type matched to the nearest recommended spot).
    Core buildings first. Coordinates are grid tiles."""
    order = {"core": 0, "inner": 1, "outer": 2, "edge": 3}
    targets: dict[str, list[PlacedBuilding]] = {}
    for p in placement:
        targets.setdefault(p.type, []).append(p)
    moves = []
    for t, spots in targets.items():
        mine = [b for b in seen if b.type == t and b.x is not None]
        pairs = sorted(((math.hypot(b.x - s.x, b.y - s.y), i, j) for i, b in enumerate(mine) for j, s in enumerate(spots)))
        used_b, used_s = set(), set()
        for d, i, j in pairs:
            if i in used_b or j in used_s:
                continue
            used_b.add(i)
            used_s.add(j)
            if d >= min_dist:
                s = spots[j]
                moves.append({"type": t, "from": {"x": mine[i].x, "y": mine[i].y}, "to": {"x": s.x, "y": s.y},
                              "ring": s.ring, "why": s.why, "dist": round(d, 1)})
    moves.sort(key=lambda m: (order.get(m["ring"], 9), -m["dist"]))
    return moves


def layout_steps(placement: list[PlacedBuilding], tray: list[dict]) -> list[dict]:
    """Layout editor (empty base, buildings in a tray at the bottom): one building per step, TH first,
    then core -> edge. Each step points at its tray item (if read) and its target spot."""
    order = {"core": 0, "inner": 1, "outer": 2, "edge": 3}
    by_type: dict[str, dict] = {}
    for it in tray:
        t = canon(it["name"])
        if t and t not in by_type:
            by_type[t] = it
    steps = []
    real = [p for p in placement if p.type != "Wall"]
    for p in sorted(real, key=lambda p: (p.type != "TownHall", order.get(p.ring, 9), p.category != "defense", p.type)):
        steps.append({"type": p.type, "to": {"x": p.x, "y": p.y}, "footprint": p.footprint, "ring": p.ring,
                      "why": p.why, "tray": by_type.get(p.type, {}).get("box")})
    walls = [{"x": p.x, "y": p.y} for p in placement if p.type == "Wall"]
    if walls:  # one last step: every wall tile at once
        steps.append({"type": "Wall", "to": walls[0], "footprint": 1, "ring": "core", "walls": walls,
                      "why": f"{len(walls)} walls: core ring first, then the spokes and the outer rings",
                      "tray": by_type.get("Wall", {}).get("box")})
    return steps


# ---------- autopilot reminders ----------

def make_alerts(plan, now: datetime, soon_minutes: int = 30) -> list[dict]:
    """Things worth telling the player without being asked. Each has a stable `key` so the same situation is
    announced once, not on every re-plan."""
    out: list[dict] = []
    battle = parse_time(plan.war.battle_start) if plan.war.type != "none" else None

    def day(iso_s: str) -> str:
        return iso_s[5:16].replace("T", " ") + " UTC"

    if plan.lab is not None:
        step = next((s for s in plan.sequence if s.slot == "lab" and s.affordable_now), None)
        if plan.lab.idle and step:
            when = ("done before the war attacks" if battle and parse_time(step.end) <= battle else
                    "no war near" if not battle else "will still be running on war day")
            out.append({"kind": "lab", "key": f"lab-idle:{step.id}",
                        "text": f"Laboratory is idle: research {step.building} {step.from_level}->{step.to_level} "
                                f"({_fmt_hours(step.hours)}, ends {day(step.end)}, {when})."})
        elif not plan.lab.idle and (parse_time(plan.lab.free_at) - now) <= timedelta(minutes=soon_minutes):
            out.append({"kind": "lab", "key": f"lab-soon:{plan.lab.free_at}",
                        "text": f"Laboratory finishes at {day(plan.lab.free_at)}: have the next research ready."})
    by_builder = {}
    for s in plan.sequence:
        if s.slot == "builder":
            by_builder.setdefault(s.builder, s)
    for b in plan.builders:
        step = by_builder.get(b.id)
        if not b.busy and step and step.affordable_now:
            out.append({"kind": "builder", "key": f"builder-free:{b.id}:{step.id}",
                        "text": f"Builder {b.id} is free: start {step.building} {step.from_level}->{step.to_level} "
                                f"({_fmt_hours(step.hours)}, {step.war_note})."})
        elif b.busy and (parse_time(b.free_at) - now) <= timedelta(minutes=soon_minutes):
            out.append({"kind": "builder", "key": f"builder-soon:{b.id}:{b.free_at}",
                        "text": f"Builder {b.id} finishes {b.task or 'its upgrade'} at {day(b.free_at)}."})
    if battle and (battle - now) <= timedelta(hours=12):
        for i in plan.issues:
            if "battle day" in i.message or "attacks" in i.message:
                out.append({"kind": "war", "key": f"war:{i.scenario}:{i.message[:40]}", "text": f"War soon: {i.message}"})
    return out


# ---------- own-village scout ----------

def build_snapshot(base: Village, hud: dict | None, seen: list | None, th: int | None, busy_rows: list[dict] | None,
                   build_rows: list[dict], lab: dict | None, now: datetime,
                   builders: tuple[int | None, int | None] | None = None) -> tuple[Village, dict]:
    """Everything the own-village scout read -> one Village (for the planner and the Village Finder) + a summary.
    hud: resource bar / builder counter; seen: buildings with levels and positions; busy_rows: the builder panel;
    build_rows: the (merged) Build list; lab: the Laboratory screen. Anything not read keeps the base value."""
    v = base
    if builders and builders[1]:   # free/total shown on the Build list screens: more reliable than the home HUD
        hud = {**(hud or {}), "builders_free": builders[0], "builders_total": builders[1]}
    if hud:
        v, _ = apply_hud(v, hud, now)
    upd: dict = {"scouted_at": iso(now)}
    if th:
        upd["town_hall"] = th
    if seen:
        upd["buildings"] = list(seen)
    if busy_rows is not None:
        total = max((hud or {}).get("builders_total") or 0, len(v.builders), len(busy_rows))
        free = (hud or {}).get("builders_free")
        n_busy = len(busy_rows) if free is None else max(len(busy_rows), total - free)
        builders = []
        for i in range(1, total + 1):
            if i <= len(busy_rows):
                r = busy_rows[i - 1]
                builders.append({"id": i, "busy_until": iso(now + timedelta(hours=r["hours_left"])), "task": r["task"]})
            elif i <= n_busy:   # busy per the counter but its row wasn't read: assume a day
                builders.append({"id": i, "busy_until": iso(now + timedelta(days=1)), "task": "unknown"})
            else:
                builders.append({"id": i})
        upd["builders"] = builders
    if lab is not None:
        cur = lab.get("researching")
        upd["laboratory"] = {"busy_until": iso(now + timedelta(hours=cur["hours_left"])) if cur else None,
                             "task": cur["name"] if cur else None}
        upd["lab_options"] = [r for r in lab.get("rows", []) if r.get("name") and r.get("level")]
    if build_rows:
        upd["upgradable"] = [{k: r.get(k) for k in ("name", "level", "cost", "resource", "hours")} for r in build_rows]
    v = Village.model_validate({**v.model_dump(), **upd})
    st = builder_status(v, now)
    lb = lab_status(v, now)
    summary = {"town_hall": v.town_hall, "buildings": len(v.buildings), "resources": v.resources,
               "builders_total": len(st), "builders_free": sum(not b.busy for b in st),
               "lab_idle": lb.idle, "lab_task": lb.task, "upgradable": len(v.upgradable),
               "lab_options": len(v.lab_options), "scouted_at": v.scouted_at}
    return v, summary


def scout_lines(v: Village, summary: dict, now: datetime) -> list[str]:
    res = {r.resource: r for r in resource_status(v)}
    out = ["Village scouted and saved (Village Finder).",
           f"TH{v.town_hall}, {summary['buildings']} buildings read."]
    out.append("STORAGES  " + ", ".join(f"{LABEL[k]} {_fmt_amount(r.amount)}/{_fmt_amount(r.cap)} ({r.status})"
                                       for k, r in res.items()))
    out.append(f"BUILDERS  {summary['builders_free']}/{summary['builders_total']} free")
    lb = lab_status(v, now)
    out.append("LAB  idle now" if lb.idle else f"LAB  busy until {lb.free_at[5:16].replace('T', ' ')} ({lb.task})")
    out.append(f"UPGRADABLE  {summary['upgradable']} buildings in your Build list, {summary['lab_options']} Laboratory options")
    for r in v.upgradable[:8]:
        out.append(f"  {r['name']} -> {r.get('level')}  {_fmt_amount(r['cost']) if r.get('cost') else '?'} "
                   f"{LABEL.get(r.get('resource') or 'gold', '')}, {_fmt_hours(r['hours']) if r.get('hours') else '?'}")
    return out


# ---------- advice after a scout: war, loot, builders, lab -> what to start now ----------

def _until(t: datetime, now: datetime) -> str:
    h = (t - now).total_seconds() / 3600
    return f"in {_fmt_hours(h)}" if h >= 0 else f"{_fmt_hours(-h)} ago"


def war_lines(war: WarSchedule, now: datetime, known: bool = True) -> list[str]:
    """Is a war coming, when does preparation start, when do the attacks start and end."""
    if war.type == "none":
        return (["No war right now."] if known else
                ["War unknown: put your player tag in the setup screen so I can read your clan's war from the CoC API."])
    prep, battle, end = parse_time(war.prep_start), parse_time(war.battle_start), parse_time(war.battle_end)

    def d(t):
        return iso(t)[5:16].replace("T", " ") + " UTC"
    if now < prep:
        phase = f"{war.type} war coming: preparation starts {_until(prep, now)}."
    elif now < battle:
        phase = f"{war.type} war PREPARATION is on: attacks start {_until(battle, now)}."
    elif now < end:
        phase = f"{war.type} war ATTACKS are on now: they end {_until(end, now)}."
    else:
        phase = f"The last {war.type} war has ended."
    return [phase, f"Preparation {d(prep)}  ·  attacks {d(battle)}  ·  end {d(end)}"]


def advice(plan, now: datetime, war_known: bool = True) -> tuple[list[str], str]:
    """The decision after the scout, as overlay lines (headings in CAPS become cards) and a short spoken summary."""
    L: list[str] = ["WAR"] + war_lines(plan.war, now, war_known)
    res = {r.resource: r for r in plan.resources}
    L += ["", "YOU HAVE",
          "Loot  " + ", ".join(f"{LABEL[k]} {_fmt_amount(r.amount)}/{_fmt_amount(r.cap)} ({r.status})" for k, r in res.items()),
          f"Builders  {plan.free_builders}/{len(plan.builders)} free" + "".join(
              f"  ·  #{b.id} free {b.free_at[5:16].replace('T', ' ')}" for b in plan.builders if b.busy)]
    if plan.lab is not None:
        L.append("Lab  idle now" if plan.lab.idle else f"Lab  busy until {plan.lab.free_at[5:16].replace('T', ' ')} ({plan.lab.task})")
    lead = sorted(((w, c) for c, w in plan.weights.items() if c != "townhall"), reverse=True)
    names = {"defense": "defenses", "army": "army / troops", "hero": "heroes", "resource": "resource buildings"}
    L.append("Needs most  " + " > ".join(names.get(c, c) for _, c in lead))
    now_builder = [s for s in plan.sequence if s.slot == "builder" and s.affordable_now][:max(0, plan.free_builders)]
    now_lab = next((s for s in plan.sequence if s.slot == "lab" and s.affordable_now), None) if (plan.lab and plan.lab.idle) else None

    def row(s) -> str:
        what = f"BUILD {s.building}" if s.new_building else f"{s.building} {s.from_level}->{s.to_level}"
        return (f"{what}: {_fmt_amount(s.cost)} {LABEL[s.resource]}, {_fmt_hours(s.hours)}, ends "
                f"{s.end[5:16].replace('T', ' ')}. {s.war_note}")
    L += ["", "START NOW"]
    if not now_builder and now_lab is None:
        L.append("Nothing to start right now (no free builder or lab, or you can't afford it yet).")
    for s in now_builder:
        L.append(f"Builder {s.builder}: " + row(s))
    if now_lab is not None:
        L.append("Lab: " + row(now_lab))
    later = [s for s in plan.sequence if s not in now_builder and s is not now_lab][:5]
    if later:
        L += ["", "NEXT UP"] + [f"{s.order}. {'Lab ' if s.slot == 'lab' else ''}" + row(s) +
                               ("" if s.affordable_now else " (save up first)") for s in later]
    top = (now_builder or [None])[0] or now_lab
    if top is not None:
        L += ["", "WHY"] + [f"{top.building}: {r}" for r in top.reasons[:4]]
    for i in plan.issues:
        L.append(("⚠ " if i.severity == "warn" else "⛔ ") + i.message)
    # spoken summary: short, plain sentences, no symbols
    sp = []
    battle = parse_time(plan.war.battle_start) if plan.war.type != "none" else None
    sp.append(f"A {plan.war.type} war attack period starts {_until(battle, now)}." if battle and battle > now else
              "No war is coming." if war_known and plan.war.type == "none" else
              "War status is unknown." if not war_known else "")
    sp.append(f"{plan.free_builders} of {len(plan.builders)} builders are free"
              + (" and the laboratory is idle." if plan.lab and plan.lab.idle else "."))
    if now_builder:
        sp.append("Start " + " and ".join(f"{s.building} to level {s.to_level}" for s in now_builder) + " now.")
    if now_lab is not None:
        sp.append(f"Research {now_lab.building} to level {now_lab.to_level} in the laboratory.")
    if not now_builder and now_lab is None:
        sp.append("Nothing to start right now.")
    return L, " ".join(x for x in sp if x)
