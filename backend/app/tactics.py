"""Turn (base analysis, attacker armory, past outcomes) into ranked attack scenarios.

Candidates are the famous presets in data/tactics/tactics.json plus armies composed for THIS base by
`composer.compose` (best-fitting owned troops vs these defenses). All of them are scored by the same model;
the troop-matchup term (composer.army_fit) is what lets a tailored army beat a famous one, and vice versa.

The win estimate is a hand-tuned logistic model, not a trained one: every term is listed
in `reasons` so the user and the Critic can see why. Real outcomes recorded in the DB
are blended in (see `_blend_memory`), so the estimate improves as the team plays.
"""
from __future__ import annotations

import math
from typing import Callable

from app import composer, gamedata, scout_check
from app.analysis import AIR_BIAS_REF, entry_geometry, landmark, path_exposure, spoken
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


MAX_HEROES = 4
TAPPABLE_SIDES = ("top-left", "top-right")
# which heroes to leave home when you own more than 4: flyers/ranged help air attacks, the King helps ground
HERO_ORDER = {"air": ["Grand Warden", "Archer Queen", "Minion Prince", "Royal Champion", "Barbarian King"],
              "ground": ["Archer Queen", "Grand Warden", "Barbarian King", "Royal Champion", "Minion Prince"]}


def fit_army(t: dict, armory: Armory) -> tuple[dict, dict, list[str], str | None, list[str]]:
    """Scale the tactic's reference army to this player's camps. Returns army, spells, heroes, siege, missing."""
    missing: list[str] = []
    heroes = [h for h in t["heroes_used"] if h in armory.heroes]
    if len(heroes) > MAX_HEROES:  # the game lets you take 4 heroes into a battle
        order = HERO_ORDER["air" if t.get("path") == "air" else "ground"]

        def rank_hero(h):  # role for this attack, and how far the hero is upgraded (a weak hero is left home)
            u = armory.heroes[h]
            ratio = u.level / u.max_level if u.level and u.max_level else 0.7
            return h not in t["heroes_required"], (order.index(h) if h in order else 9) - 6 * ratio
        heroes = sorted(heroes, key=rank_hero)[:MAX_HEROES]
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
        n = max(1, round(count * scale))  # round, not floor: 3.5 Healers should stay 4
        army[name] = n
    filler = t.get("filler")
    # rounding up can overflow the camps: trim filler first, then the most numerous non-core troop
    while troop_housing(army) > armory.capacity_troops:
        trim = filler if army.get(filler, 0) > 0 else max(
            (n for n in army if n not in t["core"]), key=lambda n: army[n], default=None) or \
            max(army, key=lambda n: army[n])
        army[trim] -= 1
        if army[trim] == 0:
            del army[trim]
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


def tune(t: dict, a: Analysis, armory: Armory, army: dict, spells: dict) -> tuple[dict, dict, list[str]]:
    """Make the preset specific to this base: Freeze count follows the Infernos/Scattershots, Poison follows a
    hard-to-lure Clan Castle, compact bases get a bigger core and fewer fillers. Always within camp/spell space."""
    notes: list[str] = []
    if armory.fixed_army is not None:
        return army, spells, notes
    spells = dict(spells)
    sp = gamedata.spells()
    cap = armory.capacity_spells

    def swap(src: str, dst: str) -> bool:
        """Trade one spell of `src` for one of `dst` if we own it and it still fits the spell space."""
        if spells.get(src, 0) < 1 or dst not in armory.spells:
            return False
        if spell_housing({**spells, src: spells[src] - 1, dst: spells.get(dst, 0) + 1}) > cap:
            return False
        spells[src] -= 1
        spells[dst] = spells.get(dst, 0) + 1
        return True

    freezers = a.strength.get("InfernoTower", 0) + a.strength.get("Scattershot", 0) + 0.6 * a.strength.get("EagleArtillery", 0)
    if "Freeze Spell" in spells and "Freeze Spell" in armory.spells:
        want = max(1, min(4, round(freezers * 0.9)))
        have = spells["Freeze Spell"]
        donor = next((s for s in ("Haste Spell", "Healing Spell", "Rage Spell") if spells.get(s, 0) > 1), None)
        while have < want and donor and spells.get(donor, 0) > 1:
            if spell_housing({**spells, donor: spells[donor] - 1, "Freeze Spell": have + 1}) > cap:
                break
            spells[donor] -= 1
            have += 1
            spells["Freeze Spell"] = have
        while have > want and have > 1 and "Rage Spell" in armory.spells:
            if spell_housing({**spells, "Freeze Spell": have - 1, "Rage Spell": spells.get("Rage Spell", 0) + 1}) > cap:
                break
            have -= 1
            spells["Freeze Spell"] = have
            spells["Rage Spell"] = spells.get("Rage Spell", 0) + 1
        if have != spells.get("Freeze Spell"):
            spells["Freeze Spell"] = have
        if want != t["spells_ref"].get("Freeze Spell"):
            notes.append(f"{spells['Freeze Spell']} Freeze for {freezers:.1f} Inferno/Scattershot-equivalents")
    if a.cc_central and "Poison Spell" in armory.spells and not spells.get("Poison Spell") and "Poison Spell" in t["spells_ref"]:
        if swap("Haste Spell", "Poison Spell") or swap("Healing Spell", "Poison Spell"):
            notes.append("Poison added: the Clan Castle is central")
    spells = {k: v for k, v in spells.items() if v > 0}

    # compact base: fewer fillers, more of the core units (up to ~15% of camp space)
    army = dict(army)
    filler, core = t.get("filler"), [c for c in t["core"] if c in army]
    compact = (a.features or {}).get("compact", 0)
    if abs(compact) > 0.3 and filler in army and core:
        move = int(armory.capacity_troops * 0.15 * min(1.0, abs(compact)))
        if compact > 0:  # tight core: more punch
            h_f = gamedata.troops()[filler]["housing"]
            h_c = gamedata.troops()[core[0]]["housing"]
            units = min(army[filler] - 1, move // h_f)
            if units > 0:
                army[filler] -= units
                gain = (units * h_f) // h_c
                army[core[0]] += gain
                leftover = units * h_f - gain * h_c
                army[filler] += leftover // h_f
                notes.append(f"+{gain} {core[0]}: compact core")
    return army, spells, notes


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


def _blend_memory(p1: float, p2: float, p3: float, stats: dict) -> tuple[float, float, float, str | None]:
    n = stats.get("n", 0)
    if not n:
        return p1, p2, p3, None
    k = 3.0  # prior strength in "virtual attacks"
    q3 = (p3 * k + stats["three_stars"]) / (k + n)
    q2 = (p2 * k + stats["two_plus"]) / (k + n)
    q1 = (p1 * k + stats.get("one_plus", stats["two_plus"])) / (k + n)
    return q1, q2, q3, f"memory: {n} past attack(s) vs TH{stats['th']}, avg {stats['avg_stars']:.1f} stars"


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
    if key in ("funnel_left", "funnel_right"):
        return f"the {'left' if key == 'funnel_left' else 'right'} corner, {landmark(a, p)}"
    b = next((x for x in a.landmarks if abs(x["x"] - p.x) < 0.01 and abs(x["y"] - p.y) < 0.01), None)
    if b:
        return f"the {spoken(b)}"
    return names.get(key, key)


def score_tactic(t: dict, a: Analysis, armory: Armory, stats_fn: StatsFn | None = None,
                 fits: dict | None = None) -> Scenario:
    fits = fits if fits is not None else composer.troop_fits(a, armory)
    army, spells, heroes, siege, missing = fit_army(t, armory)
    army, spells, tune_notes = tune(t, a, armory, army, spells)
    avail = _availability(t, armory, army)
    lvl = _level_ratio(t, armory, army)
    aw = t["air_weight"]
    kind = t["path"]

    # entry: weakest side for this tactic's damage type mix
    side_score = {s: aw * v["air"] + (1 - aw) * v["ground"] for s, v in a.sides.items()}
    # only sides the player can actually tap: at full zoom-out the lower sides sit under the troop bar
    entry_side = min(TAPPABLE_SIDES, key=lambda s: side_score.get(s, float("inf")))
    strongest = max(side_score.values()) or 1.0
    gap = (strongest - side_score[entry_side]) / strongest

    reasons: list[str] = []
    z = 0.4 + t["base_strength"]
    if t.get("custom"):
        reasons.append(f"{t['base_strength']:+.2f} army composed for this base (no preset bonus)")
        reasons += [f"  composed: {n}" for n in t.get("compose_notes", [])[:6]]
    else:
        reasons.append(f"{t['base_strength']:+.2f} baseline strength of {t['name']} (proven preset)")

    # how well these exact troops match these exact defenses (levels, splash, anti-tank, sweepers, shape)
    mfit, mparts = composer.army_fit(army, fits)
    rel = mfit - composer.baseline_fit(fits)
    if abs(rel) >= 0.02:
        z += 0.8 * rel
        reasons.append(f"{0.8 * rel:+.2f} troop matchup vs this base's defenses, compared with your other troops: "
                       + ", ".join(mparts))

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

    # hero-dependent tactics (Queen Charge) only work with a strong hero
    for h in t["heroes_required"]:
        u = armory.heroes.get(h)
        if u and u.level and u.max_level:
            ratio = u.level / u.max_level
            if ratio < 0.9:
                pen = -2.5 * (0.9 - ratio)
                z += pen
                reasons.append(f"{pen:+.2f} {h} at {ratio:.0%} of max: this tactic leans on her")

    th_diff = max(-2, min(2, armory.town_hall - a.town_hall))
    if th_diff:
        z += 0.8 * th_diff
        reasons.append(f"{0.8 * th_diff:+.2f} attacker TH{armory.town_hall} vs defender TH{a.town_hall}")

    for note in tune_notes:
        reasons.append(f"  tuned: {note}")

    # counters weighted by the defenses' real levels (a low Scattershot hurts less than a maxed one)
    strength = a.strength or {k: float(v) for k, v in a.counts.items()}
    counter = sum(w * strength.get(b, 0) for b, w in t.get("counters", {}).items())
    if counter:
        z += counter
        reasons.append(f"{counter:+.2f} counters on the base: " +
                       ", ".join(f"{a.counts[b]}x {b}" for b in t["counters"] if a.counts.get(b)))

    # base shape vs what this tactic likes (compact core, splash damage, spread air defenses)
    words = {"compact": ("compact core", "spread-out base"), "splash_ground": ("heavy ground splash", "light ground splash"),
             "splash_air": ("heavy air splash", "light air splash"), "ad_spread": ("spread Air Defenses", "bunched Air Defenses")}
    for f, w in (t.get("likes") or {}).items():
        v = (a.features or {}).get(f, 0.0)
        if abs(v * w) >= 0.05:
            z += w * v
            reasons.append(f"{w * v:+.2f} base has {words[f][0] if v > 0 else words[f][1]} ({f} {v:+.2f})")

    # this base's actual path: how hot is the walk from the chosen side into the core?
    entry0, _ = entry_geometry(a, entry_side)
    exposure, where = path_exposure(a, entry0, a.core, kind)
    mean = (a.mean_air if kind == "air" else a.mean_ground) or 1.0
    heat = max(-1.0, min(2.0, exposure / mean - 2.0))
    if abs(heat) > 0.05:
        z -= 0.35 * heat
        reasons.append(f"{-0.35 * heat:+.2f} path from {entry_side} peaks at {exposure:.0f} {kind} dps "
                       f"near ({where.x:.0f},{where.y:.0f}), {exposure / mean:.1f}x the base average")

    # the defender's heroes defend too (from the official API when known)
    hs = enemy_hero_strength(a)
    if hs is not None:
        e_term = -1.5 * (hs - 0.85) * (1 - 0.3 * aw)
        z += e_term
        reasons.append(f"{e_term:+.2f} enemy heroes at {hs:.0%} of max (API)")

    # scouting gaps: key defenses a base of this TH has but the screenshot didn't show, on this plan's path
    gap, gap_names = scout_check.unseen_pressure(a.scout_report, kind)
    if gap:
        z -= 0.8 * gap
        reasons.append(f"{-0.8 * gap:+.2f} not seen when scouting but probably there: {', '.join(gap_names)}")

    if avail < 1:
        z -= 3 * (1 - avail)
        reasons.append(f"{-3 * (1 - avail):+.2f} only {avail:.0%} of the tactic's army is available")
    if missing:
        z -= 0.3 * len([m for m in missing if m in t["heroes_required"] or m in t["core"]])

    mem = stats_fn(t["id"], a.town_hall) if stats_fn else {}
    p1, p2, p3, mem_note = probabilities(z, mem or {})
    if mem_note:
        reasons.append(mem_note)

    entry, funnel, phases, drops, warnings = plan_geometry(t, a, spells, entry_side)

    return Scenario(
        id=t["id"], name=t["name"], style=t["style"], path=kind,
        army=army, spells=spells, heroes=heroes, siege=siege,
        housing=troop_housing(army), spell_housing=spell_housing(spells),
        capacity_troops=armory.capacity_troops, capacity_spells=armory.capacity_spells,
        entry_side=entry_side, entry_point=entry, funnel=funnel, spell_drops=drops, phases=phases,
        availability=avail, p1=round(p1, 3), p2=round(p2, 3), p3=round(p3, 3),
        reasons=reasons, missing=missing, warnings=warnings, memory=mem or None, z=round(z, 3),
        custom=bool(t.get("custom")), core=list(t["core"]), heroes_required=list(t["heroes_required"]),
        matchup={n: fits[n].base_fit for n in army if n in fits},
    )


def enemy_hero_strength(a: Analysis) -> float | None:
    from app.enemy import hero_strength
    return hero_strength(a.enemy)


def probabilities(z: float, mem: dict) -> tuple[float, float, float, str | None]:
    """One score, three thresholds: 1 star is far easier than 2, and 2 than 3; then blend real outcomes."""
    p1, p2, p3, note = _blend_memory(_sigmoid(z + 3.2), _sigmoid(z + 1.2), _sigmoid(z - 1.6), mem)
    p3, p2, p1 = min(p3, 0.80), min(p2, 0.93), min(p1, 0.97)  # never promise certainty
    p2 = max(p2, p3)
    return max(p1, p2), p2, p3, note


def plan_geometry(t: dict, a: Analysis, spells: dict, entry_side: str):
    """Entry point, funnel, spell drops on real buildings and timed steps for one side of this base."""
    kind = t["path"]
    entry, funnel = entry_geometry(a, entry_side)
    pts = _targets(a, entry, funnel, kind)
    fmt = {k: _label(k, pts, a) for k in
           ("first_target", "cc", "core", "inferno", "scattershot", "eagle", "air_defense",
            "funnel_left", "funnel_right")}
    fmt["entry"] = f"{entry_side} edge, {landmark(a, entry)}"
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
    return entry, funnel, phases, drops, warnings


def find(tactic_id: str, custom: list[dict] | dict | None = None) -> dict | None:
    """A preset by id, or one of this run's composed tactics."""
    if isinstance(custom, dict):
        custom = list(custom.values())
    return next((t for t in custom or [] if t["id"] == tactic_id), None) or gamedata.tactic(tactic_id)


def candidates(a: Analysis, armory: Armory, fits: dict | None = None) -> list[dict]:
    """Every tactic worth scoring: the famous presets plus armies composed for this base."""
    return gamedata.tactics() + composer.compose(a, armory, fits)


def rank(a: Analysis, armory: Armory, stats_fn: StatsFn | None = None,
         excluded: set[str] | frozenset = frozenset(), top: int = 3,
         pool: list[dict] | None = None, styles: set[str] | frozenset = frozenset()) -> list[Scenario]:
    fits = composer.troop_fits(a, armory)
    pool = pool if pool is not None else candidates(a, armory, fits)
    out = []
    for t in pool:
        if t["id"] in excluded or t["style"] in styles:
            continue
        if armory.fixed_army is None and armory.town_hall < t["min_th"]:
            continue
        sc = score_tactic(t, a, armory, stats_fn, fits)
        if sc.availability < 0.6:
            continue
        out.append(sc)
    out.sort(key=lambda s: (s.p3, s.p2), reverse=True)
    # diversity: at most one tactic per family (e.g. one Queen Charge) in the shortlist
    fam = {t["id"]: t.get("family", t["id"]) for t in pool}
    picked, seen = [], set()
    for s in out:
        if fam[s.id] not in seen:
            picked.append(s)
            seen.add(fam[s.id])
    return (picked + [s for s in out if s not in picked])[:top]
