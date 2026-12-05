"""LangGraph battle pipeline:
Scout -> Scout Critic -(poor screenshot reading, once)-> Scout ... -> Tactician -> Critic -(reject)-> Tactician ... -> Reviewer."""
from __future__ import annotations

import time
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app import agents
from app.agents.base import Ctx
from app.guardrails import Control, RunCancelled


class State(TypedDict, total=False):
    layout: Any           # BaseLayout | None (None -> Scout reads `image`)
    image: dict           # {"name", "bytes", "mime"}
    defender_th: int | None
    armory: Any           # Armory
    rules: list[str]
    analysis: Any         # Analysis
    framing: dict         # screenshot zoom/coverage check (vision only)
    scenarios: list
    issues: list
    excluded: list[str]
    excluded_styles: list[str]
    strategy: dict        # strategist plans by tactic id (Gemini, round 0)
    enemy: dict | None    # defender facts from the official API
    roster: dict | None   # current war enemy roster (to identify the scouted enemy)
    pre_notes: list[str]  # messages from input resolution, shown by the Scout
    scout_report: Any     # ScoutReport from the Scout Critic
    rescout_hint: str | None  # Scout Critic -> Scout: what to look for on a second look
    rescouts: int
    rescouted: bool
    rescout_raw: dict | None
    first_reading: Any    # BaseLayout of the first look, while a second look is judged
    pool: list            # tactic definitions scored this run: presets + armies composed for this base
    round: int
    approved: bool
    done: bool
    briefing: str
    run_id: int


def build_graph(ctx: Ctx, control: Control | None = None, delay: float = 0.0):
    def wrap(name, fn):
        def node(state: State) -> dict:
            if control is not None and control.cancelled:
                raise RunCancelled()
            if control is not None and control.paused:
                ctx.say("System", "system", f"Paused by human before {name}. Press Resume to continue.")
                control.wait()
                ctx.say("System", "system", "Resumed.")
                if control.cancelled:
                    raise RunCancelled()
            if delay:
                time.sleep(delay)
            return fn(state, ctx)
        return node

    def after_scout_critic(state: State) -> str:
        return "scout" if state.get("rescout_hint") else "tactician"

    def after_critic(state: State) -> str:
        return "reviewer" if state.get("done") or state.get("approved") else "tactician"

    g = StateGraph(State)
    for name in ("scout", "scout_critic", "tactician", "critic", "reviewer"):
        g.add_node(name, wrap(name, getattr(agents, name).run))
    g.add_edge(START, "scout")
    g.add_edge("scout", "scout_critic")
    g.add_conditional_edges("scout_critic", after_scout_critic, {"scout": "scout", "tactician": "tactician"})
    g.add_edge("tactician", "critic")
    g.add_conditional_edges("critic", after_critic, {"tactician": "tactician", "reviewer": "reviewer"})
    g.add_edge("reviewer", END)
    return g.compile()


def run_battle(inputs: State, ctx: Ctx, control: Control | None = None, delay: float = 0.0) -> State:
    ctx.say("System", "system", "War room session started"
            + (" (Gemini on)" if ctx.llm is not None else " (deterministic mode: no Gemini key)"))
    init: State = {"round": 0, "issues": [], "excluded": [], "rules": [], **inputs}
    final = build_graph(ctx, control, delay).invoke(init, {"recursion_limit": 30})
    ctx.say("System", "system", f"Session finished. LLM tokens used: {ctx.tokens()}")
    return final


# ---------- village mode: the Defense section ----------
# Architect (placement + coverage) -> Economist (resources, builders, upgrade queue) -> Chief Reviewer
# -(blocked steps)-> Economist ... -> END

class VillageState(TypedDict, total=False):
    village: Any          # Village
    now: Any              # datetime to plan from
    rules: list[str]
    placement: list
    coverage: Any
    current_coverage: Any
    resources: list
    builders: list
    lab: Any              # LabStatus
    free_builders: int
    war: Any
    weights: dict
    weight_reasons: list
    sequence: list
    issues: list
    excluded: list[str]
    round: int
    approved: bool
    plan: Any             # VillagePlan


def build_village_graph(ctx: Ctx):
    def wrap(fn):
        def node(state: VillageState) -> dict:
            if ctx.cancelled():
                raise RunCancelled()
            return fn(state, ctx)
        return node

    g = StateGraph(VillageState)
    g.add_node("architect", wrap(agents.architect.run))
    g.add_node("economist", wrap(agents.economist.run))
    g.add_node("chief", wrap(agents.village_chief.run))
    g.add_edge(START, "architect")
    g.add_edge("architect", "economist")
    g.add_edge("economist", "chief")
    g.add_conditional_edges("chief", lambda s: END if s.get("approved") else "economist",
                            {END: END, "economist": "economist"})
    return g.compile()


def run_village(inputs: VillageState, ctx: Ctx) -> VillageState:
    ctx.say("System", "system", "Defense planning started", mode="village")
    init: VillageState = {"round": 0, "issues": [], "excluded": [], "rules": [], **inputs}
    final = build_village_graph(ctx).invoke(init, {"recursion_limit": 20})
    ctx.say("System", "system", f"Defense plan ready. LLM tokens used: {ctx.tokens()}", mode="village")
    return final
