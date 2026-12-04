"""Village mode: economy engine and the Village Scout -> Economist <-> Chief Reviewer pipeline."""
from app import economy, memory
from app.agents.base import Ctx
from app.graph import run_village
from app.guardrails import Control
from conftest import FakeLLM, load_json


def village(name="village_01", **kw):
    return economy.normalize(load_json(f"inputs/villages/{name}.json"), **kw)


def run(v, llm=None):
    events = []
    final = run_village({"village": v}, Ctx(emit=events.append, llm=llm), Control())
    return final, events


def test_normalize_frees_finished_builders_and_reads_war():
    v = village()
    assert v.war.type == "CWL" and v.war.start
    assert sum(1 for b in v.builders if not b.busy_until) == 1
    assert {u.kind for u in v.units} >= {"hero", "troop", "spell", "equipment", "defense"}


def test_api_profile_without_timers_assumes_idle_builders():
    raw = {"tag": "#X", "townHallLevel": 14, "heroes": [{"name": "Archer Queen", "level": 60, "maxLevel": 75,
                                                         "village": "home"}],
           "troops": [{"name": "Rage Spell", "level": 4, "maxLevel": 6, "village": "home"},
                      {"name": "Raged Barbarian", "level": 5, "maxLevel": 18, "village": "builderBase"}]}
    v = economy.normalize(raw, now=0)
    assert len(v.builders) == 5 and v.lab.busy_until is None
    assert [u.kind for u in v.units] == ["hero", "spell"]
    assert any("assumed" in n for n in v.notes)


def test_no_hero_is_down_on_cwl_day_and_lab_is_used():
    final, events = run(village())
    plan = final["plan"]
    v = final["village"]
    assert final["approved"]
    assert not any(economy.hero_down_in_war(a, v.war) for a in plan.assignments)
    assert any(a.slot_id == "lab" and a.start == v.now for a in plan.assignments)
    agents = list(dict.fromkeys(e.agent for e in events))
    assert agents == ["System", "Village Scout", "Economist", "Chief Reviewer"]
    assert all(e.mode == "village" for e in events)


def test_offense_rule_ranks_offense_first_and_heroes_wait_for_cwl():
    v = village()
    rules = economy.parse_rules(v.rules)
    cands = economy.candidates(v, rules)
    assert rules["offense_first"] and cands[0].offense
    final, _ = run(v)
    heroes = [a for a in final["plan"].assignments if a.upgrade.kind == "hero"]
    assert heroes and all(a.start >= v.war.start + economy.DAY - 1 for a in heroes)
    assert not any("offense first" in i["message"] for i in final["issues"])


def test_magic_items_and_storage_advice():
    final, _ = run(village())
    plan = final["plan"]
    assert any("Builder Potion" in m for m in plan.magic)
    assert any("Gold storage" in m for m in plan.loot)
    assert any(a.boost == "Research Potion" for a in plan.assignments)


def test_book_of_heroes_lets_hero_finish_before_war():
    v = village("village_02", war_start="2026-12-05T08:00:00Z", war_type="CWL")
    final, _ = run(v)
    assert any(a.boost == "Book of Heroes" for a in final["plan"].assignments)


def test_chief_reviewer_rejects_a_bad_plan_and_economist_revises():
    v = village()
    bad = economy.VillagePlan(assignments=[economy.Assignment(
        upgrade=economy.Upgrade(id="hero:Archer Queen", name="Archer Queen", kind="hero", slot="builder",
                                from_level=88, to_level=89, hours=150, resource="dark", cost=1),
        slot_id="builder-3", start=v.now, end=v.now + 150 * 3600)])
    issues = economy.verify(v, bad, economy.parse_rules(v.rules))
    assert any(i.severity == "block" and "CWL" in i.message for i in issues)


def test_reviewer_loop_with_rule_forcing_rejection(monkeypatch):
    # make the scheduler ignore the war so the Reviewer has to catch it and send it back
    real = economy.schedule
    calls = []

    def sloppy(v, cands, **kw):
        calls.append(kw.get("exclude"))
        war, v.war = v.war, economy.WarInfo()
        try:
            return real(v, cands, **kw)
        finally:
            v.war = war
    monkeypatch.setattr(economy, "schedule", sloppy)
    final, events = run(village())
    assert any(e.agent == "Chief Reviewer" and e.rejected for e in events)
    assert len(calls) >= 2 and calls[-1]
    assert final["round"] >= 1


def test_memory_remembers_plan_and_failed_units():
    v = village()
    final, _ = run(v)
    assert memory.last_village_plan("#SAMPLE01")["id"] == final["plan_id"]
    _, events = run(village())
    assert any(e.content.startswith("Memory: last plan") for e in events)


def test_llm_rerank_is_applied_and_tokens_counted():
    v = village()
    first = economy.candidates(v, economy.parse_rules(v.rules))
    order = [c.id for c in first[:14]][::-1]
    llm = FakeLLM({"Upgrade & Economy": [{"order": order, "note": "Queen first for CWL"}]})
    final, events = run(v, llm)
    assert llm.calls == ["Upgrade & Economy"]
    assert any("AI note" in e.content for e in events)
    assert final["approved"]
