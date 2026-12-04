"""Battle Tactician: ranks preloaded tactics for this base + army; Gemini may reorder and add advice."""
from __future__ import annotations

import json

from app import tactics

SYSTEM = (
    "You are the Battle Tactician in a Clash of Clans attack-planning team. You get a scouted base "
    "summary and candidate plans that a scoring engine produced. Re-rank them if the base calls for it "
    "and add one or two concrete sentences of advice per plan that refer to building positions. "
    "Address every critic issue you are given. Reply with JSON only."
)


def _summary(a) -> dict:
    return {
        "town_hall": a.town_hall, "anti_air_share": a.air_share, "weakest_side": a.weakest_side,
        "clan_castle": a.cc.model_dump() if a.cc else None, "cc_central": a.cc_central,
        "key_threats": [{"type": t.type, "x": t.x, "y": t.y} for t in a.key_threats],
    }


def run(state: dict, ctx) -> dict:
    a = state["analysis"]
    rnd = state.get("round", 0)
    excluded = set(state.get("excluded", []))
    styles = set(state.get("excluded_styles", []))
    excluded |= {t["id"] for t in tactics.gamedata.tactics() if t["style"] in styles}
    scenarios = tactics.rank(a, state["armory"], ctx.stats_fn, excluded)
    if not scenarios:
        ctx.say("Tactician", "proposal", "No tactic in the library fits this army and these rules.", round=rnd)
        return {"scenarios": []}

    issues = [i for i in state.get("issues", [])]
    llm = ctx.ask("Tactician", json.dumps({
        "base": _summary(a),
        "candidates": [{"id": s.id, "name": s.name, "p3": s.p3, "p2": s.p2, "entry_side": s.entry_side,
                        "army": s.army, "spells": s.spells, "warnings": s.warnings} for s in scenarios],
        "critic_issues": [i.model_dump() for i in issues],
        "reply_format": {"ranking": ["candidate ids, best first"], "notes": {"<id>": "advice"}},
    }), SYSTEM)
    if llm:
        order = [i for i in llm.get("ranking", []) if any(s.id == i for s in scenarios)]
        by_id = {s.id: s for s in scenarios}
        scenarios = [by_id[i] for i in order] + [s for s in scenarios if s.id not in order]
        for s in scenarios:
            note = (llm.get("notes") or {}).get(s.id)
            if isinstance(note, str):
                s.notes = note[:400]

    head = "Revised plan" if rnd else "Proposal"
    lines = [f"{i + 1}. {s.name} from {s.entry_side} (3★ {s.p3:.0%}, 2★+ {s.p2:.0%})" for i, s in enumerate(scenarios)]
    why = f" Dropped after critique: {', '.join(sorted(state.get('excluded', [])))}." if rnd else ""
    if styles:
        why += f" Skipping all {'/'.join(sorted(styles))} attacks."
    ctx.say("Tactician", "proposal", f"{head}: " + "; ".join(lines) + why, round=rnd,
            data={"scenarios": [s.model_dump() for s in scenarios]})
    return {"scenarios": scenarios}
