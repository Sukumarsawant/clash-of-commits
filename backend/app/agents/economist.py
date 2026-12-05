"""Economist: resources, builders and the upgrade sequence (with war timing).

Deterministic: `village.resource_status`, `village.builder_status`, `village.weights`, `village.sequence`.
Optional LLM: may reorder the first steps and add a short note per step. It can't add steps or change numbers."""
from __future__ import annotations

from datetime import datetime, timezone

from app import village as vg

SYSTEM = ("You are a Clash of Clans upgrade planner. You get a village summary and a scored upgrade queue. "
          "Reply JSON: {\"order\": [step ids, best first], \"notes\": {step id: one short sentence}}. "
          "Only use the given ids. Keep war timing in mind (heroes can't attack while upgrading).")


def run(state: dict, ctx) -> dict:
    v = state["village"]
    now = state.get("now") or datetime.now(timezone.utc)
    war = vg.normalize_war(v.war)
    res = vg.resource_status(v)
    builders = vg.builder_status(v, now)
    free = sum(not b.busy for b in builders)
    lab = vg.lab_status(v, now)
    rules = vg.parse_rules(v.rules + state.get("rules", []))
    rnd = state.get("round", 0)
    if rnd == 0:
        ctx.say("Economist", "thought", " ".join(r.note for r in res), mode="village",
                data={"resources": [r.model_dump() for r in res]})
        busy = ", ".join(f"#{b.id} on {b.task or 'an upgrade'} until {b.free_at}" for b in builders if b.busy)
        ctx.say("Economist", "thought", f"{free} of {len(builders)} builders free now." + (f" Busy: {busy}." if busy else ""),
                mode="village", data={"builders": [b.model_dump() for b in builders]})
        ctx.say("Economist", "thought", _situation(v, builders, lab, war, now), mode="village",
                data={"lab": lab.model_dump()})
    prog = vg.progress(v)
    w, why = vg.weights(v, prog, res, war, now, rules)
    excluded = set(state.get("excluded", []))
    steps = vg.sequence(v, now, war, w, res, builders, rules, excluded, lab=lab)

    reply = ctx.ask("Economist", _prompt(v, w, steps, war), SYSTEM) if steps else None
    if reply:
        ids = {s.id: s for s in steps}
        order = [i for i in reply.get("order", []) if isinstance(i, str) and i in ids]
        notes = reply.get("notes") if isinstance(reply.get("notes"), dict) else {}
        if order:  # validated reorder: unknown ids dropped, missing ones keep their engine order after
            rest = [s for s in steps if s.id not in order]
            steps = [ids[i] for i in dict.fromkeys(order)] + rest
            for n, s in enumerate(steps, 1):
                s.order = n
        for sid, note in notes.items():
            if sid in ids and isinstance(note, str):
                ids[sid].reasons.append("AI: " + note[:160])

    top = ", ".join(f"{s.building} {s.from_level}->{s.to_level}" for s in steps[:3])
    ctx.say("Economist", "proposal", f"Upgrade queue ({len(steps)} steps). First: {top}.", round=rnd, mode="village",
            data={"sequence": [s.model_dump() for s in steps], "weights": w, "weight_reasons": why})
    return {"resources": res, "builders": builders, "free_builders": free, "lab": lab, "war": war, "weights": w,
            "weight_reasons": why, "sequence": steps, "round": rnd + 1}


def _prompt(v, w, steps, war) -> str:
    lines = [f"TH{v.town_hall}. Resources {v.resources}. Category weights {w}. War: {war.type} battle {war.battle_start}."]
    for s in steps:
        lines.append(f"{s.id}: {s.building} {s.from_level}->{s.to_level}, {s.cost} {s.resource}, {s.hours}h, "
                     f"ends {s.end}, war: {s.war_impact}, score {s.score}")
    return "\n".join(lines)


def _situation(v, builders, lab, war, now) -> str:
    """One line of what the planner sees right now: lab, builders about to free up, war day, heroes at risk."""
    parts = ["Laboratory idle: research should start now." if lab.idle
             else f"Laboratory busy until {lab.free_at[5:16].replace('T', ' ')} UTC ({lab.task})."]
    soon = [b for b in builders if b.busy and (vg.parse_time(b.free_at) - now).total_seconds() <= 6 * 3600]
    if soon:
        hrs = max((vg.parse_time(b.free_at) - now).total_seconds() / 3600 for b in soon)
        parts.append(f"{len(soon)} builder{'s' if len(soon) > 1 else ''} finishing within {hrs:.0f}h.")
    free = sum(not b.busy for b in builders)
    if free:
        parts.append(f"{free} builder{'s' if free > 1 else ''} free now.")
    battle = vg.parse_time(war.battle_start)
    if war.type != "none" and battle:
        parts.append(f"{war.type} attacks start {war.battle_start[5:16].replace('T', ' ')} UTC "
                     f"({(battle - now).total_seconds() / 3600:.0f}h): heroes can't be upgrading then, "
                     "defense upgrades should finish before.")
    else:
        parts.append("No war scheduled.")
    return " ".join(parts)
