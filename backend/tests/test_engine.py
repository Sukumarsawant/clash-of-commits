"""Analysis, army fitting, scoring, guardrails and memory: the deterministic brain."""
from app import army, guardrails, memory, tactics
from app.analysis import analyze
from app.schemas import BaseLayout, Defense
from conftest import layout, load_json


def attacker():
    return army.from_player(load_json("inputs/profiles/sample_attacker_th16.json"), source="file")


def test_analysis_lean_and_threats():
    aa = analyze(layout("anti_air_th16"))
    ag = analyze(layout("anti_ground_th16"))
    assert aa.air_share > 0.66 > ag.air_share
    assert {"AirDefense", "InfernoTower", "Scattershot"} <= {t.type for t in aa.key_threats}
    assert aa.core.x == 22 and aa.cc is not None


def test_weak_side_is_where_defense_is_missing():
    # four air defenses all on the low-x (top-left) side -> air-weakest side is bottom-right
    defs = [Defense(type="TownHall", x=22, y=22)] + \
           [Defense(type="AirDefense", x=12, y=y) for y in (12, 18, 26, 32)] + \
           [Defense(type="Cannon", x=32, y=y) for y in (14, 30)]
    a = analyze(BaseLayout(name="t", town_hall=16, defenses=defs))
    assert a.weakest_side["air"] == "bottom-right"
    assert a.sides["top-left"]["air"] > a.sides["bottom-right"]["air"]


def test_player_profile_parsing_ignores_builder_base():
    arm = attacker()
    assert arm.town_hall == 16 and arm.capacity_troops == 320
    assert "Raged Barbarian" not in arm.troops and "Battle Machine" not in arm.heroes
    assert "Log Launcher" in arm.sieges and "Log Launcher" not in arm.troops


def test_fit_army_never_exceeds_capacity():
    arm = attacker()
    a = analyze(layout("anti_air_th16"))
    for s in tactics.rank(a, arm, top=20):
        assert s.housing <= arm.capacity_troops and s.spell_housing <= arm.capacity_spells, s.id


def test_recommendation_follows_the_base():
    arm = attacker()
    top_vs_anti_air = tactics.rank(analyze(layout("anti_air_th16")), arm)[0]
    top_vs_anti_ground = tactics.rank(analyze(layout("anti_ground_th16")), arm)[0]
    assert top_vs_anti_air.style == "ground"
    assert top_vs_anti_ground.style == "air"
    assert 0 < top_vs_anti_air.p3 < top_vs_anti_air.p2 < 1
    assert top_vs_anti_air.phases and top_vs_anti_air.spell_drops and top_vs_anti_air.reasons


def test_custom_army_is_kept_as_given():
    custom = army.from_custom(load_json("inputs/armies/custom_qc_hybrid.json"))
    out = tactics.rank(analyze(layout("anti_air_th16")), custom)
    assert out[0].id == "qc_hybrid" and out[0].army == custom.fixed_army


def test_rules_parse():
    parsed, free = guardrails.parse_rules(["No air attacks", "avoid lalo", "no freeze", "save heroes for CWL"])
    assert ("style", "air") in parsed and ("avoid", "lalo") in parsed and ("unit", "freeze") in parsed
    assert free == ["save heroes for CWL"]


def test_guardrails_block_rule_breaks_and_capacity():
    arm = attacker()
    a = analyze(layout("anti_ground_th16"))
    s = tactics.rank(a, arm)[0]
    assert any(i.severity == "block" for i in guardrails.check(s, a, arm, ["no air"], None))
    assert any(i.severity == "block" for i in guardrails.check(s, a, arm, ["no freeze"], None))
    s2 = s.model_copy(update={"housing": 999})
    assert any("housing" in i.message for i in guardrails.check(s2, a, arm, [], None))


def test_memory_blocks_repeated_failures_and_shifts_estimate():
    arm = attacker()
    lay = layout("anti_ground_th16")
    a = analyze(lay)
    s = tactics.rank(a, arm, memory.tactic_stats)[0]
    run_id = memory.save_run(base_name="b", defender_th=16, attacker="me", attacker_th=16, approved=True,
                             rules=[], briefing="", layout={}, analysis_summary={}, scenarios=[s.model_dump()])
    memory.record_outcome(run_id, s.id, 1, 55.0)
    memory.record_outcome(run_id, s.id, 0, 30.0)
    stats = memory.tactic_stats(s.id, 16)
    assert stats["n"] == 2 and stats["avg_stars"] == 0.5
    issues = guardrails.check(s, a, arm, [], stats)
    assert any("failed before" in i.message for i in issues if i.severity == "block")
    s_after = tactics.score_tactic(next(t for t in tactics.gamedata.tactics() if t["id"] == s.id), a, arm,
                                   memory.tactic_stats)
    assert s_after.p3 < s.p3
    assert memory.get_run(run_id)["outcomes"][0]["stars"] == 1
