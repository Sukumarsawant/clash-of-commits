"""LangGraph pipeline: Scout -> Tactician -> Critic -(reject)-> Tactician ... -> Reviewer."""
from __future__ import annotations

import time
from typing import Callable, TypedDict

from langgraph.graph import END, START, StateGraph

from app import agents
from app.schemas import AgentEvent, BaseLayout

MAX_ROUNDS = 3


class State(TypedDict, total=False):
    base: BaseLayout
    threats: list
    plan: dict
    approved: bool
    issues: list
    round: int
    briefing: str


def build_graph(emit: Callable[[AgentEvent], None], delay: float = 0.0):
    def wrap(fn):
        def node(state: State) -> dict:
            if delay:
                time.sleep(delay)
            return fn(state, emit)
        return node

    def route(state: State) -> str:
        if state.get("approved") or state.get("round", 0) >= MAX_ROUNDS:
            return "reviewer"
        return "tactician"

    g = StateGraph(State)
    for name in ("scout", "tactician", "critic", "reviewer"):
        g.add_node(name, wrap(getattr(agents, name)))
    g.add_edge(START, "scout")
    g.add_edge("scout", "tactician")
    g.add_edge("tactician", "critic")
    g.add_conditional_edges("critic", route, {"tactician": "tactician", "reviewer": "reviewer"})
    g.add_edge("reviewer", END)
    return g.compile()


def run_battle(base: BaseLayout, emit: Callable[[AgentEvent], None], delay: float = 0.0) -> State:
    emit(AgentEvent(agent="System", type="system", content=f"Run started on base '{base.name}'"))
    final = build_graph(emit, delay).invoke({"base": base, "round": 0, "issues": []})
    emit(AgentEvent(agent="System", type="system", content="Run finished"))
    return final
