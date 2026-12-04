"""Deterministic checks the Critic runs before any LLM opinion, plus the human pause switch."""
from __future__ import annotations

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
    t = gamedata.tactic(sc.id) or {"core": [], "heroes_required": []}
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
    return issues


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
