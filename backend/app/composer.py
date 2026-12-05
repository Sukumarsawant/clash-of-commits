"""Troop matchups and base-tailored armies.

1. `troop_fits`: for every troop the attacker owns, how well it does against THIS base. It weighs the defenses
   that can actually hit it (at their real or estimated level), whether they hurt it extra (splash vs small units,
   Inferno/Monolith vs big tanks, Air Sweeper vs flyers), the base shape, the troop's own level (official API)
   and its general war strength. Every term is written down in `why`.
   The pressure is compared with a *full* base of the same Town Hall (th_caps.json), so "this base has 4
   maxed Scattershot-like splash defenses" reads as worse than usual, not just "has splash".
2. `compose`: builds custom attacks (one or two per path: air and ground) around the best-fitting main troops,
   with a tank, healers, wall breaking, a funnel/cleanup troop, base-driven spells and a siege. The result is a
   tactic definition in the same shape as data/tactics/tactics.json, so the scoring, plan geometry, Critic and
   deploy script treat it exactly like a famous preset; presets and custom plans then compete on one score.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from app import gamedata
from app.analysis import _defense_dps
from app.army import spell_housing, troop_housing
from app.schemas import Analysis, Armory

DEFAULT_LEVEL_RATIO = 0.85
SWARM_HP = 1500     # below this one unit dies to splash quickly
TANK_HP = 3000      # above this Infernos/Monolith ramp up on it
SWEEPER_DPS = 140   # what an Air Sweeper's pushback is "worth" in dps against flyers


@dataclass
class TroopFit:
    name: str
    path: str                 # air | ground
    role: str
    base_fit: float           # base-specific part only: counters, shape (used in the tactic score)
    score: float              # base_fit + general strength + level (used to pick troops)
    level_ratio: float
    why: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return f"{self.name} {self.score:+.2f}: " + "; ".join(self.why[:4])


def _profile(name: str) -> dict:
    return gamedata.troops().get(name, {})


def _tags(name: str) -> set[str]:
    return set(_profile(name).get("tags", []))


def _level_ratio(armory: Armory, name: str) -> float:
    u = armory.troops.get(name)
    if u and u.level and u.max_level:
        return min(1.0, u.level / u.max_level)
    return DEFAULT_LEVEL_RATIO


def _pressure(defs: list[tuple[str, float, bool, bool, bool, str]], hp: float, flying: bool) -> tuple[float, dict]:
    """Damage per second this base can put on one kind of unit, with counter multipliers. Also returns the
    biggest contributors by type, for the explanation."""
    total, by_type = 0.0, {}
    for btype, dps, splash, anti_tank, pushback, targets in defs:
        if targets not in ("both", "air" if flying else "ground"):
            continue
        v = dps
        if splash and hp < SWARM_HP:
            v *= 1 + (1 - hp / SWARM_HP)          # up to 2x: splash hits the whole group
        if anti_tank and hp >= TANK_HP:
            v *= 1.5                               # Inferno single mode / Monolith melt big units
        if pushback and flying:
            v += SWEEPER_DPS
        total += v
        by_type[btype] = by_type.get(btype, 0) + v
    return total, by_type


def _reference_defs(th: int) -> list[tuple[str, float, bool, bool, bool, str]]:
    """A full base of this Town Hall at typical levels (th_caps.json): the yardstick for 'harder than usual'."""
    table, out = gamedata.defenses(), []
    for btype in gamedata.th_buildings():
        info = table.get(btype)
        n = gamedata.expected_count(btype, th) or 0
        if not info or not n or btype in ("MultiArcherTower", "RicochetCannon"):
            continue
        dps = _defense_dps(info, th, None, btype)
        out += [(btype, dps, bool(info.get("splash")), bool(info.get("anti_tank")),
                 bool(info.get("pushback")), info["targets"])] * n
    return out


def _base_defs(a: Analysis) -> list[tuple[str, float, bool, bool, bool, str]]:
    return [(d.type, d.dps, d.splash, d.anti_tank, d.pushback, d.targets) for d in a.defenses]


def troop_fits(a: Analysis, armory: Armory) -> dict[str, TroopFit]:
    """Score every owned troop (with a profile) against this base. Higher = better choice here."""
    base, ref = _base_defs(a), _reference_defs(a.town_hall)
    f = a.features or {}
    compact = f.get("compact", 0.0)
    ad_n = a.counts.get("AirDefense", 0)
    owned = armory.fixed_army.keys() if armory.fixed_army is not None else armory.troops.keys()
    out: dict[str, TroopFit] = {}
    for name in owned:
        p = _profile(name)
        if not p or p.get("role") == "loot":
            continue
        tags, hp, flying = _tags(name), float(p.get("hp", 1000)), bool(p.get("flying"))
        why: list[str] = []
        fit = 0.0

        # 1. how hard do THIS base's defenses hit this troop, compared with a usual base of this TH?
        mine, by_type = _pressure(base, hp, flying)
        usual, _ = _pressure(ref, hp, flying)
        if usual > 0 and mine > 0:
            ratio = mine / usual
            term = max(-1.5, min(1.0, -1.6 * math.log(ratio)))
            fit += term
            top = sorted(by_type.items(), key=lambda kv: -kv[1])[:2]
            hurt = ", ".join(f"{a.counts.get(t, 0)}x {t}" for t, _ in top)
            why.append(f"{term:+.2f} {'more' if ratio > 1 else 'less'} {'air' if flying else 'ground'} damage than a "
                       f"usual TH{a.town_hall} ({ratio:.0%}); worst for it: {hurt}")
        elif mine == 0 and usual > 0:
            fit += 1.0
            why.append("+1.00 nothing on this base can hit it")

        # 2. base shape vs how this troop works
        def add(term: float, text: str) -> None:
            nonlocal fit
            if abs(term) >= 0.05:
                fit += term
                why.append(f"{term:+.2f} {text}")
        if "chain" in tags:
            # chain lightning jumps to several buildings: great on a packed base, only slightly less useful on a
            # spread-out one (it still hits at least one target as hard as any dragon)
            dense = max(compact, f.get("cluster", 0.0))
            add(0.55 * dense if dense > 0 else 0.1 * dense,
                "chain lightning hits several buildings at once on a " + ("tightly packed" if dense > 0 else "spread-out")
                + " base")
            ad_spread = f.get("ad_spread", 0.0)
            if ad_spread < 0:   # bunched Air Defenses: one chain reaches several of them
                add(0.25 * -ad_spread, "bunched Air Defenses: the chain hits several at once")
        if "splash" in tags and not flying:
            add(0.3 * compact, "splash damage on a " + ("compact" if compact > 0 else "spread-out") + " base")
        if "wall_ignore" in tags and not flying:
            add(0.25 * max(0.0, compact), "ignores walls on a walled-in compact core")
        if not flying and "wall_ignore" not in tags and p.get("role") == "main":
            add(-0.2 * max(0.0, compact), "must break through the walled core")
        if "defense_hunter" in tags:
            add(-0.3 * compact, "goes defense to defense: " + ("defenses bunched in splash range" if compact > 0
                                                                else "spread-out defenses picked off one by one"))
        if "ad_hunter" in tags:
            add(0.1 * (ad_n - 3), f"tanks the Air Defenses ({ad_n} on this base)")
        if flying and a.counts.get("AirSweeper"):
            n = a.counts["AirSweeper"]
            add(-0.1 * n if p.get("role") == "main" else 0.0, f"{n} Air Sweeper(s) push it back")

        base_fit = fit
        # 3. general war strength and the attacker's own level (from the official API)
        power = float(p.get("power", 0.5))
        lvl = _level_ratio(armory, name)
        p_term, l_term = 1.5 * (power - 0.6), 2.0 * (lvl - DEFAULT_LEVEL_RATIO)
        fit += p_term + l_term
        u = armory.troops.get(name)
        lv_txt = f"level {u.level}/{u.max_level}" if u and u.level and u.max_level else "level unknown"
        why.append(f"{p_term:+.2f} general war strength; {l_term:+.2f} your {lv_txt}")
        out[name] = TroopFit(name=name, path="air" if flying else "ground", role=p.get("role", "main"),
                             base_fit=round(base_fit, 3), score=round(fit, 3), level_ratio=round(lvl, 3), why=why)
    return out


def baseline_fit(fits: dict[str, TroopFit]) -> float:
    """Average base fit of the attacker's main troops: the yardstick for 'this army suits this base better
    than your other options'. Keeps a weak or partial base from inflating every plan at once."""
    mains = [f.base_fit for f in fits.values() if f.role in ("main", "tank")]
    return sum(mains) / len(mains) if mains else 0.0


def army_fit(army: dict[str, int], fits: dict[str, TroopFit]) -> tuple[float, list[str]]:
    """Housing-weighted base fit of the fighting troops (support and wall breakers don't count)."""
    acc = w = 0.0
    parts = []
    for name, n in army.items():
        ft = fits.get(name)
        if ft is None or ft.role in ("support", "wallbreak"):
            continue
        h = troop_housing({name: n})
        acc += h * ft.base_fit
        w += h
        parts.append((h, f"{name} {ft.base_fit:+.2f}"))
    parts.sort(reverse=True)
    return (acc / w if w else 0.0), [p for _, p in parts[:3]]


# ---------- composing an army for this base ----------

AIR_SIEGES = ("Battle Blimp", "Stone Slammer", "Flame Flinger")
GROUND_SIEGES = ("Log Launcher", "Siege Barracks", "Wall Wrecker", "Battle Drill", "Flame Flinger")
SECONDARY_WITHIN = 0.35   # a second main troop is added if it fits almost as well as the first


def _slug(name: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in name.lower()).strip("_")


def _best(fits: dict[str, TroopFit], *, role: str | None = None, path: str | None = None,
          exclude: tuple[str, ...] = (), owned: set[str]) -> list[TroopFit]:
    c = [f for f in fits.values() if f.name in owned and f.name not in exclude
         and (role is None or f.role == role) and (path is None or f.path == path)]
    return sorted(c, key=lambda f: -f.score)


def _spells_for(a: Analysis, armory: Armory, path: str, mains: list[str]) -> tuple[dict[str, int], list[str]]:
    """Spells chosen from the base: Freeze per Inferno/Scattershot/Monolith, Poison for the Clan Castle, then the
    main push's spell (Rage/Haste for air, Heal+Rage for Hogs/Miners, Rage for smash)."""
    owned, cap = set(armory.spells), armory.capacity_spells
    out: dict[str, int] = {}
    notes: list[str] = []

    def add(name: str, n: int = 1) -> int:
        k = 0
        while k < n and name in owned and spell_housing({**out, name: out.get(name, 0) + 1}) <= cap:
            out[name] = out.get(name, 0) + 1
            k += 1
        return k

    s = a.strength
    freezers = s.get("InfernoTower", 0) + s.get("Monolith", 0) + (s.get("Scattershot", 0) if path == "air" else 0)         + 0.5 * s.get("EagleArtillery", 0)
    if freezers >= 0.5:
        add("Freeze Spell", max(1, min(4 if path == "air" else 3, round(freezers))))
    if a.cc and add("Poison Spell"):
        notes.append("Poison for the Clan Castle troops" + (" (central, hard to lure)" if a.cc_central else ""))
    hunters = any("defense_hunter" in _tags(m) or m == "Miner" for m in mains)
    if path == "air":
        cycle = ["Rage Spell", "Haste Spell", "Haste Spell"]
    elif hunters:
        cycle = ["Healing Spell", "Rage Spell"]
        notes.append("Heal + Rage: the main troops walk from defense to defense")
    else:
        cycle = ["Rage Spell"]
    for _ in range(12):
        if not sum([add(sp) for sp in cycle]):  # a list, not any(): try every spell of the cycle each pass
            break
    if spell_housing(out) < cap:  # spare single slots: Freeze only if there is something to freeze
        for sp in (("Freeze Spell",) if freezers >= 0.5 else ()) + ("Poison Spell", "Haste Spell"):
            while add(sp):
                pass
    if out.get("Freeze Spell"):
        notes.insert(0, f"{out['Freeze Spell']} Freeze for {freezers:.1f} Inferno/Monolith"
                        f"{'/Scattershot' if path == 'air' else ''}-equivalents")
    return out, notes


def _phases(path: str, mains: list[str], tank: str | None, support: str | None, breaker: str | None,
            cleanup: str | None) -> list[dict]:
    m = " + ".join(mains)
    ph = []
    if path == "ground":
        if breaker:
            ph.append({"t": 0, "text": f"{breaker}s open the wall at the {{entry}}."})
        if support:
            ph.append({"t": 2, "text": f"Archer Queen + {support}s walk in toward {{first_target}}."})
        if cleanup:
            ph.append({"t": 5, "text": f"{cleanup}s clear the funnel corners: {{funnel_left}} and {{funnel_right}}."})
        if tank:
            ph.append({"t": 20, "text": f"{tank} in front to soak {{first_target}}."})
        ph += [{"t": 45, "text": "Pull and Poison the Clan Castle troops at {cc}."},
               {"t": 60, "text": f"{m} in a line between {{funnel_left}} and {{funnel_right}}, heading for {{core}}."},
               {"t": 75, "text": "Freeze {inferno} as the pack enters its range; spell the main push through the core."},
               {"t": 100, "text": "Heroes follow the pack; Warden ability when the pack takes heavy damage."},
               {"t": 150, "text": "Send leftovers to the last buildings before the timer runs out."}]
    else:
        if cleanup:
            ph.append({"t": 0, "text": f"{cleanup}s and heroes make the funnel at {{funnel_left}} and {{funnel_right}}."})
        ph.append({"t": 30, "text": "Pull and Poison the Clan Castle troops at {cc}."})
        if tank:
            ph.append({"t": 50, "text": f"{tank}s onto {{air_defense}} to soak it."})
        ph += [{"t": 60, "text": f"{m} in a line along the {{entry}}, heading for {{core}}."},
               {"t": 75, "text": "Freeze {scattershot} and {inferno} as the wave enters their range."},
               {"t": 90, "text": "Haste/Rage the wave into {core}; Warden ability when it drops low."},
               {"t": 150, "text": "Send leftovers to the last buildings before the timer runs out."}]
    return ph


def _spell_plan(spells: dict[str, int], path: str, a: Analysis) -> list[dict]:
    plan = []
    if spells.get("Poison Spell"):
        plan.append({"spell": "Poison Spell", "target": "cc", "t": 45 if path == "ground" else 30})
    if spells.get("Freeze Spell"):
        plan.append({"spell": "Freeze Spell", "target": "inferno", "t": 75})
        if spells["Freeze Spell"] > 1:
            second = "scattershot" if path == "air" and a.counts.get("Scattershot") else \
                "monolith" if a.counts.get("Monolith") else "eagle"
            plan.append({"spell": "Freeze Spell", "target": second, "t": 78})
    for sp, tgt, t in (("Healing Spell", "path_mid", 70), ("Haste Spell", "path_mid", 65),
                       ("Rage Spell", "path_mid", 62), ("Rage Spell", "core", 95)):
        if spells.get(sp) and not (sp == "Rage Spell" and tgt == "core" and spells[sp] < 2):
            plan.append({"spell": sp, "target": tgt, "t": t})
    return plan


def _alloc(army: dict[str, int], name: str, space: int) -> int:
    h = _profile(name).get("housing", 0)
    if not h or space < h:
        return 0
    n = space // h
    army[name] = army.get(name, 0) + n
    return n * h


def compose_one(a: Analysis, armory: Armory, fits: dict[str, TroopFit], path: str,
                main: TroopFit, second: TroopFit | None) -> dict | None:
    owned = set(armory.troops)
    cap = armory.capacity_troops
    army: dict[str, int] = {}
    used = 0
    why = [f"main troop {main.name}: {main.summary()}"]
    mains = [main.name] + ([second.name] if second else [])

    # support: Queen walk with Healers (ground) if we have a strong Queen and Healers
    q = armory.heroes.get("Archer Queen")
    q_ok = q is not None and (not (q.level and q.max_level) or q.level / q.max_level >= 0.8)
    support = "Healer" if path == "ground" and "Healer" in owned and q_ok else None
    if support:
        used += _alloc(army, "Healer", 4 * _profile("Healer")["housing"])
        why.append("4 Healers for a Queen walk (strong Archer Queen)")

    # tank: when the path is hotter than usual or the main troops are fragile
    tank = None
    tanks = _best(fits, role="tank", path=path, owned=owned)
    main_hp = _profile(main.name).get("hp", 1000)
    if tanks and (main.base_fit < 0.3 or main_hp < 2500):
        tank = tanks[0].name
        share = 0.1 if main_hp >= 2500 else 0.14
        used += _alloc(army, tank, max(_profile(tank)["housing"], int(cap * share)))
        why.append(f"{tank} tank ({tanks[0].score:+.2f}) to absorb the first defenses")

    # wall breaking for ground troops that cannot skip walls (siege covers part of it)
    breaker = None
    if path == "ground" and not any("wall_ignore" in _tags(m) for m in mains):
        breaker = next((b for b in ("Super Wall Breaker", "Wall Breaker") if b in owned), None)
        if breaker:
            used += _alloc(army, breaker, 16 if breaker == "Wall Breaker" else 24)
            why.append(f"{breaker}s: {', '.join(mains)} must go through walls")

    # cleanup / funnel: best cheap troop (any path), about 8% of the camps
    cleanups = _best(fits, role="cleanup", owned=owned, exclude=tuple(mains))
    cleanup = cleanups[0].name if cleanups else None
    if cleanup:
        used += _alloc(army, cleanup, int(cap * 0.08))

    # main troops get the rest: 65/35 split when there is a close second
    left = cap - used
    if second:
        used += _alloc(army, main.name, int(left * 0.65))
        used += _alloc(army, second.name, cap - used)
        why.append(f"second main troop {second.name}: {second.summary()}")
    else:
        used += _alloc(army, main.name, left)
    if cleanup:  # leftover space
        used += _alloc(army, cleanup, cap - used)
    if army.get(main.name, 0) == 0:
        return None

    spells, spell_notes = _spells_for(a, armory, path, mains)
    why += spell_notes
    sieges = AIR_SIEGES if path == "air" else GROUND_SIEGES
    siege_pref = list(sieges)
    if path == "ground" and any("wall_ignore" in _tags(m) for m in mains):
        siege_pref = ["Siege Barracks", "Log Launcher"] + siege_pref  # no walls to break: bring more units
    heroes = [h for h in gamedata.heroes() if h in armory.heroes]
    name = " + ".join(mains)
    return {
        "id": f"custom_{path}_{_slug(main.name)}" + (f"_{_slug(second.name)}" if second else ""),
        "name": f"Tailored: {name}", "style": path, "path": path,
        "air_weight": 0.85 if path == "air" else 0.15, "min_th": 1, "base_strength": 0.0,
        "family": f"custom_{path}_{_slug(main.name)}", "likes": {}, "counters": {},
        "heroes_required": ["Archer Queen"] if support else [], "heroes_used": heroes,
        "siege": list(dict.fromkeys(siege_pref)),
        "army_ref": army, "core": mains, "filler": cleanup,
        "spells_ref": spells,
        "phases": _phases(path, mains, tank, support, breaker, cleanup),
        "spell_plan": _spell_plan(spells, path, a),
        "custom": True, "compose_notes": why,
    }


def compose(a: Analysis, armory: Armory, fits: dict[str, TroopFit] | None = None, per_path: int = 2) -> list[dict]:
    """Custom tactic definitions for this base and this army (none for a fixed custom army)."""
    if armory.fixed_army is not None:
        return []
    fits = fits if fits is not None else troop_fits(a, armory)
    owned = set(armory.troops)
    out = []
    for path in ("air", "ground"):
        mains = _best(fits, role="main", path=path, owned=owned)
        for _ in range(per_path):  # each alternative is built from troops the earlier ones didn't use
            if not mains:
                break
            main, rest = mains[0], mains[1:]
            second = rest[0] if rest and rest[0].score >= main.score - SECONDARY_WITHIN else None
            t = compose_one(a, armory, fits, path, main, second)
            if t:
                out.append(t)
            used = {main.name} | ({second.name} if second else set())
            mains = [m for m in mains if m.name not in used]
    return out
