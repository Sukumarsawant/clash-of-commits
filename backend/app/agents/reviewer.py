"""Chief Reviewer: writes the plain-English briefing and saves the run to memory."""
from __future__ import annotations

import json

from app import memory

SYSTEM = (
    "You are the Chief Reviewer of a Clash of Clans war room. Write a short, plain-English battle "
    "briefing (max 120 words) for the player from the approved plan. JSON only."
)


def _template(s, alts) -> str:
    army = ", ".join(f"{n}x {k}" for k, n in s.army.items())
    spells = ", ".join(f"{n}x {k.replace(' Spell', '')}" for k, n in s.spells.items())
    steps = " ".join(f"[{p.t}s] {p.text}" for p in s.phases[:4])
    out = (f"Go with {s.name} from the {s.entry_side} side: about {s.p3:.0%} for 3 stars, "
           f"{s.p2:.0%} for 2+. Army: {army}. Spells: {spells}."
           + (f" Siege: {s.siege}." if s.siege else "") + f" {steps}")
    if s.warnings:
        out += " Watch out: " + "; ".join(s.warnings[:3]) + "."
    if alts:
        out += " Backup: " + ", ".join(f"{x.name} ({x.p3:.0%})" for x in alts) + "."
    return out


def run(state: dict, ctx) -> dict:
    scenarios = state.get("scenarios", [])
    layout, a, armory = state["layout"], state["analysis"], state["armory"]
    if not scenarios or not state.get("approved"):
        briefing = "No approved plan. Change the army or the rules and run again."
    else:
        best, alts = scenarios[0], scenarios[1:]
        briefing = _template(best, alts)
        llm = ctx.ask("Reviewer", json.dumps({
            "plan": best.model_dump(include={"name", "entry_side", "army", "spells", "siege", "heroes",
                                             "phases", "p3", "p2", "warnings", "notes"}),
            "alternatives": [x.name for x in alts], "reply_format": {"briefing": "..."}}), SYSTEM)
        if llm and isinstance(llm.get("briefing"), str):
            briefing = llm["briefing"][:1200]

    run_id = memory.save_run(
        base_name=layout.name, defender_th=a.town_hall,
        attacker=armory.tag or armory.name or armory.source, attacker_th=armory.town_hall,
        approved=bool(state.get("approved")), rules=state.get("rules", []), briefing=briefing,
        layout=layout.model_dump(),
        analysis_summary={"air_share": a.air_share, "weakest_side": a.weakest_side, "counts": a.counts},
        scenarios=[s.model_dump() for s in scenarios])
    ctx.say("Reviewer", "verdict", briefing, round=state.get("round", 0),
            data={"run_id": run_id, "approved": bool(state.get("approved"))})
    return {"briefing": briefing, "run_id": run_id}
