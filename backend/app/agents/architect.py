"""Architect: where every building goes, so that every base tile is covered by air AND ground defense.

Deterministic only (positions must never come from the LLM, AGENTS.md rule 1)."""
from __future__ import annotations

from app import village as vg


def run(state: dict, ctx) -> dict:
    v = state["village"]
    placed, cov = vg.place(v)

    current = None
    positioned = [b for b in v.buildings if b.x is not None and b.y is not None]
    if positioned:
        current = vg.coverage([(b.type, b.x, b.y) for b in positioned], v.town_hall)
        ctx.say("Architect", "thought",
                f"Your current layout: air {current.air_pct:.0f}% / ground {current.ground_pct:.0f}% of base tiles "
                f"covered ({len(current.uncovered_air)} tiles with no air defense, "
                f"{len(current.uncovered_ground)} with no ground defense).", mode="village")
    ctx.say("Architect", "proposal",
            f"Placed {len(placed)} buildings in rings around the TH{v.town_hall}. Coverage of {cov.tiles} base tiles: "
            f"air {cov.air_pct:.0f}%, ground {cov.ground_pct:.0f}%; {cov.buildings_protected_pct:.0f}% of buildings "
            f"reached by >=1 air and >=2 ground defenses; {sum(p.type == 'Wall' for p in placed)} walls.",
            mode="village",
            data={"placement": [p.model_dump() for p in placed],
                  "coverage": cov.model_dump(exclude={"air_grid", "ground_grid"})})
    return {"placement": placed, "coverage": cov, "current_coverage": current}
