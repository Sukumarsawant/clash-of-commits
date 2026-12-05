"""Chief Reviewer (village): checks the upgrade queue against the player's rules, the war schedule,
storage caps and coverage. Blocking issues send the queue back to the Economist without the offending steps."""
from __future__ import annotations

from app import village as vg
from app.schemas import Issue, VillagePlan

MAX_ROUNDS = 3


def check(state: dict) -> list[Issue]:
    v, war, steps = state["village"], state["war"], state["sequence"]
    rules = vg.parse_rules(v.rules + state.get("rules", []))
    caps = {r.resource: r.cap for r in state["resources"]}
    issues: list[Issue] = []
    for s in steps:
        if s.category == "hero" and s.war_impact == "hero_unavailable" and war.type != "none":
            issues.append(Issue(scenario=s.id, severity="block",
                                message=f"{s.building} would be upgrading during the {war.type} attacks ({s.war_note})"))
        if s.cost > caps.get(s.resource, 1 << 62):
            issues.append(Issue(scenario=s.id, severity="block",
                                message=f"{s.building} costs more {s.resource} than your storages hold"))
        if s.category == "townhall" and state["weights"].get("townhall", 0) < 1:
            issues.append(Issue(scenario=s.id, severity="block",
                                message="Town Hall upgrade would rush the base: finish this TH first"))
    cov = state.get("coverage")
    if cov and (cov.air_pct < 100 or cov.ground_pct < 100):
        issues.append(Issue(scenario="placement", severity="warn",
                            message=f"{len(cov.uncovered_air)} tiles without air and {len(cov.uncovered_ground)} "
                                    f"without ground coverage: not enough defenses at this TH to reach them"))
    if cov and cov.buildings_protected_pct < 95:
        issues.append(Issue(scenario="placement", severity="warn",
                            message=f"only {cov.buildings_protected_pct:.0f}% of buildings are reached by >=1 air and "
                                    f">=2 ground defenses (weak: {', '.join(sorted(set(cov.weak_buildings))[:5])})"))
    lab = state.get("lab")
    if lab is not None and lab.idle and not any(s.slot == "lab" and s.affordable_now for s in steps):
        issues.append(Issue(scenario="lab", severity="warn",
                            message="the Laboratory is idle but no research can start now (nothing affordable or "
                                    "every troop is maxed): idle lab time is wasted"))
    for r in state["resources"]:
        if r.status in ("full", "near_full") and not any(s.resource == r.resource for s in steps[:max(1, state["free_builders"])]):
            issues.append(Issue(scenario="resources", severity="warn",
                                message=f"{r.resource} is {r.fill:.0%} full but no upgrade starting now spends it"))
    battle = vg.parse_time(war.battle_start)
    for b in v.buildings:
        until = vg.parse_time(b.upgrading_until)
        if battle and until and until > battle:
            issues.append(Issue(scenario=b.type, severity="warn",
                                message=f"{b.type} is still upgrading at battle day: it defends at its old level in this war"))
    return issues


def run(state: dict, ctx) -> dict:
    issues = check(state)
    blocks = [i for i in issues if i.severity == "block"]
    rnd = state.get("round", 1)
    for i in issues:
        ctx.say("Chief Reviewer", "critique", f"[{i.severity}] {i.scenario}: {i.message}", round=rnd, mode="village",
                rejected=i.severity == "block")
    if blocks and rnd < MAX_ROUNDS:
        excluded = list(state.get("excluded", [])) + [i.scenario for i in blocks]
        ctx.say("Chief Reviewer", "verdict", f"Rejected {len(blocks)} step(s); Economist, plan again without them.",
                round=rnd, mode="village", rejected=True)
        return {"issues": issues, "excluded": excluded, "approved": False}
    seq = [s for s in state["sequence"] if s.id not in {i.scenario for i in blocks}]
    for n, s in enumerate(seq, 1):
        s.order = n
    plan = VillagePlan(
        town_hall=state["village"].town_hall, resources=state["resources"], builders=state["builders"],
        free_builders=state["free_builders"], lab=state.get("lab"), war=state["war"], weights=state["weights"],
        weight_reasons=state["weight_reasons"], sequence=seq, placement=state["placement"],
        coverage=state["coverage"], current_coverage=state.get("current_coverage"), issues=issues)
    plan.briefing = briefing(plan)
    ctx.say("Chief Reviewer", "verdict", plan.briefing, round=rnd, mode="village", data={"approved": True})
    return {"issues": issues, "approved": True, "plan": plan, "sequence": seq}


def briefing(p: VillagePlan) -> str:
    res = ", ".join(f"{r.resource.replace('_', ' ')} {r.fill:.0%}" for r in p.resources)
    out = f"TH{p.town_hall}: storages {res}. {p.free_builders} of {len(p.builders)} builders free."
    now = [s for s in p.sequence if s.affordable_now and s.slot == "builder"][:max(1, p.free_builders)]
    if p.lab is not None:
        lab_now = next((s for s in p.sequence if s.slot == "lab" and s.affordable_now), None)
        if p.lab.idle and lab_now:
            out += f" Lab is idle: start {lab_now.building} {lab_now.from_level}->{lab_now.to_level} now."
        elif p.lab.idle:
            out += " Lab is idle but nothing is researchable now."
    if now:
        out += " Start now: " + "; ".join(f"{s.building} {s.from_level}->{s.to_level} (builder {s.builder}, "
                                         f"{s.hours / 24:.1f}d)" for s in now) + "."
    if p.war.type != "none":
        ready = [s.building for s in p.sequence if s.war_impact == "ready_for_war"]
        out += f" {p.war.type} attacks start {p.war.battle_start}."
        if ready:
            out += " Ready in time for the war base: " + ", ".join(dict.fromkeys(ready)) + "."
    if p.coverage:
        out += f" Recommended layout covers {p.coverage.air_pct:.0f}% air / {p.coverage.ground_pct:.0f}% ground."
    return out
