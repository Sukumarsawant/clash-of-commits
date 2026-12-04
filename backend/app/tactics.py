"""Turn (base analysis, attacker armory, past outcomes) into ranked attack scenarios.

The win estimate is a hand-tuned logistic model, not a trained one: every term is listed
in `reasons` so the user and the Critic can see why. Real outcomes recorded in the DB
are blended in (see `_blend_memory`), so the estimate improves as the team plays.
"""
from __future__ import annotations

import math
from typing import Callable

from app import gamedata
from app.analysis import AIR_BIAS_REF, entry_geometry, path_exposure
from app.army import spell_housing, troop_housing
from app.schemas import Analysis, Armory, Phase, Point, Scenario, SpellDrop

StatsFn = Callable[[str, int], dict]
DEFAULT_LEVEL_RATIO = 0.85


def _sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-z))


def _has(armory: Armory, name: str) -> bool:
    if armory.fixed_army is not None:
        return name in armory.fixed_army
    return name in armory.troops


def fit_army(t: dict, armory: Armory) -> tuple[dict, dict, list[str], str | None, list[str]]:
    """Scale the tactic's reference army to this player's camps. Returns army, spells, heroes, siege, missing."""
    missing: list[str] = []
    heroes = [h for h in t["heroes_used"] if h in armory.heroes]
    missing += [h for h in t["heroes_required"] if h not in armory.heroes]

    if armory.fixed_army is not None:  # custom army: keep it as given
        siege = armory.fixed_siege
        missing += [n for n in t["core"] if n not in armory.fixed_army]
        return dict(armory.fixed_army), dict(armory.fixed_spells or {}), heroes, siege, missing

    table = gamedata.troops()
    ref_housing = troop_housing(t["army_ref"]) or 1
    scale = armory.capacity_troops / ref_housing
    army: dict[str, int] = {}
    for name, count in t["army_ref"].items():
        if name not in armory.troops:
            missing.append(name)
            continue
        n = int(count * scale)
        if n > 0:
            army[name] = n
    filler = t.get("filler")
    if filler in armory.troops:
        space = armory.capacity_troops - troop_housing(army)
        h = table[filler]["housing"]
        if space >= h:
            army[filler] = army.get(filler, 0) + space // h

    spells: dict[str, int] = {}
    sscale = armory.capacity_spells / (spell_housing(t["spells_ref"]) or 1)
    for name, count in t["spells_ref"].items():
        if name not in armory.spells:
            missing.append(name)
            continue
        n = max(1, int(count * sscale))
        while n > 0 and spell_housing({**spells, name: n}) > armory.capacity_spells:
            n -= 1
        if n:
            spells[name] = n
    siege = next((s for s in t["siege"] if s in armory.sieges), None)
    return army, spells, heroes, siege, missing


def _availability(t: dict, armory: Armory, army: dict) -> float:
    ref = t["army_ref"]
    total = troop_housing(ref) or 1
    if armory.fixed_army is not None:
        # how much of the custom army is made of this tactic's troops
        own = troop_housing(army) or 1
        return round(sum(troop_housing({n: c}) for n, c in army.items() if n in ref) / own, 2)
    return round(sum(troop_housing({n: c}) for n, c in ref.items() if _has(armory, n)) / total, 2)


def _level_ratio(t: dict, armory: Armory, army: dict) -> float:
    weights, acc = 0.0, 0.0
    units = [(armory.troops.get(n), troop_housing({n: c})) for n, c in army.items()]
    units += [(armory.heroes.get(h), 40) for h in t["heroes_required"]]
    for u, w in units:
        if u and u.level and u.max_level:
            acc += w * min(1.0, u.level / u.max_level)
            weights += w
    return round(acc / weights, 3) if weights else DEFAULT_LEVEL_RATIO


def _blend_memory(p3: float, p2: float, stats: dict) -> tuple[float, float, str | None]:
    n = stats.get("n", 0)
    if not n:
        return p3, p2, None
    k = 3.0  # prior strength in "virtual attacks"
    q3 = (p3 * k + stats["three_stars"]) / (k + n)
    q2 = (p2 * k + stats["two_plus"]) / (k + n)
    return q3, max(q2, q3), f"memory: {n} past attack(s) vs TH{stats['th']}, avg {stats['avg_stars']:.1f} stars"


def _targets(a: Analysis, entry: Point, funnel: list[Point], path_kind: str) -> dict[str, Point]:
    def nearest(types: tuple[str, ...], ref: Point) -> Point | None:
        cands = [th for th in a.key_threats if th.type in types]
        if not cands:
            return None
        b = min(cands, key=lambda th: (th.x - ref.x) ** 2 + (th.y - ref.y) ** 2)
        return Point(x=b.x, y=b.y)

    mid = Point(x=(entry.x + a.core.x) / 2, y=(entry.y + a.core.y) / 2)
    first_types = ("AirDefense", "Scattershot", "InfernoTower") if path_kind == "air" else \
        ("InfernoTower", "Scattershot", "Monolith", "EagleArtillery", "AirDefense")
    out = {"core": a.core, "path_mid": mid, "entry": entry,
           "funnel_left": funnel[0], "funnel_right": funnel[1]}
    for key, types, ref in (("first_target", first_types, entry), ("inferno", ("InfernoTower",), mid),
                            ("scattershot", ("Scattershot",), mid), ("eagle", ("EagleArtillery",), mid),
                            ("air_defense", ("AirDefense",), entry), ("monolith", ("Monolith",), mid)):
        p = nearest(types, ref)
        if p:
            out[key] = p
    if a.cc:
        out["cc"] = a.cc
    return out


def _label(key: str, pts: dict[str, Point], a: Analysis) -> str:
    names = {"inferno": "the Inferno Tower", "scattershot": "the Scattershot", "eagle": "the Eagle Artillery",
             "air_defense": "the Air Defense", "cc": "the Clan Castle", "core": "the Town Hall core",
             "first_target": "the first key defense", "funnel_left": "the left funnel",
             "funnel_right": "the right funnel", "monolith": "the Monolith"}
    p = pts.get(key)
    if p is None:
        return "the core"
    if key == "first_target":
        b = next((t for t in a.key_threats if t.x == p.x and t.y == p.y), None)
        return f"{b.type if b else 'target'} ({p.x:.0f},{p.y:.0f})"
    return f"{names.get(key, key)} ({p.x:.0f},{p.y:.0f})"


def score_tactic(t: dict, a: Analysis, armory: Armory, stats_fn: StatsFn | None = None) -> Scenario:
    army, spells, heroes, siege, missing = fit_army(t, armory)
    avail = _availability(t, armory, army)
    lvl = _level_ratio(t, armory, army)
    aw = t["air_weight"]
    kind = t["path"]

    # entry: weakest side for this tactic's damage type mix
    side_score = {s: aw * v["air"] + (1 - aw) * v["ground"] for s, v in a.sides.items()}
    entry_side = min(side_score, key=side_score.get)
    strongest = max(side_score.values()) or 1.0
    gap = (strongest - side_score[entry_side]) / strongest

    reasons: list[str] = []
    z = 0.4 + t["base_strength"]
    reasons.append(f"{t['base_strength']:+.2f} baseline strength of {t['name']}")

    bias = a.air_share - AIR_BIAS_REF          # >0: base leans anti-air
    threat_term = -8 * (2 * aw - 1) * bias     # air attacks lose on anti-air bases, ground ones gain
    z += threat_term
    lean = "anti-air" if bias > 0 else "anti-ground"
    kind_word = "air" if aw >= 0.5 else "ground"
    reasons.append(f"{threat_term:+.2f} base leans {lean} (air bias {a.air_share:.0%} vs typical "
                   f"{AIR_BIAS_REF:.0%}); this is a {kind_word} attack")

    z += 1.5 * gap
    reasons.append(f"{1.5 * gap:+.2f} {entry_side} side is {gap:.0%} weaker than the strongest side")

    lvl_term = 5 * (lvl - DEFAULT_LEVEL_RATIO)
    z += lvl_term
    reasons.append(f"{lvl_term:+.2f} troop/hero levels at {lvl:.0%} of max")

    th_diff = max(-2, min(2, armory.town_hall - a.town_hall))
    if th_diff:
        z += 0.8 * th_diff
        reasons.append(f"{0.8 * th_diff:+.2f} attacker TH{armory.town_hall} vs defender TH{a.town_hall}")

    counter = sum(w * a.counts.get(b, 0) for b, w in t.get("counters", {}).items())
    if counter:
        z += counter
        reasons.append(f"{counter:+.2f} counters on the base: " +
                       ", ".join(f"{a.counts[b]}x {b}" for b in t["counters"] if a.counts.get(b)))

    if avail < 1:
        z -= 3 * (1 - avail)
        reasons.append(f"{-3 * (1 - avail):+.2f} only {avail:.0%} of the tactic's army is available")
    if missing:
        z -= 0.3 * len([m for m in missing if m in t["heroes_required"] or m in t["core"]])

    p3 = _sigmoid(z - 1.6)
    p2 = _sigmoid(z + 1.2)
    mem = stats_fn(t["id"], a.town_hall) if stats_fn else {}
    p3, p2, mem_note = _blend_memory(p3, p2, mem or {})
    if mem_note:
        reasons.append(mem_note)

    entry, funnel = entry_geometry(a, entry_side)
    pts = _targets(a, entry, funnel, kind)
    fmt = {k: _label(k, pts, a) for k in
           ("first_target", "cc", "core", "inferno", "scattershot", "eagle", "air_defense",
            "funnel_left", "funnel_right")}
    fmt["entry"] = entry_side
    phases = [Phase(t=ph["t"], text=ph["text"].format(**fmt)) for ph in t["phases"]]
    drops = []
    for sp in t["spell_plan"]:
        p = pts.get(sp["target"])
        if p is None or spells.get(sp["spell"], 0) == 0:
            continue
        drops.append(SpellDrop(spell=sp["spell"], x=p.x, y=p.y, t=sp["t"],
                               why=f"{sp['spell']} on {fmt.get(sp['target'], sp['target'])}"))

    warnings = []
    exposure, where = path_exposure(a, entry, a.core, kind)
    mean = a.mean_air if kind == "air" else a.mean_ground
    if mean and exposure > 2.2 * mean:
        warnings.append(f"kill zone: {exposure:.0f} {kind} dps around ({where.x:.0f},{where.y:.0f})")

    return Scenario(
        id=t["id"], name=t["name"], style=t["style"], path=kind,
        army=army, spells=spells, heroes=heroes, siege=siege,
        housing=troop_housing(army), spell_housing=spell_housing(spells),
        capacity_troops=armory.capacity_troops, capacity_spells=armory.capacity_spells,
        entry_side=entry_side, entry_point=entry, funnel=funnel, spell_drops=drops, phases=phases,
        availability=avail, p3=round(p3, 3), p2=round(max(p2, p3), 3),
        reasons=reasons, missing=missing, warnings=warnings, memory=mem or None,
    )


def rank(a: Analysis, armory: Armory, stats_fn: StatsFn | None = None,
         excluded: set[str] | frozenset = frozenset(), top: int = 3) -> list[Scenario]:
    out = []
    for t in gamedata.tactics():
        if t["id"] in excluded:
            continue
        if armory.fixed_army is None and armory.town_hall < t["min_th"]:
            continue
        sc = score_tactic(t, a, armory, stats_fn)
        if sc.availability < 0.6:
            continue
        out.append(sc)
    out.sort(key=lambda s: (s.p3, s.p2), reverse=True)
    return out[:top]
