"""Deployment script: which unit, how many, where (tile + screen position) and when (seconds after
your first drop). Built from a plan's army + this base's geometry (entry side, funnels, spell targets).
Works for every preloaded tactic and for any custom army (role-based)."""
from __future__ import annotations

import math

from app import gamedata
from app.analysis import landmark
from app.schemas import GRID, Analysis, BaseLayout, DeployStep, Point, Scenario

BREAKERS = {"Wall Breaker", "Super Wall Breaker"}
TANKS = {"Giant", "Golem", "P.E.K.K.A", "Lava Hound", "Ice Golem", "Yeti", "Super Yeti", "Electro Titan",
         "Root Rider", "Ice Hound", "Super Giant"}
FUNNEL = {"Baby Dragon", "Wizard", "Valkyrie", "Minion", "Barbarian", "Archer", "Super Barbarian", "Super Minion"}
SUPPORT = {"Healer", "Druid", "Apprentice Warden"}


def _out(p: Point, core: Point, d: float = 3.0) -> Point:
    """Push a point d tiles away from the core (troops must be dropped outside the base edge)."""
    vx, vy = p.x - core.x, p.y - core.y
    n = math.hypot(vx, vy) or 1.0
    return Point(x=round(min(max(p.x + vx / n * d, 0.5), GRID - 0.5), 1),
                 y=round(min(max(p.y + vy / n * d, 0.5), GRID - 0.5), 1))


def _split(n: int, k: int) -> list[int]:
    k = max(1, min(k, n))
    return [n // k + (1 if i < n % k else 0) for i in range(k)]


def build(sc: Scenario, a: Analysis) -> list[DeployStep]:
    core = a.core
    entry = sc.entry_point
    fl, fr = (_out(sc.funnel[0], core), _out(sc.funnel[1], core)) if len(sc.funnel) == 2 else (entry, entry)
    # Queen charge / Queen walk: a preset QC, or a tailored plan built around Queen + Healers
    qc = sc.id.startswith("qc_") or ("Archer Queen" in sc.heroes_required and "Healer" in sc.army)
    steps: list[DeployStep] = []

    edge = f"{sc.entry_side} edge"

    def add(t, kind, unit, count, p: Point, note):
        if count > 0:
            where = landmark(a, p) if kind != "spell" else ""
            if kind == "spell":
                note = note.split(" on ", 1)[-1] if " on " in note else note
                where = "on " + (note if note.startswith("the ") else landmark(a, p))
                note = ""
            else:
                where = f"on the {edge}, {where}"
            steps.append(DeployStep(t=t, kind=kind, unit=unit, count=count, x=p.x, y=p.y,
                                    note=(f"{where}. {note}" if note else where).strip(". ") ))

    nearest_ad = min((th for th in a.key_threats if th.type == "AirDefense"),
                     key=lambda th: (th.x - entry.x) ** 2 + (th.y - entry.y) ** 2, default=None)
    t_main = 45 if qc else 25
    for unit, n in sc.army.items():
        if unit in BREAKERS:
            add(0, "troop", unit, n, entry, "open the wall in front of the entry")
        elif unit == "Lava Hound" and nearest_ad:
            add(t_main - 10, "troop", unit, n, _out(Point(x=nearest_ad.x, y=nearest_ad.y), core, 6), "tank the nearest Air Defense")
        elif unit in TANKS:
            add(10, "troop", unit, n, entry, "tank in front, take the first hits")
        elif unit in FUNNEL:
            a1, a2 = _split(n, 2) if n > 1 else (n, 0)
            add(5, "troop", unit, a1, fl, "clear the left funnel")
            add(6, "troop", unit, a2, fr, "clear the right funnel")
        elif unit in SUPPORT:
            add(1 if qc and unit == "Healer" else t_main + 5, "troop", unit, n, entry,
                "behind the Queen" if qc and unit == "Healer" else "behind the main pack")
        else:  # main damage dealers: spread over three lanes between the funnels
            for lane, (cnt, p) in enumerate(zip(_split(n, 3), (fl, entry, fr))):
                add(t_main + lane, "troop", unit, cnt, p, "main push toward the core")
    hero_at = {"Archer Queen": (0 if qc else 60, entry if qc else fl),
               "Barbarian King": (t_main + 15, fr), "Grand Warden": (t_main + 8, entry),
               "Royal Champion": (t_main + 40, fr), "Minion Prince": (t_main + 20, fl)}
    for h in sc.heroes:
        t, p = hero_at.get(h, (t_main + 20, entry))
        add(t, "hero", h, 1, p, "Queen charge" if qc and h == "Archer Queen" else "support the push / clean up")
    if sc.siege:
        add(t_main + 10, "siege", sc.siege, 1, entry, "carry the Clan Castle troops into the core")
    used: dict[str, int] = {}
    for d in sc.spell_drops:
        if used.get(d.spell, 0) < sc.spells.get(d.spell, 0):
            used[d.spell] = used.get(d.spell, 0) + 1
            add(d.t, "spell", d.spell, 1, Point(x=d.x, y=d.y), d.why)
    for spell, n in sc.spells.items():  # spells without a planned target: keep for the core
        add(110, "spell", spell, n - used.get(spell, 0), core, "spare: use on the core / where troops stall")
    steps.sort(key=lambda s: (s.t, s.kind != "troop"))
    t0 = steps[0].t if steps else 0  # times are "seconds after your first drop": the first drop is at 0
    for s in steps:
        s.t -= t0
    return steps


# ---------- red zone: never suggest a drop inside the base ----------

RED_BORDER = 1.0   # the game forbids drops about a tile around every building
SAFETY = 1.5       # extra tiles for detection / screen-mapping error


def blocker_points(layout: BaseLayout) -> list[tuple[float, float]]:
    """Corners of every blocker's footprint grown by the red border. Old layouts without blockers use the defenses."""
    items = [(b.x, b.y, b.size) for b in layout.blockers] or \
            [(d.x, d.y, gamedata.footprint(d.type) or 3) for d in layout.defenses]
    pts = []
    for x, y, size in items:
        r = size / 2 + RED_BORDER
        pts += [(x - r, y - r), (x - r, y + r), (x + r, y - r), (x + r, y + r)]
    return pts


def _hull(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    pts = sorted(set(pts))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, hi = [], []
    for p in pts:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    for p in reversed(pts):
        while len(hi) >= 2 and cross(hi[-2], hi[-1], p) <= 0:
            hi.pop()
        hi.append(p)
    return lo[:-1] + hi[:-1]  # counter-clockwise


def _signed_dist(hull: list[tuple[float, float]], x: float, y: float) -> float:
    """Distance from the hull edge: positive outside, negative inside."""
    inside, best = True, float("inf")
    for i in range(len(hull)):
        (ax, ay), (bx, by) = hull[i], hull[(i + 1) % len(hull)]
        if (bx - ax) * (y - ay) - (by - ay) * (x - ax) < 0:
            inside = False
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / ((dx * dx + dy * dy) or 1)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return -best if inside else best


def make_safe(steps: list[DeployStep], layout: BaseLayout, core: Point) -> list[DeployStep]:
    """Slide every troop/hero/siege drop straight away from the core until it is clear of the base's red zone
    (all buildings + outer wall, plus a safety margin). Spells are cast inside the base, so they are left alone."""
    hull = _hull(blocker_points(layout))
    if len(hull) < 3:
        return steps
    cx, cy = (sum(p[0] for p in hull) / len(hull), sum(p[1] for p in hull) / len(hull))
    if _signed_dist(hull, core.x, core.y) > 0:  # odd core: use the base's middle instead
        core = Point(x=cx, y=cy)
    out = []
    for s in steps:
        if s.kind == "spell" or _signed_dist(hull, s.x, s.y) >= SAFETY:
            out.append(s)
            continue
        vx, vy = s.x - core.x, s.y - core.y
        n = math.hypot(vx, vy)
        if n < 0.1:  # drop on the core itself: head away from the base's middle, or to the top corner
            vx, vy = s.x - cx, s.y - cy
            n = math.hypot(vx, vy)
            if n < 0.1:
                vx, vy, n = -1.0, -1.0, math.sqrt(2)
        vx, vy = vx / n, vy / n
        x, y = s.x, s.y
        for _ in range(200):
            nx, ny = min(max(x + vx * 0.25, 0.5), GRID - 0.5), min(max(y + vy * 0.25, 0.5), GRID - 0.5)
            if (nx, ny) == (x, y) or _signed_dist(hull, nx, ny) >= SAFETY:
                x, y = nx, ny
                break
            x, y = nx, ny
        out.append(s.model_copy(update={"x": round(x, 1), "y": round(y, 1)}))
    return out


def with_screen(steps: list[DeployStep], layout: BaseLayout) -> list[dict]:
    """Add screen positions (fractions 0-1 of the screenshot) using the scouting calibration."""
    cal = layout.calibration
    out = []
    for s in steps:
        d = s.model_dump()
        if cal:
            px, py = cal.to_image(s.x, s.y)
            d["u"], d["v"] = round(min(max(px / cal.image_w, 0), 1), 4), round(min(max(py / cal.image_h, 0), 1), 4)
        else:
            d["u"] = d["v"] = None
        out.append(d)
    return out


# ---------- what did the player bring? ----------

def housing_of(units: dict[str, int]) -> int:
    t = gamedata.troops()
    return sum(t.get(n, {}).get("housing", 0) * c for n, c in units.items())


def match_scenario(brought: dict[str, int], scenarios: list[dict]) -> tuple[dict | None, float]:
    """Best saved plan for the troops actually brought: share of that plan's army housing you have."""
    best, score = None, 0.0
    for s in scenarios:
        need = housing_of(s["army"]) or 1
        have = sum(min(brought.get(u, 0), c) * gamedata.troops().get(u, {}).get("housing", 0) for u, c in s["army"].items())
        if have / need > score:
            best, score = s, have / need
    return best, round(score, 2)


def classify(units: list[dict]) -> dict[str, dict]:
    """Split a raw troop-bar reading into troops / spells / heroes / siege with canonical names."""
    troops, spells, heroes, sieges = gamedata.troops(), gamedata.spells(), set(gamedata.heroes()), set(gamedata.sieges())
    canon = {n.lower(): n for n in [*troops, *spells, *heroes, *sieges]}
    canon.update({n.lower().replace(" spell", ""): n for n in spells})
    out = {"troops": {}, "spells": {}, "heroes": [], "siege": None}
    for u in units:
        if not isinstance(u, dict):
            continue
        name = canon.get(str(u.get("name", "")).strip().lower())
        cnt = u.get("count") if isinstance(u.get("count"), int) and u["count"] > 0 else 1
        if not name:
            continue
        if name in heroes:
            out["heroes"].append(name)
        elif name in sieges:
            out["siege"] = name
        elif name in spells:
            out["spells"][name] = out["spells"].get(name, 0) + cnt
        else:
            out["troops"][name] = out["troops"].get(name, 0) + cnt
    return out


def army_bar_prompt() -> str:
    names = sorted([*gamedata.troops(), *gamedata.spells(), *gamedata.heroes(), *gamedata.sieges()])
    return ("This is the bottom of a Clash of Clans ATTACK screen: the bar of troops, heroes, siege machine and "
            "spells the player brought, each card with a 'x12'-style count (heroes and siege have no count).\n"
            f"Use only these names: {', '.join(names)}.\n"
            "Return JSON only: {\"units\": [{\"name\": str, \"count\": int}]}")
