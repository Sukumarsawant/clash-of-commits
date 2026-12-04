"""The agent team end to end (deterministic mode and with a fake Gemini)."""
import pytest
from app import army, config, memory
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
    agents = list(dict.fromkeys(e.agent for e in events))  # order of first appearance
    assert agents == ["System", "Scout", "Scout Critic", "Tactician", "Critic", "Reviewer"] and events[-2].agent == "Reviewer"
    assert final["approved"] and final["scenarios"][0].style == "air"
    assert memory.get_run(final["run_id"])["scenarios"][0]["id"] == final["scenarios"][0].id


def test_rule_rejection_makes_tactician_revise_by_style():
    final, events = run(inputs(rules=["no air attacks"]))
    crit = [e for e in events if e.agent == "Critic"]
    assert crit[0].rejected and not crit[-1].rejected
    assert all(s.style != "air" for s in final["scenarios"])
    revised = [e for e in events if e.agent == "Tactician" and e.type == "proposal"][1]
    assert "Skipping all air attacks" in revised.content
    assert final["round"] == 1  # one rejection, then approval


def test_llm_critic_block_is_honoured_and_reranking_applied(monkeypatch):
    monkeypatch.setattr(config, "CRITIC_LLM", True)
    engine = [e for e in run(inputs())[1] if e.agent == "Tactician" and e.type == "proposal"][0]
    first, second = (s["id"] for s in engine.data["scenarios"][:2])  # the engine's own order
    llm = FakeLLM({
        "strategist": [{"ranking": [second, first],
                        "plans": [{"tactic_id": second, "why_this_base": "Chain from the bottom."}]}],
        "Critic": [{"issues": [{"scenario": second, "severity": "block", "message": "funnel collapses"}]}],
    })
    final, events = run(inputs(), llm)
    first_prop = [e for e in events if e.agent == "Tactician" and e.type == "proposal"][0]
    assert first_prop.data["scenarios"][0]["id"] == second
    assert first_prop.data["scenarios"][0]["notes"] == "Chain from the bottom."
    assert any(e.rejected and "funnel collapses" in e.content for e in events)
    assert second not in [s.id for s in final["scenarios"]]
    assert events[-1].tokens > 0
    # efficient: one strategist call + one critic call, no reviewer call, nothing in later rounds
    assert sorted(llm.calls) == ["Critic", "strategist"]


def test_strategist_personalises_with_real_buildings_and_is_validated():
    inp = inputs()
    lay = inp["layout"]
    inferno = next(i for i, d in enumerate(lay.defenses) if d.type == "InfernoTower")
    llm = FakeLLM({"strategist": [{"ranking": [], "plans": [{
        "tactic_id": "qc_lalo", "entry_side": "top-right", "why_this_base": "ADs are bunched top-left.",
        "confidence_shift": 3.0,  # out of range: must be clamped to 0.5
        "spell_targets": [{"spell": "Freeze Spell", "building": inferno, "t": 70, "why": "freeze that inferno"},
                          {"spell": "Nuke Spell", "building": 0, "t": 1},          # not in army: dropped
                          {"spell": "Rage Spell", "building": 999, "t": 1}],       # bad index: dropped
        "steps": [{"t": 0, "text": "a"}, {"t": 30, "text": "b"}, {"t": 999, "text": "c"}]}]}],
        "Critic": [{"issues": []}]})
    final, _ = run(inp, llm)
    s = next(x for x in final["scenarios"] if x.id == "qc_lalo")
    assert s.personalized and s.entry_side == "top-right" and s.notes.startswith("ADs")
    assert [(d.spell, d.x, d.y) for d in s.spell_drops] == [("Freeze Spell", lay.defenses[inferno].x, lay.defenses[inferno].y)]
    assert [p.t for p in s.phases] == [0, 30, 180]
    assert any("+0.50 strategist" in r for r in s.reasons)


def test_plans_differ_between_bases():
    a = run(inputs("anti_air_th16"))[0]["scenarios"]
    b = run(inputs("anti_ground_th16"))[0]["scenarios"]
    assert a[0].id != b[0].id or a[0].entry_side != b[0].entry_side
    assert [d.model_dump() for d in a[0].spell_drops] != [d.model_dump() for d in b[0].spell_drops]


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


def test_malformed_llm_replies_do_not_crash():
    llm = FakeLLM({"Tactician": [{"ranking": "qc_hybrid", "notes": ["x"]}],
                   "Critic": [{"issues": {"a": 1}}], "Reviewer": [{"briefing": 5}]})
    final, _ = run(inputs(), llm)
    assert final["approved"] and isinstance(final["briefing"], str)


def test_plans_are_tuned_to_the_base_and_cancel_stops_run():
    from app.guardrails import Control, RunCancelled
    a = run(inputs("anti_ground_th16"))[0]["scenarios"][0]
    b = run(inputs("anti_air_th16"))[0]["scenarios"][0]
    assert (a.id, a.army, a.spells) != (b.id, b.army, b.spells)
    ctl = Control()
    ctl.cancel()
    with pytest.raises(RunCancelled):
        run_battle(inputs(), Ctx(emit=lambda e: None), ctl)


def test_strategist_army_is_validated():
    inp = inputs()
    owned = list(inp["armory"].troops)[:2]
    llm = FakeLLM({"strategist": [{"plans": [{"tactic_id": "qc_hybrid", "army": {"Unicorn": 50, "Hog Rider": 5}}]}]})
    final, _ = run(inp, llm)
    hybrid = next((s for s in final["scenarios"] if s.id == "qc_hybrid"), None)
    if hybrid:  # invalid composition (unknown unit / far under camp space) is ignored
        assert "Unicorn" not in hybrid.army and hybrid.army.get("Hog Rider", 0) > 5


def test_instructions_name_buildings():
    a = run(inputs("anti_ground_th16"))[0]["scenarios"][0]
    text = " ".join(p.text for p in a.phases) + " ".join(s.note for s in a.deploy)
    assert "beside" in text or "tiles from" in text
    assert "Inferno Tower" in text or "Eagle" in text or "Monolith" in text
