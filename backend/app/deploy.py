"""Deployment script: which unit, how many, where (tile + screen position) and when (seconds after
your first drop). Built from a plan's army + this base's geometry (entry side, funnels, spell targets).
Works for every preloaded tactic and for any custom army (role-based)."""
from __future__ import annotations

import math
import re

from app import gamedata
from app.analysis import landmark
from app.schemas import GRID, Analysis, BaseLayout, DeployStep, Point, Scenario

BREAKERS = {"Wall Breaker", "Super Wall Breaker"}
TANKS = {"Giant", "Golem", "P.E.K.K.A", "Lava Hound", "Ice Golem", "Yeti", "Super Yeti", "Electro Titan",
         "Root Rider", "Ice Hound", "Super Giant"}
FUNNEL = {"Baby Dragon", "Wizard", "Valkyrie", "Minion", "Barbarian", "Archer", "Super Barbarian", "Super Minion"}
SUPPORT = {"Healer", "Druid", "Apprentice Warden"}


# straight out of each side of the 44x44 grid (x grows toward the bottom-right side, y toward the bottom-left)
SIDE_OUT = {"top-left": (-1.0, 0.0), "bottom-right": (1.0, 0.0), "top-right": (0.0, -1.0), "bottom-left": (0.0, 1.0)}


def _out(p: Point, core: Point, d: float = 3.0, side: str | None = None) -> Point:
    """Push a point d tiles out of the base (troops must be dropped outside the base edge): straight out of the
    attacked side when known. 'Away from the core' slides points into a grid corner when the core is off-centre."""
    vx, vy = SIDE_OUT.get(side or "", (p.x - core.x, p.y - core.y))
    n = math.hypot(vx, vy) or 1.0
    return Point(x=round(min(max(p.x + vx / n * d, 0.5), GRID - 0.5), 1),
                 y=round(min(max(p.y + vy / n * d, 0.5), GRID - 0.5), 1))


def _split(n: int, k: int) -> list[int]:
    k = max(1, min(k, n))
    return [n // k + (1 if i < n % k else 0) for i in range(k)]


SECONDS_PER_TILE = 0.8   # rough pace of a pack through a base (walking + fighting on the way)
# when to cast, relative to the moment the pack reaches the spot: Rage/Haste just ahead of it, Freeze/Heal as it
# arrives, Poison once the Clan Castle troops are out
SPELL_LEAD = {"Rage Spell": -2, "Haste Spell": -2, "Freeze Spell": 0, "Healing Spell": 0, "Invisibility Spell": 0,
              "Poison Spell": 4, "Overgrowth Spell": -3, "Recall Spell": 2}


def spell_time(spell: str, planned: int, entry: Point | list[Point], target: Point, pack_t: int,
               keep_planned: bool = False) -> int:
    """A spell cast before the troops get there is wasted, and one cast long after is too late: time it to the
    pack's arrival at the target (from the closest drop lane). Spells meant to go first (Earthquake, Lightning,
    Jump...) keep their planned time; keep_planned = never earlier than planned (Queen charge: she sets the pace)."""
    if spell not in SPELL_LEAD:
        return planned
    starts = entry if isinstance(entry, list) else [entry]
    dist = min(math.hypot(target.x - s.x, target.y - s.y) for s in starts)
    t = round(pack_t + 3 + dist * SECONDS_PER_TILE + SPELL_LEAD[spell])
    return max(planned, t) if keep_planned else max(t, 0)


def fit_to_brought(steps: list[DeployStep], brought: dict) -> tuple[list[DeployStep], list[str]]:
    """Match the script to the troop bar: drop heroes left at home, use the siege machine actually brought,
    add any brought hero the plan did not use."""
    notes: list[str] = []
    heroes = list(brought.get("heroes") or [])
    out = list(steps)
    if heroes:
        gone = sorted({s.unit for s in out if s.kind == "hero" and s.unit not in heroes})
        out = [s for s in out if not (s.kind == "hero" and s.unit not in heroes)]
        planned = {s.unit for s in out if s.kind == "hero"}
        anchor = next((s for s in out if s.kind == "hero"), None) or next((s for s in out if s.kind != "spell"), None)
        last = max((s.t for s in out if s.kind == "hero"), default=anchor.t if anchor else 0)
        extra = [h for h in heroes if h not in planned]
        for i, h in enumerate(extra):
            if anchor:
                out.append(anchor.model_copy(update={"unit": h, "kind": "hero", "count": 1, "t": last + 5 * (i + 1),
                                                     "note": anchor.note.split(". ")[0] + ". support the push / clean up"}))
        if gone:
            notes.append("Not on your troop bar, skipped: " + ", ".join(gone) + ".")
        if extra:
            notes.append("Also brought: " + ", ".join(extra) + " (added as support).")
    siege = brought.get("siege")
    if siege:
        for i, s in enumerate(out):
            if s.kind == "siege" and s.unit != siege:
                notes.append(f"Using your {siege} instead of the planned {s.unit}.")
                out[i] = s.model_copy(update={"unit": siege})
    out.sort(key=lambda s: (s.t, s.kind != "troop"))
    return out, notes


FREEZE_FIRST = ("InfernoTower", "Scattershot", "EagleArtillery", "Monolith", "XBow")


def _spare_targets(spell: str, a: Analysis, sc: Scenario, entry: Point, taken: list[Point]) -> list[tuple[Point, str]]:
    """Targets for spells the plan brought but did not aim: Freezes on the next dangerous defenses on the way in
    (closest to the entry first), Poison on the Clan Castle, Heal/Rage/Haste on the pack's path to the core."""
    from app.analysis import spoken

    def free(p: Point) -> bool:
        return all(math.hypot(p.x - q.x, p.y - q.y) > 3 for q in taken)
    out: list[tuple[Point, str]] = []
    if spell == "Freeze Spell":
        kinds = FREEZE_FIRST + (("AirDefense",) if sc.path == "air" else ())
        threats = sorted((t for t in a.key_threats if t.type in kinds),
                         key=lambda t: math.hypot(t.x - entry.x, t.y - entry.y))
        for t in threats:
            p = Point(x=t.x, y=t.y)
            if free(p):
                out.append((p, f"the {spoken({'type': t.type, 'level': t.level})}"))
                taken = taken + [p]
    elif spell == "Poison Spell" and a.cc and free(a.cc):
        out.append((a.cc, "the Clan Castle (its troops come out there)"))
    elif spell in ("Healing Spell", "Rage Spell", "Haste Spell"):
        for f in (0.45, 0.75):  # along the walk from the entry to the core
            p = Point(x=round(entry.x + (a.core.x - entry.x) * f, 1), y=round(entry.y + (a.core.y - entry.y) * f, 1))
            if free(p):
                out.append((p, landmark(a, p) + " (on the pack's path)"))
    return out


def build(sc: Scenario, a: Analysis) -> list[DeployStep]:
    core = a.core
    entry = sc.entry_point
    side = sc.entry_side
    fl, fr = ((_out(sc.funnel[0], core, side=side), _out(sc.funnel[1], core, side=side)) if len(sc.funnel) == 2
              else (entry, entry))
    # Queen charge / Queen walk: a preset QC, or a tailored plan built around Queen + Healers
    qc = sc.id.startswith("qc_") or ("Archer Queen" in sc.heroes_required and "Healer" in sc.army)
    steps: list[DeployStep] = []

    edge = f"{sc.entry_side} edge"

    def add(t, kind, unit, count, p: Point, note):
        if count > 0:
            if kind == "spell":
                if note.startswith("spare:"):
                    where = "on the core (or where troops stall)"
                    note = "spare"
                else:
                    target = note.split(" on ", 1)[-1].strip() if " on " in note else note.strip()
                    if target.startswith(("right beside", "about ")):
                        where = target
                    elif target.startswith("the "):
                        where = "on " + target
                    else:
                        lm = landmark(a, p)
                        where = f"on {lm}" if lm == "the base edge" else lm
                    note = ""
            else:
                where = f"on the {edge}, {landmark(a, p)}"
            steps.append(DeployStep(t=t, kind=kind, unit=unit, count=count, x=round(p.x, 1), y=round(p.y, 1),
                                    note=(f"{where}. {note}" if note else where).strip(". ")))

    nearest_ad = min((th for th in a.key_threats if th.type == "AirDefense"),
                     key=lambda th: (th.x - entry.x) ** 2 + (th.y - entry.y) ** 2, default=None)
    t_main = 45 if qc else 25
    for unit, n in sc.army.items():
        if unit in BREAKERS:
            add(0, "troop", unit, n, entry, "open the wall in front of the entry")
        elif unit == "Lava Hound" and nearest_ad:
            add(t_main - 10, "troop", unit, n, _out(Point(x=nearest_ad.x, y=nearest_ad.y), core, 6, side),
                "tank the nearest Air Defense")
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
    aimed: dict[str, list[Point]] = {}
    pack_t = 0 if qc else t_main
    for d in sc.spell_drops:
        if used.get(d.spell, 0) < sc.spells.get(d.spell, 0):
            used[d.spell] = used.get(d.spell, 0) + 1
            aimed.setdefault(d.spell, []).append(Point(x=d.x, y=d.y))
            add(spell_time(d.spell, d.t, [fl, entry, fr], Point(x=d.x, y=d.y), pack_t, keep_planned=qc),
                "spell", d.spell, 1, Point(x=d.x, y=d.y), d.why)
    for spell, n in sc.spells.items():  # spells without a planned target: give them one on the attack path
        left = n - used.get(spell, 0)
        for p, why in _spare_targets(spell, a, sc, entry, aimed.get(spell, []))[:max(left, 0)]:
            add(spell_time(spell, 0, [fl, entry, fr], p, pack_t), "spell", spell, 1, p, why)
            left -= 1
        add(110, "spell", spell, left, core, "spare: use on the core / where troops stall")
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


def make_safe(steps: list[DeployStep], layout: BaseLayout, core: Point, side: str | None = None) -> list[DeployStep]:
    """Slide every troop/hero/siege drop out of the attacked side (or away from the core) until it is clear of the
    base's red zone (all buildings + outer wall, plus a safety margin). Spells are cast inside the base: left alone."""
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
        vx, vy = SIDE_OUT.get(side or "", (s.x - core.x, s.y - core.y))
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
    """Add screen positions (fractions 0-1 of the screenshot) and ClashKing asset metadata."""
    cal = layout.calibration
    out = []
    for s in steps:
        d = s.model_dump()
        asset = unit_asset(s.unit, s.kind)
        d["unit"] = asset["name"]
        d["slug"] = asset["slug"]
        d["image_url"] = asset["image_url"]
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


def sync_brought(sc: Scenario, brought: dict) -> Scenario:
    """Align a matched scouted plan with the exact siege, spells, heroes and troops actually brought."""
    updates: dict = {}
    if brought.get("troops"):
        updates["army"] = dict(brought["troops"])
    if brought.get("spells"):
        spells = dict(brought["spells"])
        updates["spells"] = spells
        used: dict[str, int] = {}
        drops = []
        for d in sc.spell_drops:
            if used.get(d.spell, 0) < spells.get(d.spell, 0):
                used[d.spell] = used.get(d.spell, 0) + 1
                drops.append(d)
        updates["spell_drops"] = drops
    if "heroes" in brought and brought["heroes"]:
        updates["heroes"] = list(brought["heroes"])
    if "siege" in brought:
        updates["siege"] = brought["siege"]
    return sc.model_copy(update=updates) if updates else sc


def match_scenario(brought: dict[str, int], scenarios: list[dict]) -> tuple[dict | None, float]:
    """Best saved plan for the troops actually brought: share of that plan's army housing you have."""
    best, score = None, 0.0
    for s in scenarios:
        need = housing_of(s["army"]) or 1
        have = sum(min(brought.get(u, 0), c) * gamedata.troops().get(u, {}).get("housing", 0) for u, c in s["army"].items())
        if have / need > score:
            best, score = s, have / need
    return best, round(score, 2)


_UNIT_ALIASES = {
    "heal": "Healing Spell",
    "healspell": "Healing Spell",
    "zap": "Lightning Spell",
    "lightning": "Lightning Spell",
    "quake": "Earthquake Spell",
    "quakespell": "Earthquake Spell",
    "invis": "Invisibility Spell",
    "superwb": "Super Wall Breaker",
    "swb": "Super Wall Breaker",
    "wb": "Wall Breaker",
    "babydrag": "Baby Dragon",
    "bdrag": "Baby Dragon",
    "edrag": "Electro Dragon",
    "cocoloon": "Balloon",
    "loon": "Balloon",
    "sneakygob": "Sneaky Goblin",
    "sgob": "Sneaky Goblin",
    "hog": "Hog Rider",
    "hogs": "Hog Rider",
    "queen": "Archer Queen",
    "aq": "Archer Queen",
    "king": "Barbarian King",
    "bk": "Barbarian King",
    "warden": "Grand Warden",
    "gw": "Grand Warden",
    "rc": "Royal Champion",
    "champ": "Royal Champion",
    "mp": "Minion Prince",
    "log": "Log Launcher",
    "ll": "Log Launcher",
    "sb": "Siege Barracks",
}


def _unit_canon_map() -> dict[str, str]:
    troops, spells, heroes, sieges = gamedata.troops(), gamedata.spells(), gamedata.heroes(), gamedata.sieges()
    canon: dict[str, str] = {}

    def add(alias: str, target: str) -> None:
        k = re.sub(r"[^a-z0-9]", "", alias.lower())
        if k:
            canon[k] = target

    for n in [*troops, *spells, *heroes, *sieges]:
        add(n, n)
        add(n + "s", n)
        if n.endswith("y"):
            add(n[:-1] + "ies", n)
        elif n.endswith(("ch", "sh", "s", "x")):
            add(n + "es", n)
    for s in spells:
        add(s.replace(" Spell", ""), s)
        add(s.replace(" Spell", "") + "s", s)
    for k, target in _UNIT_ALIASES.items():
        add(k, target)
    return canon


def normalize_unit_name(raw: str) -> str | None:
    """Resolve noisy backend/vision strings ('hog_rider', 'Hog Riders (lvl 13)', 'freeze') to canonical name."""
    if not raw:
        return None
    cleaned = re.sub(r"\((?:lvl|level|lv)\s*\d+\)", "", str(raw), flags=re.IGNORECASE)
    cleaned = re.sub(r"\b(?:lvl|level|lv)\.?\s*\d+\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[_\-]+", " ", cleaned).strip()
    if not cleaned:
        return None
    canon = _unit_canon_map()
    key = re.sub(r"[^a-z0-9]", "", cleaned.lower())
    if key in canon:
        return canon[key]
    if key.endswith("s") and key[:-1] in canon:
        return canon[key[:-1]]
    return None


def split_unit_text(raw: str, default_count: int = 1) -> list[tuple[str, int]]:
    """Split noisy unit strings like '38x Hog Rider, 9x Wizard' or 'Rage / Heal' into [(canonical, count)]."""
    if not raw:
        return []
    parts = [p.strip() for p in re.split(r"[,+/;|\n]+", str(raw)) if p.strip()]
    out: list[tuple[str, int]] = []
    for part in parts:
        cnt = default_count if default_count > 0 else 1
        text = part
        m_lead = re.match(r"^(\d+)\s*[x×*]?\s+(.+)$", text, flags=re.IGNORECASE)
        if m_lead:
            cnt = max(1, int(m_lead.group(1)))
            text = m_lead.group(2).strip()
        else:
            m_x = re.match(r"^[x×]\s*(\d+)\s+(.+)$", text, flags=re.IGNORECASE)
            if m_x:
                cnt = max(1, int(m_x.group(1)))
                text = m_x.group(2).strip()
            else:
                m_trail = re.match(r"^(.+?)\s+[x×*]?(\d+)$", text, flags=re.IGNORECASE)
                if m_trail and not re.search(r"\b(?:lvl|level|lv)$", m_trail.group(1), flags=re.IGNORECASE):
                    cnt = max(1, int(m_trail.group(2)))
                    text = m_trail.group(1).strip()
        name = normalize_unit_name(text)
        if name:
            out.append((name, cnt))
    return out


def clashking_slug(name: str) -> str:
    """ClashKing standardized asset slug rule."""
    return (
        name.lower()
        .replace(" ", "_")
        .replace(".", "")
        .replace("?", "")
        .replace("\\q", "")
        .replace("’", "")
        .replace("'", "")
        .strip()
    )


def unit_kind(name: str) -> str:
    canon = normalize_unit_name(name) or name
    if canon in gamedata.spells():
        return "spell"
    if canon in set(gamedata.heroes()):
        return "hero"
    if canon in set(gamedata.sieges()):
        return "siege"
    return "troop"


def unit_asset(name: str, kind: str | None = None) -> dict:
    """Return canonical name, kind, ClashKing slug, and full image_url for a unit."""
    canon = normalize_unit_name(name) or str(name).strip()
    resolved_kind = kind or unit_kind(canon)
    slug = clashking_slug(canon)
    if resolved_kind == "spell":
        if not slug.endswith("_spell"):
            slug = f"{slug}_spell"
        url = f"https://assets.clashk.ing/spells/{slug}.webp"
    elif resolved_kind == "hero":
        url = f"https://assets.clashk.ing/heroes/{slug}/icon.webp"
    else:
        url = f"https://assets.clashk.ing/troops/{slug}/icon.webp"
    return {"name": canon, "kind": resolved_kind, "slug": slug, "image_url": url}


def format_army_for_overlay(troops: dict[str, int] | None, spells: dict[str, int] | None,
                            heroes: list[str] | None, siege: str | None) -> dict:
    """Split and format army sections into clean frontend-ready unit cards with ClashKing URLs."""
    def pack(items: dict[str, int] | None, kind: str) -> list[dict]:
        rows = []
        for raw_name, count in (items or {}).items():
            if not count or count <= 0:
                continue
            info = unit_asset(raw_name, kind)
            rows.append({**info, "count": int(count), "label": f"x{int(count)}"})
        return rows

    hero_rows = []
    for h in heroes or []:
        if h:
            info = unit_asset(h, "hero")
            hero_rows.append({**info, "count": 1, "label": "Hero"})

    siege_rows = []
    if siege:
        info = unit_asset(siege, "siege")
        siege_rows.append({**info, "count": 1, "label": "x1"})

    return {
        "troops": pack(troops, "troop"),
        "spells": pack(spells, "spell"),
        "heroes": hero_rows,
        "siege": siege_rows,
    }


def classify(units: list) -> dict[str, dict]:
    """Split raw/noisy troop-bar readings into troops / spells / heroes / siege with canonical names."""
    spells, heroes, sieges = gamedata.spells(), set(gamedata.heroes()), set(gamedata.sieges())
    out = {"troops": {}, "spells": {}, "heroes": [], "siege": None}
    for u in units:
        if isinstance(u, str):
            raw_name, raw_cnt = u, 1
        elif isinstance(u, dict):
            raw_name = str(u.get("name", ""))
            raw_cnt = u.get("count") if isinstance(u.get("count"), int) and u["count"] > 0 else 1
        else:
            continue
        for name, cnt in split_unit_text(raw_name, raw_cnt):
            if name in heroes:
                if name not in out["heroes"]:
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
            "spells the player brought, each card with a 'x12'-style count at the top (heroes and siege have no count; "
            "the small number at the bottom-left is the LEVEL, not a count).\n"
            "Spell cards: Freeze = light blue, Rage = purple potion, Haste = pink potion, Poison = orange with "
            "skulls, Healing = yellow, Overgrowth = green leaves. Heroes are the 4 portrait cards between troops "
            "and spells (Archer Queen purple hair/crown, Royal Champion blue helmet, Grand Warden purple beard, "
            "Barbarian King, Minion Prince purple skin).\n"
            f"Use only these names: {', '.join(names)}.\n"
            "Return JSON only: {\"units\": [{\"name\": str, \"count\": int}]}")
