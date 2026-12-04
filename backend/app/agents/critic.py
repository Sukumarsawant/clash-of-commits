"""Critic: deterministic guardrail checks first, then an optional Gemini review. Rejects -> Tactician revises."""
from __future__ import annotations

import json

from app import config, guardrails
from app.schemas import Issue

SYSTEM = (
    "You are the Critic in a Clash of Clans attack-planning team. Check each plan for concrete problems: "
    "troops walking into trap-heavy gaps or kill zones without a Freeze, a funnel that will collapse, "
    "spells aimed at the wrong place, troops that these defenses counter (see troop_fit: negative = countered), "
    "key troops the attacker has at low level, and anything that breaks the player's rules. Famous presets and "
    "base-tailored armies are judged the same way. "
    "Only use severity 'block' for a specific, serious problem; otherwise 'warn'. At most 3 issues. JSON only."
)


def run(state: dict, ctx) -> dict:
    rnd = state.get("round", 0)
    scenarios = state.get("scenarios", [])
    if not scenarios:
        ctx.say("Critic", "critique", "Nothing to review: no viable plan.", round=rnd, rejected=True)
        return {"approved": False, "issues": [], "round": rnd + 1, "done": True}

    a, armory, rules = state["analysis"], state["armory"], state.get("rules", [])
    issues: list[Issue] = []
    for s in scenarios:
        stats = ctx.stats_fn(s.id, a.town_hall) if ctx.stats_fn else None
        issues += guardrails.check(s, a, armory, rules, stats)

    _, free_rules = guardrails.parse_rules(rules)
    llm = None if (rnd or not config.CRITIC_LLM) else ctx.ask("Critic", json.dumps({
        "player_rules": rules, "rules_needing_judgement": free_rules,
        "base": {"town_hall": a.town_hall, "anti_air_share": a.air_share, "cc_central": a.cc_central,
                 "key_threats": [{"type": t.type, "level": t.level, "x": t.x, "y": t.y} for t in a.key_threats],
                 "enemy_api": a.enemy,
                 "scouting": ({"confidence": a.scout_report.confidence, "unseen": a.scout_report.missing}
                              if a.scout_report else None)},
        "attacker_levels": {n: f"{u.level}/{u.max_level}" for n, u in armory.troops.items()
                            if u.level and u.max_level and any(n in s.army for s in scenarios)},
        "plans": [{"id": s.id, "name": s.name, "tailored": s.custom, "entry_side": s.entry_side, "army": s.army,
                   "spells": s.spells, "siege": s.siege, "troop_fit": s.matchup,
                   "spell_drops": [d.model_dump() for d in s.spell_drops], "warnings": s.warnings}
                  for s in scenarios],
        "already_found": [i.model_dump() for i in issues],
        "reply_format": {"issues": [{"scenario": "<id>", "severity": "block|warn", "message": "..."}]},
    }), SYSTEM)
    ids = {s.id for s in scenarios}
    raw_issues = (llm or {}).get("issues")
    for raw in (raw_issues if isinstance(raw_issues, list) else [])[:3]:
        try:
            iss = Issue(source="llm", **{k: raw[k] for k in ("scenario", "severity", "message")})
        except Exception:
            continue
        if iss.scenario in ids:
            issues.append(iss)

    blocked = sorted({i.scenario for i in issues if i.severity == "block"})
    warns = [i for i in issues if i.severity == "warn"]
    for s in scenarios:
        s.warnings = list(dict.fromkeys(s.warnings + [i.message for i in warns if i.scenario == s.id]))

    if blocked:
        msgs = "; ".join(f"{i.scenario}: {i.message}" for i in issues if i.severity == "block")
        last = rnd + 1 >= ctx.rounds
        ctx.say("Critic", "critique", f"REJECTED {', '.join(blocked)} — {msgs}", round=rnd, rejected=True,
                data={"issues": [i.model_dump() for i in issues]})
        if last:
            survivors = [s for s in scenarios if s.id not in blocked]
            return {"approved": bool(survivors), "scenarios": survivors, "issues": issues,
                    "round": rnd + 1, "done": True}
        # a style rule ("no air"/"no ground") rules out the whole style, not just these tactics
        parsed, _ = guardrails.parse_rules(rules)
        styles = {v for k, v in parsed if k == "style"} & {s.style for s in scenarios if s.id in blocked}
        return {"approved": False, "issues": issues, "round": rnd + 1,
                "excluded": sorted(set(state.get("excluded", [])) | set(blocked)),
                "excluded_styles": sorted(set(state.get("excluded_styles", [])) | styles)}

    ctx.say("Critic", "critique",
            f"APPROVED {len(scenarios)} plan(s)." + (f" Warnings: {len(warns)}." if warns else ""),
            round=rnd, data={"issues": [i.model_dump() for i in issues]})
    return {"approved": True, "issues": issues, "done": True}
