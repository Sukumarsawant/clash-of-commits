"""Scout: reads the base (Gemini vision for screenshots) and maps the threats."""
from __future__ import annotations

from app import vision
from app.analysis import analyze
from app.llm import LLMError


def run(state: dict, ctx) -> dict:
    layout = state.get("layout")
    if layout is None:
        img = state["image"]
        if ctx.llm is None:
            raise RuntimeError("reading a screenshot needs GEMINI_API_KEY (or give a layout JSON)")
        ctx.say("Scout", "thought", f"Reading screenshot {img['name']} with Gemini vision...")
        try:
            layout = vision.read_base(img["bytes"], img["mime"], ctx.llm, name=img["name"],
                                      fallback_th=state.get("defender_th"))
        except (LLMError, vision.VisionError) as exc:
            raise RuntimeError(f"vision failed: {exc}") from exc
        low = [d for d in layout.defenses if d.confidence < 0.5]
        ctx.say("Scout", "thought",
                f"Detected {len(layout.defenses)} buildings (TH{layout.town_hall}); "
                f"{len(low)} low-confidence. Tile size {layout.calibration.tile_w:.1f}px.")

    a = analyze(layout)
    top = sorted(a.key_threats, key=lambda t: -t.dps)[:6]
    threat_txt = ", ".join(f"{t.type}@({t.x:.0f},{t.y:.0f})" for t in top) or "none"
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
    return {"layout": layout, "analysis": a}
