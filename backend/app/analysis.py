"""Deterministic base analysis: damage maps, threat totals, per-side weakness, key targets."""
from __future__ import annotations

import math

from app import gamedata
from app.schemas import GRID, SIDES, Analysis, BaseLayout, DefenseIntel, Point, Threat

# air_share = air-only dps / (air-only + ground-only dps). A typical maxed base sits near this value;
# above it the base is anti-air heavy, below it anti-ground heavy.
AIR_BIAS_REF = 0.66


def _defense_dps(info: dict, th: int, level: int | None = None, btype: str | None = None) -> float:
    """Damage at the building's real level if we know it, else at the level typical for this Town Hall."""
    if th < info.get("armed_from_th", 0):
        return 0.0
    mx = info.get("max_level")
    if not level and btype:
        level = gamedata.typical_level(btype, th)
    if level and mx:
        return info["dps"] * (0.35 + 0.65 * min(1.0, level / mx))
    return info["dps"] * gamedata.th_factor(th)


def side_of(x: float, y: float, core: Point, core_radius: float = 4.5) -> str:
    """Which side of the base a tile is on, seen from the core (isometric: low x = top-left, low y = top-right)."""
    dx, dy = x - core.x, y - core.y
    if math.hypot(dx, dy) <= core_radius:
        return "core"
    if abs(dx) >= abs(dy):
        return "top-left" if dx < 0 else "bottom-right"
    return "top-right" if dy < 0 else "bottom-left"


def analyze(layout: BaseLayout) -> Analysis:
    th = layout.town_hall
    table = gamedata.defenses()
    air = [[0.0] * GRID for _ in range(GRID)]
    ground = [[0.0] * GRID for _ in range(GRID)]
    air_total = ground_total = 0.0
    air_only = ground_only = 0.0  # defenses that hit only one kind: these decide air-vs-ground
    counts: dict[str, int] = {}
    strength: dict[str, float] = {}  # count weighted by level (a level-5 Inferno counts less than a maxed one)
    threats: list[Threat] = []
    unknown: set[str] = set()

    for d in layout.defenses:
        counts[d.type] = counts.get(d.type, 0) + 1
        info = table.get(d.type)
        if info is None:
            if d.type not in gamedata._load("gamedata/defenses.json")["other_footprints"]:
                unknown.add(d.type)
            continue
        dps = _defense_dps(info, th, d.level, d.type)
        full = info["dps"] or 1
        strength[d.type] = strength.get(d.type, 0) + (dps / full if info["dps"] else 1.0)
        rmin, rmax = info["range"]
        hits_air = info["targets"] in ("air", "both")
        hits_ground = info["targets"] in ("ground", "both")
        air_total += dps if hits_air else 0
        ground_total += dps if hits_ground else 0
        air_only += dps if info["targets"] == "air" else 0
        ground_only += dps if info["targets"] == "ground" else 0
        if info.get("key"):
            threats.append(Threat(type=d.type, x=d.x, y=d.y, targets=info["targets"], level=d.level,
                                  range_min=rmin, range_max=rmax, dps=round(dps, 1)))
        if dps == 0:
            continue
        lo_i, hi_i = max(0, int(d.x - rmax)), min(GRID, int(d.x + rmax) + 1)
        lo_j, hi_j = max(0, int(d.y - rmax)), min(GRID, int(d.y + rmax) + 1)
        for i in range(lo_i, hi_i):
            for j in range(lo_j, hi_j):
                dist = math.hypot(i + 0.5 - d.x, j + 0.5 - d.y)
                if rmin <= dist <= rmax:
                    if hits_air:
                        air[i][j] += dps
                    if hits_ground:
                        ground[i][j] += dps

    pts = layout.defenses or []
    xs = [d.x for d in pts] or [GRID / 2]
    ys = [d.y for d in pts] or [GRID / 2]
    minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
    w, h = max(maxx - minx, 1), max(maxy - miny, 1)

    def band(side: str) -> list[tuple[int, int]]:
        tiles = []
        for i in range(int(minx), int(maxx) + 1):
            for j in range(int(miny), int(maxy) + 1):
                if (side == "top-left" and i <= minx + w / 3) or \
                   (side == "top-right" and j <= miny + h / 3) or \
                   (side == "bottom-right" and i >= maxx - w / 3) or \
                   (side == "bottom-left" and j >= maxy - h / 3):
                    tiles.append((min(i, GRID - 1), min(j, GRID - 1)))
        return tiles

    sides = {}
    for s in SIDES:
        tiles = band(s) or [(GRID // 2, GRID // 2)]
        sides[s] = {"air": round(sum(air[i][j] for i, j in tiles) / len(tiles), 1),
                    "ground": round(sum(ground[i][j] for i, j in tiles) / len(tiles), 1)}
    weakest = {k: min(SIDES, key=lambda s: sides[s][k]) for k in ("air", "ground")}

    inside = [(i, j) for i in range(int(minx), min(GRID, int(maxx) + 1))
              for j in range(int(miny), min(GRID, int(maxy) + 1))] or [(GRID // 2, GRID // 2)]
    th_b = next((d for d in pts if d.type == "TownHall"), None)
    core = Point(x=th_b.x, y=th_b.y) if th_b else Point(x=sum(xs) / len(xs), y=sum(ys) / len(ys))
    cc_b = next((d for d in pts if d.type == "ClanCastle"), None)
    cc = Point(x=cc_b.x, y=cc_b.y) if cc_b else None
    cc_central = bool(cc and math.hypot(cc.x - core.x, cc.y - core.y) < max(w, h) / 4)

    features = base_features(layout, strength, core)

    intel = []
    for idx, d in enumerate(pts):
        info = table.get(d.type)
        if info is None:
            continue
        rmin, rmax = info["range"]
        lvl, src = d.level, "read" if d.level else "unknown"
        if not lvl and (est := gamedata.typical_level(d.type, th)):
            lvl, src = est, "estimated"
        intel.append(DefenseIntel(
            i=idx, type=d.type, level=lvl, level_source=src, max_level=gamedata.max_level_at(d.type, th),
            x=d.x, y=d.y, side=side_of(d.x, d.y, core), targets=info["targets"], range_min=rmin, range_max=rmax,
            dps=round(_defense_dps(info, th, d.level, d.type), 1), splash=bool(info.get("splash")),
            anti_tank=bool(info.get("anti_tank")), pushback=bool(info.get("pushback")),
            covers_core=rmin <= math.hypot(d.x - core.x, d.y - core.y) <= rmax))

    return Analysis(
        features=features,
        defenses=intel,
        landmarks=[{"type": d.type, "level": d.level, "x": d.x, "y": d.y} for d in layout.defenses],
        town_hall=th,
        air_total=round(air_total, 1),
        ground_total=round(ground_total, 1),
        air_share=round(air_only / (air_only + ground_only), 3) if air_only + ground_only else AIR_BIAS_REF,
        counts=counts,
        strength={k: round(v, 2) for k, v in strength.items()},
        sides=sides,
        weakest_side=weakest,
        key_threats=threats,
        core=core,
        cc=cc,
        cc_central=cc_central,
        extents=[minx, miny, maxx, maxy],
        mean_air=round(sum(air[i][j] for i, j in inside) / len(inside), 1),
        mean_ground=round(sum(ground[i][j] for i, j in inside) / len(inside), 1),
        air_grid=[[round(v, 1) for v in row] for row in air],
        ground_grid=[[round(v, 1) for v in row] for row in ground],
        unknown_types=sorted(unknown),
    )


SPOKEN = {"AirDefense": "Air Defense", "InfernoTower": "Inferno Tower", "EagleArtillery": "Eagle Artillery",
          "XBow": "X-Bow", "ClanCastle": "Clan Castle", "TownHall": "Town Hall", "WizardTower": "Wizard Tower",
          "BombTower": "Bomb Tower", "ArcherTower": "Archer Tower", "HiddenTesla": "Hidden Tesla", "AirSweeper": "Air Sweeper",
          "Scattershot": "Scattershot", "Monolith": "Monolith", "Mortar": "Mortar", "Cannon": "Cannon",
          "GoldStorage": "Gold Storage", "ElixirStorage": "Elixir Storage", "DarkElixirStorage": "Dark Elixir Storage",
          "BuilderHut": "Builder Hut", "MultiArcherTower": "Multi-Archer Tower", "RicochetCannon": "Ricochet Cannon"}


def spoken(b: dict) -> str:
    name = SPOKEN.get(b["type"], b["type"])
    return f"{name} (lvl {b['level']})" if b.get("level") else name


def landmark(a: Analysis, p: Point, kinds: tuple[str, ...] | None = None) -> str:
    """Words for a spot on the map: the closest recognisable building, e.g. 'beside the Inferno Tower (lvl 8)'."""
    best, dist = None, 1e9
    for b in a.landmarks:
        if kinds and b["type"] not in kinds:
            continue
        d = math.hypot(b["x"] - p.x, b["y"] - p.y)
        if d < dist:
            best, dist = b, d
    if best is None:
        return "the base edge"
    how = "right beside" if dist < 4 else f"about {round(dist)} tiles from"
    return f"{how} the {spoken(best)}"


def _clamp(v: float) -> float:
    return round(max(-1.0, min(1.0, v)), 2)


def base_features(layout: BaseLayout, strength: dict[str, float], core: Point) -> dict[str, float]:
    """Shape of THIS base, each roughly in [-1, 1] (0 = typical). Tactics react to these differently
    (data/tactics/tactics.json "likes"): smash attacks love compact cores, hogs hate ground splash, etc."""
    table = gamedata.defenses()
    defs = [d for d in layout.defenses if d.type in table and d.type not in ("TownHall", "ClanCastle")]
    spread = (sum(math.hypot(d.x - core.x, d.y - core.y) for d in defs) / len(defs) / 15) if defs else 0.75
    s = lambda t: strength.get(t, 0.0)  # noqa: E731
    ads = [d for d in layout.defenses if d.type == "AirDefense"]
    pairs = [math.hypot(a.x - b.x, a.y - b.y) for i, a in enumerate(ads) for b in ads[i + 1:]]
    # how tightly buildings are packed: the average number of other buildings within chain-lightning reach (4.5 tiles).
    # Only meaningful when most of the base was read (a partial reading would look sparse), else 0 = unknown.
    cluster = 0.0
    if len(layout.defenses) >= 40:
        near = [sum(1 for o in layout.defenses if o is not d and math.hypot(d.x - o.x, d.y - o.y) <= 4.5)
                for d in layout.defenses]
        cluster = _clamp((sum(near) / len(near) - 1.5) / 1.5)   # ~1.5 neighbours = typical, 3+ = tightly packed
    return {
        "cluster": cluster,
        "compact": _clamp((0.75 - spread) / 0.25),
        "splash_ground": _clamp((s("BombTower") + 0.5 * s("WizardTower") + 0.3 * s("Mortar") - 4) / 3),
        "splash_air": _clamp((0.5 * s("WizardTower") + s("Scattershot") + 0.7 * s("AirSweeper") - 3.5) / 2.5),
        "ad_spread": _clamp((sum(pairs) / len(pairs) - 15) / 7) if pairs else 0.0,
    }


def entry_geometry(a: Analysis, side: str) -> tuple[Point, list[Point]]:
    """Deploy point just outside the chosen side, plus the two funnel corners on that side."""
    minx, miny, maxx, maxy = a.extents
    mx, my = (minx + maxx) / 2, (miny + maxy) / 2
    w, h = maxx - minx, maxy - miny

    def c(v: float) -> float:
        return round(min(max(v, 0.0), float(GRID)), 1)

    if side == "top-left":
        e, f = (minx - 3, my), [(minx, miny + 0.15 * h), (minx, maxy - 0.15 * h)]
    elif side == "top-right":
        e, f = (mx, miny - 3), [(minx + 0.15 * w, miny), (maxx - 0.15 * w, miny)]
    elif side == "bottom-right":
        e, f = (maxx + 3, my), [(maxx, miny + 0.15 * h), (maxx, maxy - 0.15 * h)]
    else:
        e, f = (mx, maxy + 3), [(minx + 0.15 * w, maxy), (maxx - 0.15 * w, maxy)]
    return Point(x=c(e[0]), y=c(e[1])), [Point(x=c(p[0]), y=c(p[1])) for p in f]


def path_exposure(a: Analysis, start: Point, end: Point, kind: str, steps: int = 24) -> tuple[float, Point]:
    """Highest dps on the straight walk from start to end, and where it happens."""
    grid = a.air_grid if kind == "air" else a.ground_grid
    best, where = 0.0, start
    for k in range(steps + 1):
        x = start.x + (end.x - start.x) * k / steps
        y = start.y + (end.y - start.y) * k / steps
        i, j = min(GRID - 1, max(0, int(x))), min(GRID - 1, max(0, int(y)))
        if grid[i][j] > best:
            best, where = grid[i][j], Point(x=round(x, 1), y=round(y, 1))
    return best, where
