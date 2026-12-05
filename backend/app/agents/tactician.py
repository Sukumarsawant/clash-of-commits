"""Battle Tactician / Strategist.

1. The engine rates every owned troop against THIS base's defenses (composer.troop_fits: levels, ranges,
   splash / anti-tank / pushback, base shape, the attacker's troop levels from the API), composes armies around
   the best fits, and scores them together with the famous presets (one model for both). It proposes a
   shortlist with 1/2/3-star chances.
2. Gemini (round 0 only, to stay fast) acts as strategist: for each shortlisted tactic it picks the entry
   side, aims spells at specific enemy buildings (by index), writes base-specific steps and may nudge the
   estimate. Everything it returns is validated against the real layout before it is used; later
   critic rounds reuse those personalised plans without new LLM calls.
"""
from __future__ import annotations

import json

from app import composer, gamedata, tactics
from app.schemas import SIDES, Phase, SpellDrop

SHORTLIST = 4

SYSTEM = (
    "You are the attack strategist of a Clash of Clans war-planning team. You get the scouted enemy base "
    "(every building with index, type, level, tile position, range and what it targets), per-side threat, "
    "the enemy's heroes from the official API, the attacker's exact army, and candidate tactics scored by an "
    "engine. Candidates are famous presets or armies the engine composed for this base from troop_matchups "
    "(how each owned troop fares against these exact defenses). Personalise each candidate to THIS base: choose the entry side, aim each spell at a specific "
    "building index, and write short timed steps that name the actual buildings the way a player sees them "
    "on screen: type, level and where (e.g. 'Freeze the level-8 Inferno Tower in the core', 'King takes the "
    "Mortar on the right corner'). NEVER put tile coordinates or list indexes in step text: the player cannot "
    "see them. Keep the engine's order unless the base gives a concrete reason; never favour a "
    "tactic just because it is popular. confidence_shift is in [-0.5, 0.5] (logit units) and needs a reason "
    "in why_this_base. "
    "If a screenshot of the base is attached, LOOK at it: walls, compartments, gaps, where the outer buildings "
    "are (funnel material), and which side has open space. The building list lacks walls, so use the image for "
    "pathing and funnels, but only target buildings that are in the list (by index in the target fields). "
    "Steps must agree with the "
    "entry side you choose, and every key defense near the entry (Inferno, Scattershot, Eagle, Monolith, Air "
    "Defense for air) needs a spell, a hero ability or a step that deals with it. JSON only."
)


def _screenshot(state) -> tuple[bytes, str] | tuple[None, None]:
    """The scouted screenshot, small (fast), for the strategist to look at the real base (walls, funnels)."""
    img = state.get("image")
    if not img or not img.get("bytes"):
        return None, None
    try:
        from app.vision import shrink
        return shrink(img["bytes"], 1024)
    except Exception:
        return None, None


def _buildings(layout, a) -> list[dict]:
    intel = {d.i: d for d in a.defenses}
    out = []
    for i, d in enumerate(layout.defenses):
        row = {"i": i, "type": d.type, "level": d.level, "x": d.x, "y": d.y}
        if (k := intel.get(i)) is not None:
            row.update({"level": k.level, "level_estimated": k.level_source == "estimated", "targets": k.targets,
                        "range": [k.range_min, k.range_max], "dps": k.dps, "side": k.side,
                        "profile": [p for p, on in (("splash", k.splash), ("anti_tank", k.anti_tank),
                                                    ("pushback", k.pushback)) if on]})
        out.append(row)
    return out


def _army(armory) -> dict:
    lv = lambda u: f"{u.level}/{u.max_level}" if u.level and u.max_level else (u.level or "?")  # noqa: E731
    return {"town_hall": armory.town_hall, "camp_space": armory.capacity_troops, "spell_space": armory.capacity_spells,
            "heroes": {n: lv(u) for n, u in armory.heroes.items()},
            "troops": {n: lv(u) for n, u in armory.troops.items()},
            "spells": list(armory.spells), "sieges": list(armory.sieges),
            "fixed_army": armory.fixed_army}


def _prompt(state, scenarios, issues, fits) -> str:
    a, layout = state["analysis"], state["layout"]
    rep = a.scout_report
    return json.dumps({
        "enemy_api": a.enemy,
        "base": {"town_hall": a.town_hall, "air_bias": a.air_share, "weakest_side": a.weakest_side,
                 "side_threat_dps": a.sides, "core": a.core.model_dump(),
                 "clan_castle": a.cc.model_dump() if a.cc else None, "cc_central": a.cc_central,
                 "buildings": _buildings(layout, a)},
        "scouting": {"confidence": rep.confidence, "unseen": rep.missing} if rep else None,
        "troop_matchups": {f.name: {"score": f.score, "why": f.why[:3]}
                           for f in sorted(fits.values(), key=lambda f: -f.score)[:12]},
        "attacker": _army(state["armory"]),
        "candidates": [{"tactic_id": s.id, "name": s.name, "style": s.style, "engine_entry_side": s.entry_side,
                        "army": s.army, "spells": s.spells, "siege": s.siege, "heroes": s.heroes,
                        "p1": s.p1, "p2": s.p2, "p3": s.p3, "why": s.reasons[:6], "warnings": s.warnings}
                       for s in scenarios],
        "critic_issues": [i.model_dump() for i in issues],
        "sides": list(tactics.TAPPABLE_SIDES),
        "reply_format": {"ranking": ["tactic_id best first"], "plans": [{
            "tactic_id": "...", "entry_side": "one of sides", "why_this_base": "1-2 sentences",
            "confidence_shift": 0.0,
            "army": {"<owned troop name>": 0},          # optional: your own composition for THIS base
            "spells": {"<owned spell name>": 0},         # optional
            "spell_targets": [{"spell": "exact spell name from candidate spells", "building": 0, "t": 60, "why": "..."}],
            "steps": [{"t": 0, "text": "..."}]}]},
    })


def _apply_composition(sc, plan: dict, state) -> bool:
    """Accept the strategist's own army/spells only if every unit is owned and everything fits the camps."""
    arm = state["armory"]
    if arm.fixed_army is not None:  # custom army is used exactly as given
        return False
    t = tactics.find(sc.id, state.get("pool"))
    changed = False
    troops, tt = plan.get("army"), gamedata.troops()
    if isinstance(troops, dict) and troops:
        new = {n: int(c) for n, c in troops.items()
               if n in arm.troops and isinstance(c, (int, float)) and not isinstance(c, bool) and int(c) > 0}
        if new and t and all(c in new for c in t["core"]) and                 tactics.troop_housing(new) <= arm.capacity_troops and tactics.troop_housing(new) >= 0.8 * arm.capacity_troops:
            if new != sc.army:
                sc.army, sc.housing, changed = new, tactics.troop_housing(new), True
                sc.matchup = {n: f for n, f in state.get("fit_scores", {}).items() if n in new} or sc.matchup
    spells = plan.get("spells")
    if isinstance(spells, dict) and spells:
        new = {n: int(c) for n, c in spells.items() if n in arm.spells and isinstance(c, (int, float)) and int(c) > 0}
        if new and tactics.spell_housing(new) <= arm.capacity_spells and new != sc.spells:
            sc.spells, sc.spell_housing, changed = new, tactics.spell_housing(new), True
            sc.spell_drops = [d for d in sc.spell_drops if d.spell in new]
    return changed


def apply_strategy(sc, plan: dict, state) -> bool:
    """Validate one strategist plan against the real base/army and apply it. Returns True if used."""
    layout, a = state["layout"], state["analysis"]
    t = tactics.find(sc.id, state.get("pool"))
    used = False
    side = plan.get("entry_side")
    if side in tactics.TAPPABLE_SIDES and side != sc.entry_side and t:
        sc.entry_side = side
        sc.entry_point, sc.funnel, sc.phases, sc.spell_drops, sc.warnings = tactics.plan_geometry(t, a, sc.spells, side)
        used = True
    drops = []
    for d in plan.get("spell_targets") or []:
        if not isinstance(d, dict):
            continue
        i, spell = d.get("building"), d.get("spell")
        if spell in sc.spells and isinstance(i, int) and 0 <= i < len(layout.defenses):
            b = layout.defenses[i]
            lvl = f" lvl {b.level}" if b.level else ""
            drops.append(SpellDrop(spell=spell, x=b.x, y=b.y, t=int(min(max(d.get("t", 60), 0), 180)),
                                   why=str(d.get("why") or f"{spell} on {b.type}{lvl} ({b.x:.0f},{b.y:.0f})")[:140]))
    if drops:
        sc.spell_drops = drops
        used = True
    steps = [Phase(t=int(min(max(s.get("t", 0), 0), 180)), text=str(s["text"])[:220])
             for s in (plan.get("steps") or []) if isinstance(s, dict) and s.get("text")][:8]
    if len(steps) >= 3:
        sc.phases = sorted(steps, key=lambda p: p.t)
        used = True
    why = plan.get("why_this_base")
    if isinstance(why, str) and why.strip():
        sc.notes = why.strip()[:400]
        used = True
    used |= _apply_composition(sc, plan, state)
    shift = plan.get("confidence_shift")
    if isinstance(shift, (int, float)) and shift:
        shift = max(-0.5, min(0.5, float(shift)))
        sc.z = round(sc.z + shift, 3)
        sc.p1, sc.p2, sc.p3, _ = (round(v, 3) if isinstance(v, float) else v
                                  for v in tactics.probabilities(sc.z, sc.memory or {}))
        sc.reasons.append(f"{shift:+.2f} strategist: {sc.notes[:120] or 'base-specific adjustment'}")
    sc.personalized = used
    return used


def run(state: dict, ctx) -> dict:
    a = state["analysis"]
    rnd = state.get("round", 0)
    excluded = set(state.get("excluded", []))
    styles = set(state.get("excluded_styles", []))
    armory = state["armory"]
    fits = composer.troop_fits(a, armory)
    state["fit_scores"] = {n: f.base_fit for n, f in fits.items()}  # local: used by apply_strategy below
    pool = state.get("pool")
    if pool is None:  # presets + armies composed for this base, once per run
        pool = tactics.candidates(a, armory, fits)
        state["pool"] = pool
        if rnd == 0 and fits:
            ranked = sorted(fits.values(), key=lambda f: -f.score)
            best = [f for f in ranked if f.role == "main"][:3]
            worst = [f for f in reversed(ranked) if f.role == "main" and f.base_fit < 0][:2]
            txt = "Troop matchups vs this base: best " + " | ".join(f.summary() for f in best)
            if worst:
                txt += ". Countered here: " + " | ".join(f"{f.name} {f.base_fit:+.2f} ({f.why[0]})" for f in worst)
            custom = [t for t in pool if t.get("custom")]
            if custom:
                txt += ". Composed for this base: " + "; ".join(
                    f"{t['name']} ({', '.join(f'{n}x {u}' for u, n in t['army_ref'].items())})" for t in custom)
            ctx.say("Tactician", "thought", txt + ".",
                    data={"matchups": {f.name: {"score": f.score, "base_fit": f.base_fit, "why": f.why} for f in ranked}})
    scenarios = tactics.rank(a, armory, ctx.stats_fn, excluded, top=SHORTLIST, pool=pool, styles=styles)
    if not scenarios:
        ctx.say("Tactician", "proposal", "No tactic fits this army and these rules.", round=rnd)
        return {"scenarios": [], "pool": pool}

    strategy: dict = dict(state.get("strategy") or {})
    if rnd == 0:  # one Gemini call per scout; later rounds reuse it
        ctx.say("Tactician", "thought", f"Shortlist: {', '.join(s.name for s in scenarios)}. Personalising to this base…")
        shot, mime = _screenshot(state)
        reply = ctx.ask("Tactician", _prompt(state, scenarios, state.get("issues", []), fits), SYSTEM,
                        image=shot, mime=mime or "image/jpeg")
        if reply:
            for p in reply.get("plans") or []:
                if isinstance(p, dict) and isinstance(p.get("tactic_id"), str):
                    strategy[p["tactic_id"]] = p
            ranking = reply.get("ranking") if isinstance(reply.get("ranking"), list) else []
            order = [i for i in ranking if isinstance(i, str) and any(s.id == i for s in scenarios)]
            by_id = {s.id: s for s in scenarios}
            scenarios = [by_id[i] for i in dict.fromkeys(order)] + [s for s in scenarios if s.id not in order]
    for s in scenarios:
        if s.id in strategy:
            apply_strategy(s, strategy[s.id], state)
    scenarios = scenarios[:3]

    head = "Revised plan" if rnd else "Proposal"
    lines = [f"{i + 1}. {s.name} from {s.entry_side} (1★ {s.p1:.0%}, 2★ {s.p2:.0%}, 3★ {s.p3:.0%})"
             + (" [tailored]" if s.personalized else "") for i, s in enumerate(scenarios)]
    why = f" Dropped after critique: {', '.join(sorted(state.get('excluded', [])))}." if rnd else ""
    if styles:
        why += f" Skipping all {'/'.join(sorted(styles))} attacks."
    ctx.say("Tactician", "proposal", f"{head}: " + "; ".join(lines) + why, round=rnd,
            data={"scenarios": [s.model_dump() for s in scenarios]})
    return {"scenarios": scenarios, "strategy": strategy, "pool": pool}

