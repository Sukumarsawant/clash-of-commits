"""Scout: identifies the enemy (official API), reads the base (Gemini vision) and maps the threats.

Gemini gets the screenshot plus the API facts we already have (enemy TH + heroes, or the war roster so
it can tell us which enemy this is). The API's Town Hall level always wins over a visual guess.
"""
from __future__ import annotations

from app import enemy as enemy_mod
from app import vision
from app.analysis import analyze
from app.llm import LLMError


def _context(enemy: dict | None, roster: dict | None) -> str:
    if enemy:
        heroes = ", ".join(f"{h['name']} {h['level']}/{h['max_level']}" for h in enemy.get("heroes", []))
        return f"Enemy player {enemy.get('name')} is Town Hall {enemy.get('town_hall')}; heroes: {heroes or 'none'}."
    return enemy_mod.roster_hint(roster)


def _identify(state: dict, ctx, meta: dict) -> dict | None:
    """Match what Gemini read (name / map number) to the war roster, then fetch that enemy's profile."""
    roster = state.get("roster")
    if not roster or ctx.fetch_player is None:
        return None
    m = enemy_mod.match(roster, meta.get("enemy_name"), meta.get("map_position"))
    if not m:
        ctx.say("Scout", "thought", f"Could not match the enemy on screen ({meta.get('enemy_name') or 'no name read'}"
                f", #{meta.get('map_position') or '?'}) to the {roster['kind']} roster; using the screenshot only.")
        return None
    try:
        e = enemy_mod.summarize(ctx.fetch_player(m["tag"]))
    except Exception as exc:  # API down / key IP mismatch: carry on without it
        ctx.say("Scout", "thought", f"Enemy is {m['name']} (#{m['map_position']}) but the API call failed: {exc}")
        return None
    ctx.say("Scout", "thought", f"Enemy identified from the {roster['kind']} roster: {e['name']} {e['tag']} "
            f"(map #{m['map_position']}), TH{e['town_hall']}.")
    return e


def run(state: dict, ctx) -> dict:
    layout = state.get("layout")
    enemy = state.get("enemy")
    extra: dict = {}
    hint = state.get("rescout_hint")
    if hint and state.get("image") and ctx.llm is not None:  # second look, asked for by the Scout Critic
        img = state["image"]
        ctx.say("Scout", "thought", "Scout Critic asked for a second look: re-reading the screenshot with its hints…")
        try:
            new, meta = vision.read_base_full(img["bytes"], img["mime"], ctx.llm, name=img["name"],
                                              fallback_th=layout.town_hall, use_cache=False,
                                              context=(_context(enemy, state.get("roster")) + " " + hint).strip())
        except (LLMError, vision.VisionError) as exc:  # keep the first reading
            ctx.say("Scout", "thought", f"Second look failed ({exc}); keeping the first reading.")
            return {"rescout_hint": None, "rescouted": True, "rescout_raw": None}
        new.calibration = new.calibration or layout.calibration
        new.town_hall = layout.town_hall  # already settled (API wins over a visual guess)
        ctx.say("Scout", "thought", f"Second look: {len(new.defenses)} buildings (first look: {len(layout.defenses)}).")
        return {"layout": new, "rescout_hint": None, "rescouted": True, "rescout_raw": meta.get("raw"),
                "first_reading": layout}

    for note in state.get("pre_notes") or []:
        ctx.say("Scout", "thought", note)
    if enemy:
        ctx.say("Scout", "thought", "Enemy from the API: " + _context(enemy, None))
    elif state.get("roster"):
        r = state["roster"]
        ctx.say("Scout", "thought", f"Fetched the {r['kind']} roster vs {r.get('enemy_clan')} "
                f"({len(r['members'])} enemies) from the API to identify the base.")

    if layout is None:
        img = state["image"]
        if ctx.llm is None:
            raise RuntimeError("reading a screenshot needs an AI key: LLM1_API_KEY or GEMINI_API_KEY (or give a layout JSON)")
        ctx.say("Scout", "thought", f"Reading screenshot {img['name']} with Gemini vision…")
        try:
            layout, meta = vision.read_base_full(img["bytes"], img["mime"], ctx.llm, name=img["name"],
                                                 fallback_th=(enemy or {}).get("town_hall") or state.get("defender_th"),
                                                 context=_context(enemy, state.get("roster")))
        except (LLMError, vision.VisionError) as exc:
            raise RuntimeError(f"vision failed: {exc}") from exc
        if meta.get("cached"):
            ctx.say("Scout", "thought", "Same screenshot as before: reused the earlier reading (no Gemini call).")
        enemy = enemy or _identify(state, ctx, meta)
        levels = sum(1 for d in layout.defenses if d.level)
        low = [d for d in layout.defenses if d.confidence < 0.5]
        framing = vision.framing_report(layout)
        ctx.say("Scout", "thought",
                f"Detected {len(layout.defenses)} buildings ({levels} with a level read); {len(low)} low-confidence. "
                f"Village fills {framing['zoom_fill']}x screen height.")
        for w in framing["warnings"]:
            ctx.say("Scout", "thought", "Capture check: " + w)
        extra["framing"] = framing

    if enemy and enemy.get("town_hall") and enemy["town_hall"] != layout.town_hall:
        ctx.say("Scout", "thought", f"Town Hall from API is {enemy['town_hall']} (screenshot said {layout.town_hall}); using the API.")
        layout.town_hall = enemy["town_hall"]

    a = analyze(layout)
    a.enemy = enemy
    top = sorted(a.key_threats, key=lambda t: -t.dps)[:6]
    threat_txt = ", ".join(f"{t.type}{' L' + str(t.level) if t.level else ''}@({t.x:.0f},{t.y:.0f})" for t in top) or "none"
    cc_txt = "none seen"
    if a.cc:
        cc_txt = f"({a.cc.x:.0f},{a.cc.y:.0f}), {'central, hard to lure' if a.cc_central else 'off-centre, lureable'}"
    ctx.say("Scout", "thought",
            f"TH{a.town_hall} base, {sum(a.counts.values())} buildings. Air bias {a.air_share:.0%} "
            f"(typical ~66%: {'leans anti-air' if a.air_share > 0.66 else 'leans anti-ground'}). "
            f"Weakest side vs air: {a.weakest_side['air']}, vs ground: {a.weakest_side['ground']}. "
            f"Key threats: {threat_txt}. Clan Castle: {cc_txt}.",
            data={"layout": layout.model_dump(), "analysis": a.model_dump()})
    if a.unknown_types:
        ctx.say("Scout", "thought", "Unknown building types ignored: " + ", ".join(a.unknown_types))
    return {"layout": layout, "analysis": a, "enemy": enemy, **extra}
