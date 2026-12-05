"""Deterministic checks the Critic runs before any LLM opinion, plus the human pause switch."""
from __future__ import annotations

import math
import re
import threading

from app import gamedata
from app.schemas import Analysis, Armory, Issue, Scenario


# ---------- player rules ----------
# Understood forms (case-insensitive):
#   "no air" / "no air attacks"       -> block air-style tactics
#   "no ground"                       -> block ground-style tactics
#   "avoid <tactic id or name part>"  -> block matching tactics
#   "no heroes" / "heroes upgrading"  -> block tactics that need a hero
#   "no <troop or spell name>"        -> block scenarios using it
# Anything else is passed to the LLM critic as free text.

def parse_rules(rules: list[str]) -> tuple[list[tuple[str, str]], list[str]]:
    parsed, free = [], []
    for raw in rules:
        r = raw.strip().lower()
        if not r:
            continue
        if re.fullmatch(r"no air( attacks?)?", r):
            parsed.append(("style", "air"))
        elif re.fullmatch(r"no ground( attacks?)?", r):
            parsed.append(("style", "ground"))
        elif re.fullmatch(r"(no heroes|heroes upgrading|heroes? (are |is )?upgrading)", r):
            parsed.append(("heroes", ""))
        elif m := re.fullmatch(r"avoid (.+)", r):
            parsed.append(("avoid", m.group(1).strip()))
        elif m := re.fullmatch(r"no (.+)", r):
            parsed.append(("unit", m.group(1).strip()))
        else:
            free.append(raw.strip())
    return parsed, free


def check(sc: Scenario, a: Analysis, armory: Armory, rules: list[str], stats: dict | None) -> list[Issue]:
    issues: list[Issue] = []

    def block(msg: str) -> None:
        issues.append(Issue(scenario=sc.id, severity="block", message=msg))

    def warn(msg: str) -> None:
        issues.append(Issue(scenario=sc.id, severity="warn", message=msg))

    # 1. the army must actually fit and exist
    if sc.housing > sc.capacity_troops:
        block(f"army needs {sc.housing} housing but camps hold {sc.capacity_troops}")
    if sc.spell_housing > sc.capacity_spells:
        block(f"spells need {sc.spell_housing} slots but only {sc.capacity_spells} available")
    t = {"core": sc.core, "heroes_required": sc.heroes_required}
    if not sc.core and (preset := gamedata.tactic(sc.id)):
        t = preset
    hard = [m for m in sc.missing if m in t["core"] or m in t["heroes_required"]]
    soft = [m for m in sc.missing if m not in hard]
    if hard:
        block("key units not available: " + ", ".join(hard))
    if soft:
        warn("left out (not unlocked): " + ", ".join(soft))

    # 2. player rules
    parsed, _ = parse_rules(rules)
    units = {n.lower() for n in list(sc.army) + list(sc.spells) + sc.heroes}
    for kind, val in parsed:
        if kind == "style" and sc.style == val:
            block(f"breaks rule 'no {val} attacks'")
        elif kind == "avoid" and (val in sc.id.lower() or val in sc.name.lower()):
            block(f"breaks rule 'avoid {val}'")
        elif kind == "heroes" and t["heroes_required"]:
            block("rule says heroes are unavailable, plan needs " + ", ".join(t["heroes_required"]))
        elif kind == "unit" and any(val == u or val + " spell" == u or val.rstrip("s") == u for u in units):
            block(f"breaks rule 'no {val}'")

    # 3. memory: don't repeat what already failed
    if stats and stats.get("n", 0) >= 2 and stats["avg_stars"] < 2:
        block(f"failed before: {stats['n']} attacks vs TH{stats['th']} averaged {stats['avg_stars']:.1f} stars")
    elif stats and stats.get("n", 0) >= 1 and stats.get("last_stars", 3) < 2:
        warn(f"last time this tactic got {stats['last_stars']} star(s) vs TH{stats['th']}")

    # 4. pathing / kill zone: a heavy damage spot on the main path needs a Freeze
    if any(w.startswith("kill zone") for w in sc.warnings) and not sc.spells.get("Freeze Spell"):
        block("main path crosses a kill zone and the plan has no Freeze Spell")

    # 5. softer checks
    if a.cc and a.cc_central and not sc.spells.get("Poison Spell"):
        warn("Clan Castle is central (hard to lure) and there is no Poison Spell")
    if sc.p3 < 0.1:
        warn(f"low chance of 3 stars ({sc.p3:.0%}); consider it a 2-star plan")
    if a.unknown_types:
        warn("unrecognised buildings ignored: " + ", ".join(a.unknown_types))

    issues += check_matchup(sc, a, armory)
    issues += check_plan(sc, a)
    return issues


# ---------- is the written plan coherent? (idea from fengfeng-zi/aicoc's critic, MIT) ----------
THREAT_WORDS = {"InfernoTower": "inferno", "Scattershot": "scatter", "EagleArtillery": "eagle",
                "Monolith": "monolith", "AirDefense": "air defense", "XBow": "x-bow"}
NEAR_ENTRY = 14.0   # tiles: a key defense this close to the entry meets the first wave
HANDLED_BY_SPELL = 5.0


def check_plan(sc: Scenario, a: Analysis) -> list[Issue]:
    """The plan must agree with itself and answer the threats it walks into:
    - timed steps that name a different entry side than the plan's own;
    - too few steps to follow;
    - a key defense near the entry with no spell on it and no step mentioning it."""
    out: list[Issue] = []
    steps = " ".join(p.text.lower() for p in sc.phases)
    wrong = [s for s in ("top-left", "top-right", "bottom-right", "bottom-left")
             if s != sc.entry_side and (s in steps or s.replace("-", " ") in steps)
             and re.search(rf"(from|enter|start|attack|deploy)[^.]*{s.replace('-', '[- ]')}", steps)]
    if wrong:
        out.append(Issue(scenario=sc.id, severity="warn",
                         message=f"steps say to start from the {wrong[0]} but the plan enters from the {sc.entry_side}"))
    if len(sc.phases) < 3:
        out.append(Issue(scenario=sc.id, severity="warn", message="plan has fewer than 3 timed steps to follow"))
    if sc.entry_point is not None:
        for th in a.key_threats:
            if th.type not in THREAT_WORDS or (th.type == "AirDefense" and sc.path != "air"):
                continue
            if math.hypot(th.x - sc.entry_point.x, th.y - sc.entry_point.y) > NEAR_ENTRY:
                continue
            spelled = any(math.hypot(d.x - th.x, d.y - th.y) <= HANDLED_BY_SPELL for d in sc.spell_drops)
            if not spelled and THREAT_WORDS[th.type] not in steps:
                lvl = f" (level {th.level})" if th.level else ""
                out.append(Issue(scenario=sc.id, severity="warn",
                                 message=f"{th.type}{lvl} at ({th.x:.0f},{th.y:.0f}) is near the entry but no spell "
                                         "or step deals with it"))
    return out


# ---------- does the army suit THIS base? ----------
COUNTERED = -0.5        # a core troop below this base fit is countered here
ARMY_COUNTERED = -0.6   # the whole fighting army below this: reject
FREEZE_TARGETS = {"InfernoTower", "Monolith", "Scattershot"}
WALL_SIEGES = {"Wall Wrecker", "Log Launcher", "Battle Drill"}


def _dist_to_segment(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    vx, vy = bx - ax, by - ay
    L = vx * vx + vy * vy or 1.0
    t = max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / L))
    return math.hypot(px - (ax + t * vx), py - (ay + t * vy))


def check_matchup(sc: Scenario, a: Analysis, armory: Armory) -> list[Issue]:
    """Critic checks on troops vs these defenses, troop levels, Freeze coverage on the actual path, wall
    breaching, the entry side, unused space and gaps in the scouting."""
    out: list[Issue] = []

    def block(msg: str) -> None:
        out.append(Issue(scenario=sc.id, severity="block", message=msg))

    def warn(msg: str) -> None:
        out.append(Issue(scenario=sc.id, severity="warn", message=msg))

    troops = gamedata.troops()
    fighting = {n: c for n, c in sc.army.items() if troops.get(n, {}).get("role") not in ("support", "wallbreak")}

    # 6. matchup: is the army (or one of its key troops) countered by this base?
    if sc.matchup and fighting:
        w = sum(troops.get(n, {}).get("housing", 0) * c for n, c in fighting.items() if n in sc.matchup) or 1
        avg = sum(troops.get(n, {}).get("housing", 0) * c * sc.matchup[n] for n, c in fighting.items()
                  if n in sc.matchup) / w
        if avg < ARMY_COUNTERED:
            block(f"this army is countered by the base (troop fit {avg:+.2f}): its defenses hit these troops "
                  "harder than usual")
        for n in sc.core:
            f = sc.matchup.get(n)
            if f is not None and f < COUNTERED:
                warn(f"{n} is countered here (fit {f:+.2f})")

    # 7. under-levelled key troops (official API levels)
    for n in sc.core:
        u = armory.troops.get(n)
        if u and u.level and u.max_level:
            r = u.level / u.max_level
            if r < 0.5:
                block(f"{n} is level {u.level}/{u.max_level}: too weak to carry this attack")
            elif r < 0.75:
                warn(f"{n} is only level {u.level}/{u.max_level}")

    # 8. Freeze coverage: the big single-target killers within reach of the main path
    ex, ey, cx, cy = sc.entry_point.x, sc.entry_point.y, a.core.x, a.core.y
    on_path = [d for d in a.defenses if d.type in FREEZE_TARGETS and (sc.path == "air" or d.type != "Scattershot")
               and d.targets in ("both", sc.path)
               and _dist_to_segment(d.x, d.y, ex, ey, cx, cy) <= d.range_max + 1]
    need = min(3, len(on_path))
    have = sc.spells.get("Freeze Spell", 0)
    if need and have < need - 1:
        names = ", ".join(sorted({d.type for d in on_path}))
        warn(f"main path from the {sc.entry_side} passes {len(on_path)} {names} but the plan brings only "
             f"{have} Freeze")

    # 9. ground attacks must get through walls
    if sc.path == "ground":
        ignore = any("wall_ignore" in troops.get(n, {}).get("tags", []) for n in sc.core)
        breakers = any(troops.get(n, {}).get("role") == "wallbreak" for n in sc.army)
        if not ignore and not breakers and sc.siege not in WALL_SIEGES and not sc.spells.get("Jump Spell"):
            warn("ground army with no way through walls (no Wall Breakers, wall-breaking siege or Jump Spell)")

    # 10. entry side much hotter than the weakest side for this path (unless the strategist chose it)
    side_dps = {s: v.get(sc.path, 0) for s, v in a.sides.items()}
    if side_dps and not sc.personalized:
        weakest = min(side_dps, key=side_dps.get)
        cur = side_dps.get(sc.entry_side, 0)
        if side_dps[weakest] > 0 and cur > 1.3 * side_dps[weakest]:
            warn(f"entry {sc.entry_side} takes {cur:.0f} {sc.path} dps; the {weakest} side takes only "
                 f"{side_dps[weakest]:.0f}")

    # 11. empty camp / spell space (only when the engine picked the army)
    if armory.fixed_army is None:
        if sc.housing < 0.9 * sc.capacity_troops:
            warn(f"army uses {sc.housing}/{sc.capacity_troops} camp space")
        if sc.spell_housing <= sc.capacity_spells - 2:
            warn(f"spells use {sc.spell_housing}/{sc.capacity_spells} slots")

    # 12. scouting: plans built on a weak or incomplete reading
    rep = a.scout_report
    if rep is not None and not rep.trusted_source:
        if rep.confidence < 0.5:
            warn(f"scouting confidence is only {rep.confidence:.0%}: re-scout fully zoomed out if you can")
        from app.scout_check import unseen_pressure
        gap, names = unseen_pressure(rep, sc.path)
        if gap >= 0.5:
            warn("probably on the base but not seen: " + ", ".join(names))
    return out


# ---------- human pause / resume ----------

class RunCancelled(Exception):
    pass


class Control:
    def __init__(self) -> None:
        self._go = threading.Event()
        self._go.set()
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True
        self._go.set()  # wake a paused run so it can stop

    def reset(self) -> None:
        self.cancelled = False
        self._go.set()

    @property
    def paused(self) -> bool:
        return not self._go.is_set()

    def pause(self) -> None:
        self._go.clear()

    def resume(self) -> None:
        self._go.set()

    def wait(self, timeout: float = 900) -> bool:
        return self._go.wait(timeout)


control = Control()
