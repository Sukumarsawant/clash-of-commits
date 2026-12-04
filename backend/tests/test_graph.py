"""The agent team end to end (deterministic mode and with a fake Gemini)."""
from app import army, memory
from app.agents.base import Ctx
from app.graph import run_battle
from app.guardrails import Control
from conftest import FakeLLM, layout, load_json


def inputs(base="anti_ground_th16", rules=()):
    arm = army.from_player(load_json("inputs/profiles/sample_attacker_th16.json"), source="file")
    return {"layout": layout(base), "armory": arm, "rules": list(rules)}


def run(inp, llm=None):
    events = []
    final = run_battle(inp, Ctx(emit=events.append, llm=llm, stats_fn=memory.tactic_stats), Control())
    return final, events


def test_deterministic_run_approves_and_saves():
    final, events = run(inputs())
    agents = [e.agent for e in events]
    assert agents[:4] == ["System", "Scout", "Tactician", "Critic"] and agents[-2:] == ["Reviewer", "System"]
    assert final["approved"] and final["scenarios"][0].style == "air"
    assert memory.get_run(final["run_id"])["scenarios"][0]["id"] == final["scenarios"][0].id


def test_rule_rejection_makes_tactician_revise_by_style():
    final, events = run(inputs(rules=["no air attacks"]))
    crit = [e for e in events if e.agent == "Critic"]
    assert crit[0].rejected and not crit[-1].rejected
    assert all(s.style != "air" for s in final["scenarios"])
    revised = [e for e in events if e.agent == "Tactician"][1]
    assert "Skipping all air attacks" in revised.content
    assert final["round"] == 1  # one rejection, then approval


def test_llm_critic_block_is_honoured_and_reranking_applied():
    llm = FakeLLM({
        "Tactician": [{"ranking": ["edrag_spam", "qc_lalo"], "notes": {"edrag_spam": "Chain from the bottom."}}],
        "Critic": [{"issues": [{"scenario": "edrag_spam", "severity": "block", "message": "funnel collapses"}]},
                   {"issues": []}],
        "Reviewer": [{"briefing": "Short briefing."}],
    })
    final, events = run(inputs(), llm)
    first_prop = [e for e in events if e.agent == "Tactician"][0]
    assert first_prop.data["scenarios"][0]["id"] == "edrag_spam"
    assert any(e.rejected and "funnel collapses" in e.content for e in events)
    assert "edrag_spam" not in [s.id for s in final["scenarios"]]
    assert final["briefing"] == "Short briefing."
    assert events[-1].tokens > 0


def test_impossible_rules_end_without_plan():
    final, events = run(inputs(rules=["no air", "no ground"]))
    assert not final["approved"]
    assert "No approved plan" in final["briefing"]


def test_pause_blocks_until_resume():
    import threading
    ctl = Control()
    ctl.pause()
    events = []
    t = threading.Thread(target=run_battle, args=(inputs(), Ctx(emit=events.append), ctl))
    t.start()
    t.join(0.5)
    assert t.is_alive() and any("Paused" in e.content for e in events)
    ctl.resume()
    t.join(10)
    assert not t.is_alive() and events[-1].content.startswith("Session finished")
