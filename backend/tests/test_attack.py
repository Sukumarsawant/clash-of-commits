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


def test_no_drop_inside_the_red_zone():
    """Every troop/hero/siege drop ends up clear of all buildings + the outer wall, with a margin."""
    from app.schemas import Blocker, Point
    lay = layout("anti_ground_th16")
    a = analyze(lay)
    lay.blockers = [Blocker(x=d.x, y=d.y, size=3) for d in lay.defenses] + \
                   [Blocker(x=x, y=y) for x, y in ((8, 8), (8, 36), (36, 8), (36, 36))]  # outer wall corners
    hull = deploy._hull(deploy.blocker_points(lay))
    arm = army.from_player(load_json("inputs/profiles/sample_attacker_th16.json"), source="file")
    for sc in tactics.rank(a, arm, top=10):
        raw = deploy.build(sc, a)
        raw.append(raw[0].model_copy(update={"x": a.core.x, "y": a.core.y, "kind": "troop"}))  # worst case: on the core
        for s in deploy.make_safe(raw, lay, a.core):
            if s.kind == "spell":
                continue
            d = deploy._signed_dist(hull, s.x, s.y)
            on_edge = s.x in (0.5, 43.5) or s.y in (0.5, 43.5)
            assert d >= deploy.SAFETY - 0.01 or on_edge, (sc.id, s.unit, s.x, s.y, d)
    assert deploy.make_safe([], lay, Point(x=22, y=22)) == []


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


def test_corner_calibration_maps_grid_corners_exactly():
    from app.schemas import Calibration
    corners = [[0.5, 0.05], [0.9, 0.5], [0.5, 0.95], [0.1, 0.5]]  # top, right, bottom, left
    cal = Calibration.from_corners(corners, 1600, 900)
    for (gx, gy), (u, v) in zip(((0, 0), (44, 0), (44, 44), (0, 44)), corners):
        px, py = cal.to_image(gx, gy)
        assert abs(px - u * 1600) < 1 and abs(py - v * 900) < 1
    assert all(abs(a - b) < 1e-6 for a, b in zip(cal.to_grid(*cal.to_image(10, 30)), (10, 30)))


def test_attack_with_fitted_corners_uses_them(scouted):
    c, scout, _ = scouted
    plan = scout["scenarios"][0]
    brought = {"troops": plan["army"], "spells": plan["spells"], "heroes": plan["heroes"], "siege": plan["siege"]}
    corners = [[0.5, 0.02], [0.95, 0.5], [0.5, 0.98], [0.05, 0.5]]
    r = c.post("/attack/start", json={"brought": brought, "image_file": scout["image"], "corners": corners})
    assert r.status_code == 200, r.text
    body = r.json()
    assert any("corners you fitted" in n for n in body["notes"])
    assert body["mode"] == "suggested" and body["screen_mapped"] and body["corner_grid"]
    assert all(0 <= s["u"] <= 1 and 0 <= s["v"] <= 1 for s in body["steps"])
    assert c.post("/attack/start", json={"brought": brought, "corners": [[0, 0]]}).status_code == 422


def test_attack_without_scout_is_404():
    assert TestClient(main.app).post("/attack/start", json={"brought": {"troops": {}}}).status_code == 404


def test_attack_on_a_screen_without_an_army_is_a_clear_error(scouted):
    c, _, _ = scouted
    r = c.post("/attack/start", json={"brought": {"troops": {}, "spells": {}, "heroes": []}})
    assert r.status_code == 422 and "attack screen" in r.json()["detail"]


def test_attack_syncs_brought_siege_and_spells_with_clean_notes(scouted):
    c, scout, _ = scouted
    plan = scout["scenarios"][0]
    brought = {
        "troops": plan["army"],
        "spells": {"Healing Spell": 4, "Freeze Spell": 2, "Poison Spell": 1},
        "heroes": plan["heroes"],
        "siege": "Siege Barracks",
    }
    r = c.post("/attack/start", json={"brought": brought})
    assert r.status_code == 200, r.text
    steps = r.json()["steps"]
    sieges = [s["unit"] for s in steps if s["kind"] == "siege"]
    assert sieges == ["Siege Barracks"]
    spell_counts: dict[str, int] = {}
    for s in steps:
        if s["kind"] == "spell":
            spell_counts[s["unit"]] = spell_counts.get(s["unit"], 0) + s["count"]
        assert "on right beside" not in s["note"]
        assert "on about " not in s["note"]
    assert spell_counts == {"Healing Spell": 4, "Freeze Spell": 2, "Poison Spell": 1}


def test_noisy_backend_unit_names_split_and_format_to_clashking():
    got = deploy.classify([
        {"name": "38× hog_rider (lvl 13)"},
        {"name": "9x Wizard, 9x Wall Breakers"},
        {"name": "2x Freeze + 1x Poison"},
        {"name": "Heal"},
        {"name": "Queen"},
        {"name": "sb"},
    ])
    assert got["troops"] == {"Hog Rider": 38, "Wizard": 9, "Wall Breaker": 9}
    assert got["spells"] == {"Freeze Spell": 2, "Poison Spell": 1, "Healing Spell": 1}
    assert got["heroes"] == ["Archer Queen"]
    assert got["siege"] == "Siege Barracks"

    formatted = deploy.format_army_for_overlay(got["troops"], got["spells"], got["heroes"], got["siege"])
    assert formatted["troops"][0]["slug"] == "hog_rider"
    assert formatted["troops"][0]["image_url"] == "https://assets.clashk.ing/troops/hog_rider/icon.webp"
    assert formatted["spells"][0]["image_url"] == "https://assets.clashk.ing/spells/freeze_spell.webp"
    assert formatted["heroes"][0]["image_url"] == "https://assets.clashk.ing/heroes/archer_queen/icon.webp"
    assert formatted["siege"][0]["image_url"] == "https://assets.clashk.ing/troops/siege_barracks/icon.webp"
