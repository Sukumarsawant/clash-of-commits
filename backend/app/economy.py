"""Deterministic village engine: normalize village state, score upgrades, schedule builders/lab, verify.

Pure functions (no LLM, no I/O). The Upgrade & Economy agent and the Chief Reviewer agent build on it:
  normalize()  -> VillageState  (from a village JSON export or an official API player profile)
  candidates() -> scored upgrade options with itemized reasons
  schedule()   -> assigns the best options to free builders / the Laboratory / the Blacksmith
  verify()     -> hard rule + war-schedule checks the Chief Reviewer enforces
Durations are approximations (the API does not expose upgrade times); every one is labelled `approx`.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field

HOUR = 3600.0
DAY = 24 * HOUR

# ---------- models ----------


class Unit(BaseModel):
    name: str
    level: int
    max_level: int
    kind: str  # hero | troop | spell | pet | equipment | defense | resource | army | other


class Slot(BaseModel):
    id: str
    kind: str            # builder | lab | pet_house
    busy_until: float | None = None  # epoch seconds; None = idle
    task: str | None = None


class WarInfo(BaseModel):
    start: float | None = None
    type: str = "none"  # regular | CWL | none


class VillageState(BaseModel):
    tag: str = ""
    name: str = ""
    town_hall: int = 0
    now: float
    builders: list[Slot] = Field(default_factory=list)
    lab: Slot | None = None
    units: list[Unit] = Field(default_factory=list)
    resources: dict[str, float] = Field(default_factory=dict)   # gold / elixir / dark
    storage: dict[str, float] = Field(default_factory=dict)     # caps
    magic_items: dict[str, int] = Field(default_factory=dict)
    war: WarInfo = Field(default_factory=WarInfo)
    rules: list[str] = Field(default_factory=list)
    favorite_army: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    source: str = "file"


class Upgrade(BaseModel):
    id: str
    name: str
    kind: str
    slot: str                 # builder | lab | blacksmith | pet_house
    from_level: int
    to_level: int
    hours: float              # approx duration
    resource: str
    cost: float               # approx cost
    score: float = 0.0
    reasons: list[str] = Field(default_factory=list)
    offense: bool = True


class Assignment(BaseModel):
    upgrade: Upgrade
    slot_id: str
    start: float
    end: float
    boost: str | None = None  # magic item applied, if any


class PlanIssue(BaseModel):
    severity: str  # block | warn | info
    message: str
    upgrade_id: str | None = None


class VillagePlan(BaseModel):
    assignments: list[Assignment] = Field(default_factory=list)
    skipped: list[dict] = Field(default_factory=list)   # {id, name, why}
    idle: list[str] = Field(default_factory=list)       # slots left idle and why
    magic: list[str] = Field(default_factory=list)      # magic item advice
    loot: list[str] = Field(default_factory=list)       # loot / storage advice


# ---------- normalize ----------

def _ts(v) -> float | None:
    if v in (None, "", 0):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).replace("Z", "+00:00")
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.timestamp()


def iso(t: float | None) -> str | None:
    return None if t is None else datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


SPELL_HINT = re.compile(r"spell$", re.I)


def normalize(raw: dict, *, now: float | None = None, rules: list[str] | None = None,
              war_start: str | None = None, war_type: str | None = None) -> VillageState:
    """Accept our village JSON export or an official API player object (keys like heroes/troops/spells)."""
    now = float(now if now is not None else (_ts(raw.get("now")) or datetime.now(timezone.utc).timestamp()))
    notes: list[str] = []
    units: list[Unit] = []

    def add(items, kind):
        for it in items or []:
            if it.get("village", "home") != "home":
                continue
            lvl, mx = int(it.get("level", 0)), int(it.get("maxLevel", it.get("max_level", it.get("level", 0))))
            k = kind
            if kind == "troop" and SPELL_HINT.search(it.get("name", "")):
                k = "spell"
            units.append(Unit(name=it["name"], level=lvl, max_level=mx, kind=k))

    add(raw.get("heroes"), "hero")
    add(raw.get("troops"), "troop")
    add(raw.get("spells"), "spell")
    add(raw.get("pets"), "pet")
    add(raw.get("heroEquipment") or raw.get("equipment"), "equipment")
    for b in raw.get("buildings") or []:
        units.append(Unit(name=b["name"], level=int(b["level"]), max_level=int(b.get("maxLevel", b["level"])),
                          kind=b.get("kind", "defense")))
    # pets are listed among troops by the API: move known pet names
    pets = {"L.A.S.S.I", "Electro Owl", "Mighty Yak", "Unicorn", "Frosty", "Diggy", "Poison Lizard", "Phoenix",
            "Spirit Fox", "Angry Jelly", "Sneezy"}
    for u in units:
        if u.name in pets:
            u.kind = "pet"

    builders = [Slot(id=f"builder-{b.get('id', i + 1)}", kind="builder", busy_until=_ts(b.get("busy_until")),
                     task=b.get("task")) for i, b in enumerate(raw.get("builders") or [])]
    if not builders:
        n = int(raw.get("builderCount", 5 if int(raw.get("townHallLevel", 0)) >= 10 else 4))
        builders = [Slot(id=f"builder-{i + 1}", kind="builder") for i in range(n)]
        notes.append(f"No builder timers in the data (the official API does not share them): assumed {n} idle builders.")
    for b in builders:
        if b.busy_until is not None and b.busy_until <= now:
            b.busy_until, b.task = None, None
    lab_raw = raw.get("laboratory")
    if lab_raw is None:
        notes.append("No Laboratory timer in the data: assumed the Laboratory is idle.")
        lab_raw = {}
    lab = Slot(id="lab", kind="lab", busy_until=_ts(lab_raw.get("busy_until")), task=lab_raw.get("task"))
    if lab.busy_until is not None and lab.busy_until <= now:
        lab.busy_until, lab.task = None, None

    ws = raw.get("war_schedule") or {}
    war = WarInfo(start=_ts(war_start) or _ts(ws.get("next_war_start")),
                  type=war_type or ws.get("type") or ("regular" if ws else "none"))
    if war.start is None:
        war.type = "none"

    return VillageState(
        tag=raw.get("tag", ""), name=raw.get("name", ""), town_hall=int(raw.get("townHallLevel", 0)), now=now,
        builders=builders, lab=lab, units=units,
        resources={k: float(v) for k, v in (raw.get("resources") or {}).items()},
        storage={k: float(v) for k, v in (raw.get("storage") or {}).items()},
        magic_items={k: int(v) for k, v in (raw.get("magic_items") or {}).items()},
        war=war, rules=list(rules if rules is not None else raw.get("rules") or []),
        favorite_army=list(raw.get("favorite_army") or []), notes=notes, source=raw.get("source", "file"))


# ---------- rules ----------

def parse_rules(rules: list[str]) -> dict:
    r = " ".join(x.lower() for x in rules)
    return {
        "no_hero_war": bool(re.search(r"no hero.*(war|cwl|league)", r)),
        "no_hero_any": bool(re.search(r"no hero upgrades?\s*$", r)) or "never upgrade heroes" in r,
        "offense_first": bool(re.search(r"offen[cs]e (first|over)|prioriti[sz]e offen[cs]e", r)),
        "defense_first": bool(re.search(r"defen[cs]e (first|over)|prioriti[sz]e defen[cs]e", r)),
        "no_magic": bool(re.search(r"no (magic items?|books?|potions?|hammers?)|save (magic items|books)", r)),
        "keep_builder_free": bool(re.search(r"keep (a|one) builder free", r)),
    }


# ---------- durations and costs (approximate) ----------

def _frac(u: Unit) -> float:
    return u.level / max(u.max_level, 1)


def estimate(u: Unit, th: int) -> tuple[str, float, str, float]:
    """(slot, hours, resource, cost) for the next level. Late levels take longer; scaled by Town Hall."""
    f = _frac(u)
    late = 0.5 + f  # 0.5 .. 1.5
    thf = max(th, 8) / 16
    if u.kind == "hero":
        res = "elixir" if u.name in ("Grand Warden", "Royal Champion") else "dark"
        hours = (48 + 120 * f) * thf
        return "builder", round(hours, 1), res, round((150_000 if res == "dark" else 9_000_000) * late * thf)
    if u.kind in ("troop", "spell"):
        res = "dark" if u.name in DARK_TROOPS else "elixir"
        return "lab", round((72 + 216 * f) * thf, 1), res, round((90_000 if res == "dark" else 9_000_000) * late * thf)
    if u.kind == "pet":
        return "pet_house", round((96 + 120 * f) * thf, 1), "dark", round(160_000 * late * thf)
    if u.kind == "equipment":
        return "blacksmith", 0.0, "ore", round(1_500 * late)
    return "builder", round((48 + 168 * f) * thf, 1), "gold", round(12_000_000 * late * thf)


DARK_TROOPS = {"Minion", "Hog Rider", "Valkyrie", "Golem", "Witch", "Lava Hound", "Bowler", "Ice Golem", "Headhunter",
               "Apprentice Warden", "Druid", "Furnace", "Poison Spell", "Earthquake Spell", "Haste Spell",
               "Skeleton Spell", "Bat Spell", "Overgrowth Spell", "Ice Block Spell"}
CORE_TROOPS = {"Dragon", "Electro Dragon", "Balloon", "Hog Rider", "Root Rider", "Yeti", "Dragon Rider", "Lava Hound",
               "Super Archer", "Healer", "Miner", "Bowler", "P.E.K.K.A", "Valkyrie", "Druid", "Headhunter"}
CORE_SPELLS = {"Rage Spell", "Freeze Spell", "Invisibility Spell", "Poison Spell", "Earthquake Spell", "Healing Spell"}
KEY_DEFENSES = {"Inferno Tower", "Scattershot", "Eagle Artillery", "Monolith", "Air Defense", "X-Bow", "Spell Tower",
                "Firespitter", "Multi-Gear Tower"}


# ---------- candidates ----------

def candidates(v: VillageState, rules: dict, failed: dict[str, int] | None = None) -> list[Upgrade]:
    """Every upgradable unit, scored with reasons. `failed` maps unit name -> times it was in a failed army."""
    failed = failed or {}
    fav = {n.lower() for n in v.favorite_army}
    out: list[Upgrade] = []
    for u in v.units:
        if u.level >= u.max_level:
            continue
        slot, hours, res, cost = estimate(u, v.town_hall)
        gap = u.max_level - u.level
        score, why = 0.0, []
        offense = u.kind in ("hero", "troop", "spell", "pet", "equipment")
        if u.kind == "hero":
            score += 60
            why.append("heroes carry every war attack")
        elif u.kind == "equipment":
            score += 40
            why.append("hero equipment uses ore only, no builder or lab time")
        elif u.kind in ("troop", "spell"):
            core = u.name in CORE_TROOPS or u.name in CORE_SPELLS
            score += 35 if core else 15
            why.append("used by meta war armies" if core else "secondary unit")
        elif u.kind == "pet":
            score += 30
            why.append("pets boost heroes in war")
        else:
            key = u.name in KEY_DEFENSES or any(u.name.startswith(k) for k in KEY_DEFENSES)
            score += 30 if key else 12
            why.append("key war defense" if key else "minor building")
        if u.name.lower() in fav:
            score += 20
            why.append("in your favorite army")
        if failed.get(u.name):
            score += 8 * failed[u.name]
            why.append(f"was under-levelled in {failed[u.name]} failed attack(s) in memory")
        score += min(gap, 5) * 3
        why.append(f"{gap} level(s) below max for TH{v.town_hall}")
        if rules["offense_first"] and offense:
            score += 15
            why.append("rule: offense first")
        if rules["defense_first"] and not offense:
            score += 15
            why.append("rule: defense first")
        if rules["offense_first"] and not offense:
            score -= 10
        res_have = v.resources.get(res)
        if res_have is not None and res != "ore" and res_have < cost:
            score -= 10
            why.append(f"needs ~{cost:,.0f} {res}, you have {res_have:,.0f}")
        out.append(Upgrade(id=f"{u.kind}:{u.name}", name=u.name, kind=u.kind, slot=slot, from_level=u.level,
                           to_level=u.level + 1, hours=hours, resource=res, cost=cost, score=round(score, 1),
                           reasons=why, offense=offense))
    return sorted(out, key=lambda c: -c.score)


# ---------- schedule ----------

def hero_down_in_war(a: Assignment, war: WarInfo) -> bool:
    """A hero still upgrading at any point of battle day (war.start .. +24h) cannot attack."""
    if a.upgrade.kind != "hero" or war.start is None:
        return False
    return a.start < war.start + DAY and a.end > war.start


def schedule(v: VillageState, cands: list[Upgrade], *, exclude: set[str] = frozenset(),
             allow_magic: bool = True, rules: dict | None = None) -> VillagePlan:
    rules = rules or parse_rules(v.rules)
    plan = VillagePlan()
    free = {s.id: (s.busy_until or v.now) for s in v.builders}
    reserved: str | None = None
    if rules["keep_builder_free"] and free:
        reserved = max(free, key=free.get)
        free.pop(reserved)
        plan.idle.append(f"{reserved}: kept free by your rule")
    lab_free = (v.lab.busy_until or v.now) if v.lab else None
    pet_free = v.now
    magic = dict(v.magic_items) if allow_magic and not rules["no_magic"] else {}
    horizon = v.now + 14 * DAY
    deferred: list[Upgrade] = []

    for c in cands:
        if c.id in exclude:
            plan.skipped.append({"id": c.id, "name": c.name, "why": "rejected by the Chief Reviewer"})
            continue
        if c.kind == "hero" and rules["no_hero_any"]:
            plan.skipped.append({"id": c.id, "name": c.name, "why": "rule: no hero upgrades"})
            continue
        if c.slot == "blacksmith":
            plan.assignments.append(Assignment(upgrade=c, slot_id="blacksmith", start=v.now, end=v.now))
            continue
        if c.slot == "lab":
            if lab_free is None or lab_free > horizon:
                continue
            start = lab_free
            end = start + c.hours * HOUR
            boost = None
            if magic.get("Research Potion") and start == v.now and c.hours > 48:
                magic["Research Potion"] -= 1
                end -= 23 * HOUR  # 1h at 24x speed
                boost = "Research Potion"
            plan.assignments.append(Assignment(upgrade=c, slot_id="lab", start=start, end=end, boost=boost))
            lab_free = end
            continue
        if c.slot == "pet_house":
            if pet_free > horizon:
                continue
            plan.assignments.append(Assignment(upgrade=c, slot_id="pet_house", start=pet_free,
                                               end=pet_free + c.hours * HOUR))
            pet_free += c.hours * HOUR
            continue
        if not free:
            continue
        sid = min(free, key=free.get)
        start = free[sid]
        if start > horizon:
            continue
        end = start + c.hours * HOUR
        a = Assignment(upgrade=c, slot_id=sid, start=start, end=end)
        if c.kind == "hero" and hero_down_in_war(a, v.war):
            if magic.get("Book of Heroes") and start < v.war.start:
                magic["Book of Heroes"] -= 1
                a.end = a.start + 60  # finished instantly
                a.boost = "Book of Heroes"
                plan.magic.append(f"Use a Book of Heroes on {c.name} so the hero is back before {v.war.type} war.")
            elif magic.get("Hammer of Heroes") and start < v.war.start:
                magic["Hammer of Heroes"] -= 1
                a.end = a.start + 60
                a.boost = "Hammer of Heroes"
                plan.magic.append(f"Use a Hammer of Heroes on {c.name} to avoid hero downtime in war.")
            elif not (rules["no_hero_war"] or v.war.type == "CWL"):
                pass  # allowed but the Reviewer will warn
            else:
                # push the hero after war day; the builder takes the next upgrade meanwhile
                deferred.append(c)
                continue
        plan.assignments.append(a)
        free[sid] = a.end

    for c in deferred:
        after = v.war.start + DAY
        if not free:
            break
        sid = min(free, key=free.get)
        start = max(free[sid], after)
        if start > horizon:
            plan.skipped.append({"id": c.id, "name": c.name, "why": "would be down during war; no room after war"})
            continue
        plan.assignments.append(Assignment(upgrade=c, slot_id=sid, start=start, end=start + c.hours * HOUR))
        free[sid] = start + c.hours * HOUR
        plan.skipped.append({"id": c.id, "name": c.name,
                             "why": f"delayed until after {v.war.type} war day ({iso(after)})"})

    # magic and loot advice
    if magic.get("Builder Potion") and sum(1 for s in v.builders if s.busy_until) >= 2:
        plan.magic.append("Drink a Builder Potion now: most builders are busy, it saves ~9h on every timer.")
    if magic.get("Book of Everything"):
        longest = max((a for a in plan.assignments if a.upgrade.slot == "builder"), key=lambda a: a.end - a.start,
                      default=None)
        if longest:
            plan.magic.append(f"Save the Book of Everything for the longest timer: {longest.upgrade.name} "
                              f"({(longest.end - longest.start) / DAY:.1f} days).")
    for res, have in v.resources.items():
        cap = v.storage.get(res)
        if cap and have >= 0.9 * cap:
            plan.loot.append(f"{res.title()} storage is {have / cap:.0%} full: start a {res} upgrade now or loot is wasted.")
    need: dict[str, float] = {}
    for a in plan.assignments:
        if a.start <= v.now + 60 and a.upgrade.resource in v.resources:
            need[a.upgrade.resource] = need.get(a.upgrade.resource, 0) + a.upgrade.cost
    for res, n in need.items():
        if n > v.resources[res]:
            plan.loot.append(f"Short by ~{n - v.resources[res]:,.0f} {res} for the upgrades that start now: "
                             f"farm {res} first (Dark Elixir drills / Clan Games rewards also help).")
    for sid, t in free.items():
        if not any(a.slot_id == sid for a in plan.assignments):
            plan.idle.append(f"{sid}: nothing worth upgrading")
    if v.lab and not any(a.slot_id == "lab" for a in plan.assignments):
        plan.idle.append("lab: no research left or lab busy past the 14-day horizon")
    plan.assignments.sort(key=lambda a: (a.start, a.slot_id))
    return plan


# ---------- verification (used by the Chief Reviewer) ----------

def verify(v: VillageState, plan: VillagePlan, rules: dict) -> list[PlanIssue]:
    issues: list[PlanIssue] = []
    for a in plan.assignments:
        u = a.upgrade
        if u.kind == "hero" and rules["no_hero_any"]:
            issues.append(PlanIssue(severity="block", upgrade_id=u.id, message=f"{u.name}: your rule forbids hero upgrades"))
        if hero_down_in_war(a, v.war):
            sev = "block" if (rules["no_hero_war"] or v.war.type == "CWL") else "warn"
            issues.append(PlanIssue(severity=sev, upgrade_id=u.id,
                                    message=f"{u.name} would be upgrading on {v.war.type} war day "
                                            f"({iso(a.start)} to {iso(a.end)})"))
        if u.to_level > next(x.max_level for x in v.units if x.name == u.name and x.kind == u.kind):
            issues.append(PlanIssue(severity="block", upgrade_id=u.id, message=f"{u.name} is already max level"))
    # slot overlap check
    by_slot: dict[str, list[Assignment]] = {}
    for a in plan.assignments:
        if a.slot_id != "blacksmith":
            by_slot.setdefault(a.slot_id, []).append(a)
    for sid, xs in by_slot.items():
        xs.sort(key=lambda a: a.start)
        for p, q in zip(xs, xs[1:]):
            if q.start < p.end - 1:
                issues.append(PlanIssue(severity="block", upgrade_id=q.upgrade.id,
                                        message=f"{sid} double-booked: {p.upgrade.name} and {q.upgrade.name}"))
    busy_slots = {s.id: s.busy_until for s in v.builders}
    for a in plan.assignments:
        b = busy_slots.get(a.slot_id)
        if b and a.start < b - 1:
            issues.append(PlanIssue(severity="block", upgrade_id=a.upgrade.id,
                                    message=f"{a.slot_id} is busy until {iso(b)} but {a.upgrade.name} starts earlier"))
    if rules["offense_first"]:
        first_now = [a for a in plan.assignments if a.start <= v.now + 60 and a.slot_id.startswith("builder")]
        after_war = (v.war.start + DAY - 1) if v.war.start else None
        offense_left = [a for a in plan.assignments if a.upgrade.offense and a.upgrade.slot == "builder"
                        and a.start > v.now + 60 and not (after_war and a.start >= after_war)]
        if any(not a.upgrade.offense for a in first_now) and offense_left:
            issues.append(PlanIssue(severity="warn", message="rule 'offense first': a defense starts before an offense upgrade"))
    idle_now = [s.id for s in v.builders if not s.busy_until and not any(a.slot_id == s.id for a in plan.assignments)]
    if idle_now and not rules["keep_builder_free"]:
        issues.append(PlanIssue(severity="info", message=f"Idle builder(s) with no task: {', '.join(idle_now)}"))
    return issues
