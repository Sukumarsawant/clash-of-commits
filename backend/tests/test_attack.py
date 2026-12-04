"""START ATTACK: read what was brought -> follow the scouted plan or build one for a custom army -> deploy script."""
import shutil

import pytest
from fastapi.testclient import TestClient

from app import army, capture, config, deploy, main, tactics
from app.analysis import analyze
from conftest import FakeLLM, layout, load_json
from test_scout import png
from test_vision import fake_detections


def test_deploy_script_uses_every_unit_once():
    a = analyze(layout("anti_ground_th16"))
    arm = army.from_player(load_json("inputs/profiles/sample_attacker_th16.json"), source="file")
    for sc in tactics.rank(a, arm, top=10):
        steps = deploy.build(sc, a)
        troops = {}
        for s in steps:
            if s.kind == "troop":
                troops[s.unit] = troops.get(s.unit, 0) + s.count
        assert troops == sc.army, sc.id
        assert sum(s.count for s in steps if s.kind == "spell") == sum(sc.spells.values()), sc.id
        assert {s.unit for s in steps if s.kind == "hero"} == set(sc.heroes), sc.id
        assert [s.t for s in steps] == sorted(s.t for s in steps)
        assert all(0 <= s.x <= 44 and 0 <= s.y <= 44 for s in steps)


def test_queen_charge_starts_with_queen_and_healers():
    a = analyze(layout("anti_ground_th16"))
    arm = army.from_player(load_json("inputs/profiles/sample_attacker_th16.json"), source="file")
    sc = tactics.score_tactic(tactics.gamedata.tactic("qc_hybrid"), a, arm)
    first = [s.unit for s in deploy.build(sc, a) if s.t <= 1]
    assert "Archer Queen" in first and "Healer" in first


def test_classify_and_match():
    got = deploy.classify([{"name": "hog rider", "count": 22}, {"name": "Rage", "count": 2},
                           {"name": "Archer Queen"}, {"name": "Log Launcher"}, {"name": "Unicorn", "count": 3}])
    assert got == {"troops": {"Hog Rider": 22}, "spells": {"Rage Spell": 2}, "heroes": ["Archer Queen"], "siege": "Log Launcher"}
    plans = [{"army": {"Hog Rider": 22, "Miner": 22}}, {"army": {"Dragon": 12}}]
    best, score = deploy.match_scenario({"Hog Rider": 22, "Miner": 20}, plans)
    assert best is plans[0] and 0.85 < score < 1


@pytest.fixture
def scouted(tmp_path, monkeypatch):
    shutil.copytree(config.INPUTS_DIR, tmp_path / "inputs")
    monkeypatch.setattr(config, "INPUTS_DIR", tmp_path / "inputs")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    bar = {"units": [{"name": "Healer", "count": 4}, {"name": "Hog Rider", "count": 22}, {"name": "Miner", "count": 22},
                     {"name": "Rage Spell", "count": 2}, {"name": "Archer Queen"}]}
    llm = FakeLLM({"vision": [fake_detections(layout("anti_air_th16"), 22, (900, 80), 1800, 1200), bar],
                   "strategist": [{}], "Critic": [{}]})
    monkeypatch.setattr(main, "get_llm", lambda: llm)
    monkeypatch.setattr(capture, "capture", lambda source=None: (png(), "window"))
    c = TestClient(main.app)
    r = c.post("/scout", json={"attacker_file": "sample_attacker_th16.json"})
    assert r.status_code == 200, r.text
    return c, r.json(), llm


def test_attack_follows_scouted_plan_when_army_matches(scouted):
    c, scout, _ = scouted
    plan = scout["scenarios"][0]
    brought = {"troops": plan["army"], "spells": plan["spells"], "heroes": plan["heroes"], "siege": plan["siege"]}
    r = c.post("/attack/start", json={"brought": brought})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "suggested" and body["tactic_id"] == plan["id"] and body["run_id"] == scout["run_id"]
    assert body["screen_mapped"] and all(0 <= s["u"] <= 1 and 0 <= s["v"] <= 1 for s in body["steps"])
    assert body["steps"][0]["t"] == 0


def test_attack_with_custom_army_reads_troop_bar(scouted):
    c, _, llm = scouted
    r = c.post("/attack/start", json={})  # captures, reads the bar with the AI
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["brought"]["troops"] == {"Healer": 4, "Hog Rider": 22, "Miner": 22}
    units = {s["unit"] for s in body["steps"]}
    assert {"Hog Rider", "Miner", "Healer", "Rage Spell", "Archer Queen"} <= units
    assert "Dragon" not in units  # only what was brought
    assert llm.calls.count("vision") == 2  # base (scout) + troop bar (attack)


def test_attack_without_scout_is_404():
    assert TestClient(main.app).post("/attack/start", json={"brought": {"troops": {}}}).status_code == 404


def test_attack_on_a_screen_without_an_army_is_a_clear_error(scouted):
    c, _, _ = scouted
    r = c.post("/attack/start", json={"brought": {"troops": {}, "spells": {}, "heroes": []}})
    assert r.status_code == 422 and "attack screen" in r.json()["detail"]
