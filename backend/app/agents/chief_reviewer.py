"""Chief Reviewer (village mode): verifies the economist's schedule, rejects rule or war-day violations,
then presents the plain-English progression briefing and saves it to memory."""
from __future__ import annotations

from app import economy, memory

AGENT = "Chief Reviewer"


def _briefing(v: economy.VillageState, plan: economy.VillagePlan, warns: list[economy.PlanIssue]) -> str:
    now = [a for a in plan.assignments if a.start <= v.now + 60]
    parts = []
    if now:
        parts.append("Start now: " + "; ".join(f"{a.upgrade.name} to {a.upgrade.to_level} ({a.slot_id})" for a in now[:6]) + ".")
    nxt = [a for a in plan.assignments if a.start > v.now + 60][:3]
    if nxt:
        parts.append("Then: " + "; ".join(
            f"{a.upgrade.name} when {a.slot_id} frees in {(a.start - v.now) / 3600:.0f}h" for a in nxt) + ".")
    if v.war.start:
        heroes_ok = not any(economy.hero_down_in_war(a, v.war) for a in plan.assignments)
        parts.append(f"{v.war.type} war {economy.iso(v.war.start)}: "
                     + ("all heroes will be ready." if heroes_ok else "a hero will be down, see warnings."))
    if plan.magic:
        parts.append(" ".join(plan.magic[:2]))
    if plan.loot:
        parts.append(" ".join(plan.loot[:2]))
    if warns:
        parts.append("Watch out: " + "; ".join(w.message for w in warns[:3]) + ".")
    parts.append("Times are estimates; check the in-game timer before you start.")
    return " ".join(parts)


def run(state: dict, ctx) -> dict:
    v: economy.VillageState = state["village"]
    plan: economy.VillagePlan = state["plan"]
    rnd = state.get("round", 0)
    rules = economy.parse_rules(v.rules)
    issues = economy.verify(v, plan, rules)
    blocks = [i for i in issues if i.severity == "block"]
    warns = [i for i in issues if i.severity == "warn"]

    if blocks and rnd + 1 < ctx.rounds:
        ctx.say(AGENT, "critique", "Rejected:\n" + "\n".join(f"  ✗ {i.message}" for i in blocks), mode="village",
                round=rnd, rejected=True, data={"issues": [i.model_dump() for i in issues]})
        excluded = sorted(set(state.get("excluded") or []) | {i.upgrade_id for i in blocks if i.upgrade_id})
        return {"approved": False, "round": rnd + 1, "excluded": excluded, "issues": [i.model_dump() for i in issues]}

    approved = not blocks
    if approved:
        msg = "Approved. " + (f"{len(warns)} warning(s): " + "; ".join(w.message for w in warns) if warns
                              else "No rule or war-schedule conflicts found.")
    else:
        msg = "Out of revision rounds; showing the plan with unresolved problems: " + "; ".join(b.message for b in blocks)
    for i in issues:
        if i.severity == "info":
            msg += f" Note: {i.message}."
    ctx.say(AGENT, "critique", msg, mode="village", round=rnd, rejected=not approved)

    briefing = _briefing(v, plan, warns + blocks)
    pid = memory.save_village_plan(tag=v.tag or v.name, town_hall=v.town_hall, approved=approved, rules=v.rules,
                                   briefing=briefing, levels={u.name: u.level for u in v.units},
                                   plan=plan.model_dump())
    ctx.say(AGENT, "verdict", briefing, mode="village", round=rnd, data={"plan_id": pid, "approved": approved})
    return {"approved": approved, "done": True, "briefing": briefing, "plan_id": pid,
            "issues": [i.model_dump() for i in issues]}
