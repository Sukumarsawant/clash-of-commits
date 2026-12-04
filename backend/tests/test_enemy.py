"""Enemy identification from the official API: war roster -> match name on screen -> profile (TH, heroes)."""
import httpx
import pytest

from app import army, coc_api, enemy, memory
from app.agents.base import Ctx
from app.graph import run_battle
from app.guardrails import Control
from conftest import FakeLLM, layout, load_json
from test_vision import fake_detections

OUR = "#2PP"
WAR = {"state": "inWar",
       "clan": {"tag": OUR, "name": "Us", "members": [{"tag": "#AAA", "name": "me", "townhallLevel": 16, "mapPosition": 1}]},
       "opponent": {"tag": "#ENEMY", "name": "Them", "members": [
           {"tag": "#E1", "name": "Big Boss", "townhallLevel": 16, "mapPosition": 1},
           {"tag": "#E2", "name": "Small Fry ✨", "townhallLevel": 14, "mapPosition": 2}]}}


def api(routes: dict):
    def handler(req: httpx.Request):
        for path, (status, body) in routes.items():
            if req.url.raw_path.decode().startswith(path):
                return httpx.Response(status, json=body)
        return httpx.Response(404, json={"reason": "notFound"})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_regular_war_roster():
    c = api({"/v1/clans/%232PP/currentwar": (200, WAR)})
    r = coc_api.war_roster(OUR, api_key="k", client=c)
    assert r["kind"] == "war" and r["enemy_clan"] == "Them" and [m["tag"] for m in r["members"]] == ["#E1", "#E2"]


def test_cwl_roster_when_not_in_regular_war():
    cwl_war = {**WAR, "clan": WAR["opponent"], "opponent": WAR["clan"]}  # our clan listed as "opponent"
    c = api({"/v1/clans/%232PP/currentwar/leaguegroup": (200, {"rounds": [{"warTags": ["#W1", "#0"]}, {"warTags": ["#0"]}]}),
             "/v1/clans/%232PP/currentwar": (200, {"state": "notInWar"}),
             "/v1/clanwarleagues/wars/%23W1": (200, cwl_war)})
    r = coc_api.war_roster(OUR, api_key="k", client=c)
    assert r["kind"] == "cwl" and r["members"][0]["name"] == "Big Boss"


def test_not_in_war_returns_none():
    c = api({"/v1/clans/%232PP/currentwar": (200, {"state": "notInWar"})})
    assert coc_api.war_roster(OUR, api_key="k", client=c) is None


def test_match_by_name_then_map_number():
    roster = {"kind": "war", "members": [{"tag": "#E1", "name": "Big Boss", "th": 16, "map_position": 1},
                                         {"tag": "#E2", "name": "Small Fry ✨", "th": 14, "map_position": 2}]}
    assert enemy.match(roster, "big boss", None)["tag"] == "#E1"
    assert enemy.match(roster, "Small Fry", None)["tag"] == "#E2"
    assert enemy.match(roster, "unreadable", 2)["tag"] == "#E2"
    assert enemy.match(roster, None, None) is None


def test_summarize_keeps_home_heroes_only():
    p = load_json("inputs/profiles/sample_defender_th16.json")
    p["heroes"].append({"name": "Battle Machine", "level": 30, "maxLevel": 35, "village": "builderBase"})
    s = enemy.summarize(p)
    assert s["town_hall"] == 16 and "Battle Machine" not in [h["name"] for h in s["heroes"]]
    assert 0.7 < enemy.hero_strength(s) < 1


def _scout(llm, **extra):
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (1800, 1200)).save(buf, format="PNG")
    arm = army.from_player(load_json("inputs/profiles/sample_attacker_th16.json"), source="file")
    events = []
    ctx = Ctx(emit=events.append, llm=llm, stats_fn=memory.tactic_stats,
              fetch_player=lambda tag: {**load_json("inputs/profiles/sample_defender_th16.json"), "tag": tag,
                                        "name": "Big Boss", "townHallLevel": 15})
    final = run_battle({"layout": None, "image": {"name": "s.png", "bytes": buf.getvalue(), "mime": "image/png"},
                        "armory": arm, **extra}, ctx, Control())
    return final, events


def test_scout_identifies_enemy_from_roster_and_uses_api_th():
    det = fake_detections(layout("anti_ground_th16"), 22, (900, 80), 1800, 1200)
    det.update(enemy_name="Big Boss", map_position=1, town_hall_level=16)
    llm = FakeLLM({"vision": [det], "strategist": [{}], "Critic": [{}]})
    roster = {"kind": "war", "enemy_clan": "Them",
              "members": [{"tag": "#E1", "name": "Big Boss", "th": 15, "map_position": 1}]}
    final, events = _scout(llm, roster=roster)
    assert final["analysis"].enemy["tag"] == "#E1"
    assert final["analysis"].town_hall == 15  # API wins over the screenshot's 16
    assert any("Enemy identified" in e.content for e in events)
    assert any("using the API" in e.content for e in events)


def test_known_enemy_facts_go_into_the_vision_prompt():
    seen = {}

    class Spy(FakeLLM):
        def json(self, prompt, **kw):
            if kw.get("vision"):
                seen["prompt"] = prompt
            return super().json(prompt, **kw)

    det = fake_detections(layout("anti_ground_th16"), 22, (900, 80), 1800, 1200)
    llm = Spy({"vision": [det], "strategist": [{}], "Critic": [{}]})
    e = enemy.summarize(load_json("inputs/profiles/sample_defender_th16.json"))
    _scout(llm, enemy=e)
    assert "Town Hall 16" in seen["prompt"] and "Archer Queen 92/100" in seen["prompt"]


def test_same_screenshot_is_read_once():
    det = fake_detections(layout("anti_ground_th16"), 22, (900, 80), 1800, 1200)
    llm = FakeLLM({"vision": [det], "strategist": [{}], "Critic": [{}]})
    _scout(llm)
    _, events = _scout(llm)
    assert llm.calls.count("vision") == 1
    assert any("reused the earlier reading" in e.content for e in events)


@pytest.mark.parametrize("lvl,more", [(3, False), (10, True)])
def test_defense_level_changes_damage(lvl, more):
    from app.analysis import analyze
    lay = layout("anti_ground_th16")
    base = analyze(lay).ground_total
    for d in lay.defenses:
        if d.type == "InfernoTower":
            d.level = lvl
    assert (analyze(lay).ground_total > base) == more
