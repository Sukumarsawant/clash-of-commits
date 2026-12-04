"""Scout Critic: checks the Scout's reading before anyone plans on it.

Deterministic part (always): `scout_check.review` compares the reading with what a base of this Town Hall must
have (counts, unlocks, level caps), fixes what is safe to fix (misread types, duplicates, extra buildings,
impossible levels), and scores how much of the base we trust. The base is then re-analysed with the fixes and
the per-defense intel (level, range, targets, dps, counter-profile) is reported.

Gemini part (only with a key and a screenshot): if the reading is poor, it sends the Scout back once for a
second look, with hints about what is missing. The better of the two readings is kept.
"""
from __future__ import annotations

from app import scout_check, vision
from app.analysis import SPOKEN, analyze

MAX_RESCOUTS = 1
KEY_TYPES = ("InfernoTower", "Scattershot", "Monolith", "EagleArtillery", "AirDefense", "XBow", "BombTower",
             "AirSweeper", "WizardTower")


def _intel_text(a) -> str:
    """One line per key defense type: how many, levels, range, what it hits, why it matters."""
    parts = []
    for t in KEY_TYPES:
        ds = [d for d in a.defenses if d.type == t]
        if not ds:
            continue
        lv = sorted({d.level for d in ds if d.level})
        est = any(d.level_source == "estimated" for d in ds)
        lv_txt = (f"lvl {'/'.join(map(str, lv))}" + ("~" if est else "")) if lv else "lvl ?"
        d0 = ds[0]
        prof = [p for p, on in (("splash", d0.splash), ("anti-tank", d0.anti_tank), ("pushback", d0.pushback)) if on]
        rng = f"{d0.range_min:g}-{d0.range_max:g}" if d0.range_min else f"{d0.range_max:g}"
        core = sum(d.covers_core for d in ds)
        parts.append(f"{len(ds)}x {SPOKEN.get(t, t)} {lv_txt}, range {rng}, hits {d0.targets}"
                     + (f", {', '.join(prof)}" if prof else "") + (f", {core} cover the core" if core else ""))
    return "; ".join(parts)


def run(state: dict, ctx) -> dict:
    layout = state["layout"]
    fixed, rep = scout_check.review(layout)
    first = state.get("first_reading")
    if first is not None:  # second look done: keep whichever reading is more complete
        rep.rescouted = True
        f_fixed, f_rep = scout_check.review(first)
        if f_rep.confidence > rep.confidence:
            ctx.say("Scout Critic", "critique", f"Second look was not better ({rep.confidence:.0%} vs "
                    f"{f_rep.confidence:.0%}); keeping the first reading.")
            fixed, rep = f_fixed, f_rep
            rep.rescouted = True
        else:
            ctx.say("Scout Critic", "critique", f"Second look is better ({rep.confidence:.0%} vs {f_rep.confidence:.0%}).")
            img = state.get("image")
            if img and state.get("rescout_raw"):
                vision.remember(img["bytes"], state["rescout_raw"])  # next scout of this image reuses it

    # one more look if the screenshot reading is poor and we can still ask
    if (not rep.trusted_source and rep.confidence < scout_check.RESCOUT_BELOW and state.get("image")
            and ctx.llm is not None and state.get("rescouts", 0) < MAX_RESCOUTS and not ctx.cancelled()):
        hint = scout_check.rescout_hint(rep, fixed.town_hall)
        if hint:
            ctx.say("Scout Critic", "critique",
                    f"REJECTED the reading: confidence {rep.confidence:.0%}. {hint}", rejected=True,
                    data={"scout_report": rep.model_dump()})
            return {"rescout_hint": hint, "rescouts": state.get("rescouts", 0) + 1}

    a = analyze(fixed)
    a.enemy = state.get("enemy") or (state.get("analysis").enemy if state.get("analysis") else None)
    a.scout_report = rep
    lines = [f"Reading confidence {rep.confidence:.0%}"
             + (" (layout given by you)" if rep.trusted_source else "")
             + f"; levels read for {rep.read_levels}, assumed typical TH{a.town_hall} levels for {rep.estimated_levels}."]
    if rep.fixes:
        lines.append("Fixed: " + "; ".join(rep.fixes[:5]) + ".")
    for i in rep.issues:
        lines.append(("Problem: " if i["severity"] == "block" else "Note: ") + i["message"] + ".")
    intel = _intel_text(a)
    if intel:
        lines.append("Defenses: " + intel + ".")
    ok = not any(i["severity"] == "block" for i in rep.issues)
    ctx.say("Scout Critic", "critique", ("APPROVED the reading. " if ok else "Reading has problems, planning anyway. ")
            + " ".join(lines), rejected=not ok,
            data={"layout": fixed.model_dump(), "analysis": a.model_dump(), "scout_report": rep.model_dump()})
    return {"layout": fixed, "analysis": a, "scout_report": rep, "first_reading": None}
