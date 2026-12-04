"""Upgrade & Economy agent: proposes a builder / Laboratory / Blacksmith schedule; revises on Chief Reviewer rejection."""
from __future__ import annotations

import json

from app import economy

AGENT = "Economist"
SYSTEM = (
    "You are the Upgrade & Economy agent for a Clash of Clans village. You get scored upgrade candidates "
    "(with reasons), the war schedule, the player's rules and magic items. Re-rank the candidate ids for the "
    "best long-term progression and war readiness. Never invent ids. Reply JSON: "
    '{"order": ["<id>", ...], "note": "<one sentence why>"}'
)


def _fmt(a: economy.Assignment, now: float) -> str:
    u = a.upgrade
    when = "now" if a.start <= now + 60 else f"in {(a.start - now) / 3600:.0f}h"
    dur = "instant (ore)" if u.slot == "blacksmith" else f"~{(a.end - a.start) / 86400:.1f}d"
    return f"{u.name} {u.from_level}→{u.to_level} on {a.slot_id} {when}, {dur}" + (f" [{a.boost}]" if a.boost else "")


def run(state: dict, ctx) -> dict:
    v: economy.VillageState = state["village"]
    rnd = state.get("round", 0)
    rules = economy.parse_rules(v.rules)
    exclude = set(state.get("excluded") or [])
    cands = economy.candidates(v, rules, state.get("failed_units"))
    if not cands:
        ctx.say(AGENT, "proposal", "Everything is maxed for this Town Hall: upgrade the Town Hall next.", mode="village",
                round=rnd)
        return {"plan": economy.VillagePlan(), "candidates": []}

    note = state.get("llm_note")
    if rnd == 0 and ctx.llm is not None:
        top = cands[:14]
        out = ctx.ask(AGENT, json.dumps({
            "town_hall": v.town_hall, "rules": v.rules, "war": {"type": v.war.type, "start": economy.iso(v.war.start)},
            "magic_items": v.magic_items, "resources": v.resources,
            "candidates": [{"id": c.id, "level": f"{c.from_level}->{c.to_level}", "slot": c.slot, "hours": c.hours,
                            "score": c.score, "reasons": c.reasons} for c in top]}), SYSTEM)
        order = [i for i in (out or {}).get("order", []) if isinstance(i, str)]
        known = {c.id: c for c in top}
        if order and all(i in known for i in order):
            rest = [c for c in cands if c.id not in order]
            for k, i in enumerate(order):  # keep deterministic scores visible but follow the model's order
                known[i].reasons.append(f"AI re-rank #{k + 1}")
            cands = [known[i] for i in order] + rest
            note = str((out or {}).get("note", ""))[:240] or None

    if exclude:
        ctx.say(AGENT, "thought", "Revising: dropping or moving " + ", ".join(sorted(exclude)) + ".",
                mode="village", round=rnd)
    plan = economy.schedule(v, cands, exclude=exclude, rules=rules)
    now_list = [a for a in plan.assignments if a.start <= v.now + 60]
    later = [a for a in plan.assignments if a.start > v.now + 60]
    lines = ["Start now:"] + [f"  • {_fmt(a, v.now)} — {a.upgrade.reasons[0]}" for a in now_list[:8]]
    if later:
        lines += ["Queued next:"] + [f"  • {_fmt(a, v.now)}" for a in later[:6]]
    for s in plan.skipped[:4]:
        lines.append(f"Held back: {s['name']} ({s['why']})")
    lines += [f"Magic: {m}" for m in plan.magic] + [f"Loot: {m}" for m in plan.loot]
    if note:
        lines.append(f"AI note: {note}")
    ctx.say(AGENT, "proposal", "\n".join(lines), mode="village", round=rnd,
            data={"plan": plan.model_dump()})
    return {"plan": plan, "candidates": [c.model_dump() for c in cands[:20]], "llm_note": note}
