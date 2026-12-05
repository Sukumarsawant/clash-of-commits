"""Chief Reviewer: writes the plain-English briefing and saves the run to memory.

No LLM call here (speed): the strategist already wrote the base-specific reasoning, the reviewer
assembles the final briefing from the approved, validated plan.
"""
from __future__ import annotations

from app import deploy, memory


def _briefing(s, alts, enemy: dict | None, scout=None) -> str:
    army = ", ".join(f"{n}x {k}" for k, n in s.army.items())
    spells = ", ".join(f"{n}x {k.replace(' Spell', '')}" for k, n in s.spells.items())
    steps = " ".join(f"[{p.t}s] {p.text}" for p in s.phases[:4])
    who = f" vs {enemy['name']} (TH{enemy['town_hall']})" if enemy and enemy.get("name") else ""
    kind = "an army built for this base" if s.custom else "a proven preset"
    out = (f"Go with {s.name} ({kind}){who} from the {s.entry_side} side. Chances: 1 star {s.p1:.0%}, "
           f"2 stars {s.p2:.0%}, 3 stars {s.p3:.0%}. Train: {army}. Spells: {spells}."
           + (f" Siege: {s.siege}." if s.siege else ""))
    if s.notes:
        out += f" Why for this base: {s.notes}"
    good = sorted(((f, n) for n, f in s.matchup.items() if f > 0.3), reverse=True)[:2]
    if good:
        out += " Best matchups: " + ", ".join(f"{n} ({f:+.1f})" for f, n in good) + "."
    if scout is not None and not scout.trusted_source and scout.confidence < 0.75:
        out += f" Scouting confidence {scout.confidence:.0%}: some defenses may be unseen."
    out += f" {steps}"
    if s.warnings:
        out += " Watch out: " + "; ".join(s.warnings[:3]) + "."
    if alts:
        out += " Backup: " + ", ".join(f"{x.name} ({x.p3:.0%} 3★)" for x in alts) + "."
    return out


def run(state: dict, ctx) -> dict:
    scenarios = state.get("scenarios", [])
    layout, a, armory = state["layout"], state["analysis"], state["armory"]
    if not scenarios or not state.get("approved"):
        briefing = "No approved plan. Change the army or the rules and run again."
    else:
        briefing = _briefing(scenarios[0], scenarios[1:], a.enemy, a.scout_report)
    for s in scenarios:  # who/where/when script, used later by START ATTACK
        s.deploy = deploy.make_safe(deploy.build(s, a), layout, a.core, s.entry_side)

    run_id = memory.save_run(
        base_name=layout.name, defender_th=a.town_hall,
        attacker=armory.tag or armory.name or armory.source, attacker_th=armory.town_hall,
        approved=bool(state.get("approved")), rules=state.get("rules", []), briefing=briefing,
        layout=layout.model_dump(),
        analysis_summary={"air_share": a.air_share, "weakest_side": a.weakest_side, "counts": a.counts,
                          "scout_report": a.scout_report.model_dump() if a.scout_report else None,
                          "enemy": a.enemy, "attacker": armory.model_dump(),
                          "rules": state.get("rules", [])},
        scenarios=[s.model_dump() for s in scenarios])
    ctx.say("Reviewer", "verdict", briefing, round=state.get("round", 0),
            data={"run_id": run_id, "approved": bool(state.get("approved"))})
    return {"briefing": briefing, "run_id": run_id}
