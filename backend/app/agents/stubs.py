"""Stub agents: deterministic, no LLM. Each takes the graph state and returns a state update.

The Critic rejects the first proposal (round 0) so the reject/revise loop is always exercised.
"""
from __future__ import annotations

from app.schemas import AgentEvent, Plan

THREAT_TYPES = {"ScatterShot", "Inferno", "AirDefense", "EagleArtillery"}


def scout(state: dict, emit) -> dict:
    base = state["base"]
    threats = [d for d in base.defenses if d.type in THREAT_TYPES]
    names = ", ".join(f"{d.type}@({d.x},{d.y})" for d in threats) or "none"
    emit(AgentEvent(agent="Scout", type="thought", content=f"Key threats on {base.name}: {names}"))
    return {"threats": [d.model_dump() for d in threats]}


def tactician(state: dict, emit) -> dict:
    rnd = state.get("round", 0)
    issues = state.get("issues", [])
    if rnd == 0:
        plan = Plan(
            summary="Mass Dragons from the east side, no funnel.",
            steps=["Deploy Dragons at east edge", "Heal spell on Queen", "Rage on core"],
        )
    else:
        plan = Plan(
            summary="Funnel with Valkyries, then Dragons behind Rage; Freeze on Inferno.",
            steps=[
                "Valkyries + Giants funnel the east side",
                "Dragons deploy after funnel is established",
                "Freeze spell on Inferno Tower, Rage on core",
            ],
        )
    note = f" (revised after critic: {'; '.join(issues)})" if issues else ""
    emit(AgentEvent(agent="Tactician", type="proposal", round=rnd,
                    content=plan.summary + note))
    return {"plan": plan.model_dump()}


def critic(state: dict, emit) -> dict:
    rnd = state.get("round", 0)
    if rnd == 0:
        issues = ["No funnel: troops will walk into the Inferno/Scattershot trap zone."]
        emit(AgentEvent(agent="Critic", type="critique", round=rnd, rejected=True,
                        content="REJECTED: " + issues[0]))
        return {"approved": False, "issues": issues, "round": rnd + 1}
    emit(AgentEvent(agent="Critic", type="critique", round=rnd, rejected=False,
                    content="APPROVED: funnel present, Freeze covers Inferno."))
    return {"approved": True, "issues": []}


def reviewer(state: dict, emit) -> dict:
    plan = state["plan"]
    text = f"Final plan: {plan['summary']} Steps: " + " -> ".join(plan["steps"])
    emit(AgentEvent(agent="Reviewer", type="verdict", round=state.get("round", 0), content=text))
    return {"briefing": text}
