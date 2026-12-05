"""Defense section (village mode): placement coverage, resources, builders, adaptive upgrade queue, war timing."""
import math
from datetime import datetime, timezone

from app import village as vg
from app.agents.base import Ctx
from app.graph import run_village
from app.schemas import Village, VillageBuilding, WarSchedule
from conftest import FakeLLM, load_json

NOW = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)


def sample(n=1) -> Village:
    return vg.load(load_json(f"inputs/villages/village_0{n}.json"))


def run(v, llm=None, rules=()):
    events = []
    final = run_village({"village": v, "now": NOW, "rules": list(rules)}, Ctx(emit=events.append, llm=llm))
    return final, events


def test_placement_covers_every_tile_air_and_ground():
    for th in (10, 13, 16):
        placed, cov = vg.place(Village(town_hall=th))
        assert cov.air_pct == 100 and cov.ground_pct == 100, th
        # defenses spread out: outer buildings are protected too (no free % for a 1-star)
        assert cov.buildings_protected_pct >= 95, (th, cov.weak_buildings)
        walls = [p for p in placed if p.type == "Wall"]
        assert 0 < len(walls) <= vg._floor_lookup(vg.data()["walls"], th)
        outer_defs = [p for p in placed if p.category == "defense" and math.hypot(p.x - 22, p.y - 22) > 12]
        assert len(outer_defs) >= 5, th
        assert any(p.type == "TownHall" and p.x == 22 and p.y == 22 for p in placed)
        # no two buildings overlap
        used = set()
        for p in placed:
            tl = (int(p.x - p.footprint / 2), int(p.y - p.footprint / 2))
            tiles = {(tl[0] + i, tl[1] + j) for i in range(p.footprint) for j in range(p.footprint)}
            assert not used & tiles, p.type
            used |= tiles


def test_resource_status_flags_full_storage():
    res = {r.resource: r for r in vg.resource_status(sample(2))}
    assert res["elixir"].status == "full" or res["elixir"].status == "near_full"
    assert res["gold"].status == "ok"


def test_builders_counted_free_and_busy():
    v = sample(1).model_copy(update={"builders": [{"id": 1, "busy_until": "2026-12-06T00:00:00Z", "task": "Cannon"},
                                                  {"id": 2}]})
    b = vg.builder_status(v, NOW)
    assert [x.busy for x in b] == [True, False]


def test_priority_adapts_to_the_village():
    f1, _ = run(sample(1))   # defense behind
    f2, _ = run(sample(2))   # army behind + "offense first" rule + elixir full
    assert max(("defense", "army"), key=lambda c: f1["weights"][c]) == "defense"
    assert max(("defense", "army"), key=lambda c: f2["weights"][c]) == "army"
    assert f1["plan"].sequence[0].category == "defense"
    assert f2["plan"].sequence[0].category == "army" and f2["plan"].sequence[0].resource == "elixir"
    for s in f1["plan"].sequence:
        assert s.reasons and (s.builder in {b.id for b in f1["plan"].builders} or s.slot == "lab")


def test_war_timing_and_hero_rule():
    v = sample(1).model_copy(update={
        "heroes": [{"name": "Archer Queen", "level": 80, "maxLevel": 100}],
        "war": WarSchedule(type="CWL", battle_start="2026-12-06T08:00:00Z")})
    final, events = run(v, rules=["no hero upgrades during CWL"])
    plan = final["plan"]
    assert all(s.category != "hero" or s.war_impact != "hero_unavailable" for s in plan.sequence)
    battle = vg.parse_time(plan.war.battle_start)
    for s in plan.sequence:
        if s.war_impact == "ready_for_war":
            assert vg.parse_time(s.end) <= battle
        if s.war_impact == "old_level_in_war":
            assert vg.parse_time(s.end) > battle


def test_no_war_reports_home_effects():
    v = sample(1).model_copy(update={"war": WarSchedule()})
    final, _ = run(v)
    kinds = {s.war_impact for s in final["plan"].sequence}
    assert "ready_for_war" not in kinds and "home_defense_offline" in kinds


def test_rule_excludes_building():
    final, _ = run(sample(1), rules=["no scattershot upgrades"])
    assert all(s.building != "Scattershot" for s in final["plan"].sequence)


def test_llm_reorder_is_validated():
    base, _ = run(sample(1))
    ids = [s.id for s in base["plan"].sequence]
    llm = FakeLLM({"upgrade planner": [{"order": ["Made Up#9", ids[2], ids[0]], "notes": {ids[2]: "x" * 500}}]})
    final, _ = run(sample(1), llm=llm)
    seq = final["plan"].sequence
    assert [s.id for s in seq][:2] == [ids[2], ids[0]] and "Made Up#9" not in [s.id for s in seq]
    assert max(len(r) for r in seq[0].reasons) <= 170


def test_village_plan_endpoint(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    monkeypatch.setattr(main, "get_llm", lambda: None)
    c = TestClient(main.app)
    assert "village_01.json" in c.get("/inputs").json()["villages"]
    r = c.post("/village/plan", json={"village_file": "village_01.json", "now": "2026-12-05T12:00:00Z"})
    assert r.status_code == 200, r.text
    plan = r.json()["plan"]
    assert plan["coverage"]["air_pct"] == 100 and plan["sequence"] and plan["placement"]
    assert {x["resource"] for x in plan["resources"]} == {"gold", "elixir", "dark_elixir"}
    assert c.post("/village/plan", json={}).status_code == 400


def test_read_village_hud_drops_bad_values():
    from app import vision
    from PIL import Image
    import io
    buf = io.BytesIO()
    Image.new("RGB", (64, 36)).save(buf, "PNG")
    llm = FakeLLM({"vision": [{"gold": 1200000, "elixir": "lots", "dark_elixir": -5, "builders_free": 9,
                               "builders_total": 5, "town_hall_level": 16}]})
    hud = vision.read_village_hud(buf.getvalue(), llm)
    assert hud == {"gold": 1200000, "builders_total": 5, "town_hall_level": 16}


def test_apply_hud_sets_resources_and_builders():
    v, notes = vg.apply_hud(sample(1), {"gold": 100, "builders_free": 1, "builders_total": 4}, NOW)
    assert v.resources["gold"] == 100 and len(v.builders) == 4
    st = vg.builder_status(v, NOW)
    assert sum(not b.busy for b in st) == 1 and notes


def test_screen_markers_inside_screen():
    placed, _ = vg.place(Village(town_hall=16))
    cal = vg.default_calibration(1280, 720)
    m = vg.screen_markers(placed, cal)
    th = next(x for x in m if x["type"] == "TownHall")
    assert abs(th["u"] - 0.5) < 0.01 and abs(th["v"] - 0.5) < 0.01
    assert all(0 <= x["u"] <= 1 and 0 <= x["v"] <= 1 and len(x["poly"]) == 4 for x in m)


def test_village_scout_endpoint_for_overlay(monkeypatch, tmp_path):
    import shutil
    from fastapi.testclient import TestClient
    from PIL import Image
    from app import config, main
    shutil.copytree(config.INPUTS_DIR / "villages", tmp_path / "villages")
    (tmp_path / "bases").mkdir()
    Image.new("RGB", (1280, 720)).save(tmp_path / "bases" / "home.png")
    monkeypatch.setattr(config, "INPUTS_DIR", tmp_path)
    monkeypatch.setattr(main, "get_llm", lambda: None)
    c = TestClient(main.app)
    r = c.post("/village/scout", json={"village_file": "village_01.json", "image_file": "home.png",
                                       "now": "2026-12-05T12:00:00Z"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["markers"] and body["lines"] and body["summary"]
    text = "\n".join(body["lines"])
    for word in ("STORAGES", "BUILDERS", "WAR", "UPGRADE NEXT", "PLACEMENT"):
        assert word in text
    assert c.post("/village/scout", json={"image_file": "home.png"}).status_code == 400  # no file, no AI key


def _png(w=1280, h=720) -> bytes:
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h)).save(buf, "PNG")
    return buf.getvalue()


def test_read_grid_builds_calibration_from_corners():
    from app import vision
    llm = FakeLLM({"vision": [{"top": [100, 500], "right": [500, 900], "bottom": [900, 500], "left": [500, 100],
                               "builder_button": [10, 450, 60, 550]}]})
    g = vision.read_grid(_png(), llm)
    cal = g["calibration"]
    px, py = cal.to_image(22, 22)  # grid centre -> screen centre
    assert abs(px - 640) < 2 and abs(py - 360) < 2
    assert g["builder_button"] == {"u": 0.5, "v": 0.035}


def test_rank_upgrade_rows_picks_and_says_wait():
    rows = [{"name": "Air Defense", "level": 14, "cost": 5_000_000, "resource": "gold", "hours": 100, "box": [100, 100, 150, 400]},
            {"name": "Archer Queen", "level": 99, "cost": 100_000, "resource": "dark_elixir", "hours": 150, "box": [200, 100, 250, 400]},
            {"name": "Mystery Thing", "box": [300, 100, 350, 400]}]
    v = sample(1).model_copy(update={"rules": ["no hero upgrades during CWL"],
                                     "war": WarSchedule(type="CWL", battle_start="2026-12-06T08:00:00Z")})
    out = vg.rank_upgrade_rows(rows, v, NOW)   # 100h defense, CWL attacks in 20h: it would be broken in the war
    assert out["verdict"] == "wait" and {r["type"]: r["war_clash"] for r in out["ranked"]}["AirDefense"]
    calm = v.model_copy(update={"war": WarSchedule()})
    out = vg.rank_upgrade_rows(rows, calm, NOW)
    assert out["verdict"] == "upgrade" and out["best"]["type"] == "AirDefense"
    assert sorted(r["type"] for r in out["ranked"]) == ["AirDefense", "Archer Queen"]  # unknown row dropped
    busy = v.model_copy(update={"builders": [{"id": 1, "busy_until": "2026-12-09T00:00:00Z", "task": "x"}]})
    assert vg.rank_upgrade_rows(rows, busy.model_copy(update={"war": WarSchedule()}), NOW)["verdict"] == "wait"


def test_moves_and_layout_steps():
    placed, _ = vg.place(Village(town_hall=16))
    seen = [type("B", (), {"type": "TownHall", "x": 10.0, "y": 10.0})()]

    moves = vg.plan_moves(seen, placed)
    assert moves and moves[0]["type"] == "TownHall" and moves[0]["to"] == {"x": 22, "y": 22}
    steps = vg.layout_steps(placed, [{"name": "Town Hall", "box": [900, 0, 990, 80]}])
    assert steps[0]["type"] == "TownHall" and steps[0]["tray"] == [900, 0, 990, 80]
    assert len(steps) == sum(p.type != "Wall" for p in placed) + 1 and steps[-1]["type"] == "Wall"


def test_overlay_jobs_poll_until_done(monkeypatch, tmp_path):
    import shutil
    import time as _t
    from fastapi.testclient import TestClient
    from PIL import Image
    from app import config, main
    shutil.copytree(config.INPUTS_DIR / "villages", tmp_path / "villages")
    (tmp_path / "bases").mkdir()
    Image.new("RGB", (1280, 720)).save(tmp_path / "bases" / "home.png")
    monkeypatch.setattr(config, "INPUTS_DIR", tmp_path)
    monkeypatch.setattr(main, "get_llm", lambda: None)
    with TestClient(main.app) as c:
        jid = c.post("/village/layout-guide", json={"village_file": "village_01.json", "image_file": "home.png",
                                                    "background": True}).json()["job"]
        for _ in range(200):
            j = c.get(f"/jobs/{jid}").json()
            if j["state"] != "running":
                break
            _t.sleep(0.05)
        assert j["state"] == "done", j
        steps = j["result"]["steps"]
        assert steps[0]["type"] == "TownHall" and abs(steps[0]["to_uv"]["u"] - 0.5) < 0.01
        assert c.get("/jobs/nope").status_code == 404


def test_defense_upgrade_that_clashes_with_war_is_demoted():
    rows = [{"name": "Inferno Tower", "level": 9, "cost": 5_000_000, "resource": "gold", "hours": 200, "box": [100, 100, 150, 400]},
            {"name": "Army Camp", "level": 12, "cost": 5_000_000, "resource": "elixir", "hours": 100, "box": [200, 100, 250, 400]}]
    v = sample(1).model_copy(update={"war": WarSchedule(type="regular", battle_start="2026-12-06T08:00:00Z")})
    out = vg.rank_upgrade_rows(rows, v, NOW)   # 200h defense can't finish before battle day (20h away)
    by = {r["type"]: r for r in out["ranked"]}
    assert by["InfernoTower"]["war_clash"] and not by["ArmyCamp"]["war_clash"]
    assert out["best"]["type"] == "ArmyCamp"
    far = sample(1).model_copy(update={"war": WarSchedule()})
    assert not vg.rank_upgrade_rows(rows, far, NOW)["ranked"][0]["war_clash"]


def test_base_needs_pick_the_weaker_side():
    v = sample(1)
    weak_air = v.model_copy(update={"buildings": [b.model_copy(update={"level": 1}) if b.type == "AirDefense" else b
                                                  for b in v.buildings]})
    n = vg.base_needs(weak_air)
    assert n["air"] < n["ground"]
    rows = [{"name": "Air Defense", "level": 2, "cost": 100, "resource": "gold", "hours": 10, "box": [1, 1, 50, 50]},
            {"name": "Cannon", "level": 22, "cost": 100, "resource": "gold", "hours": 10, "box": [60, 1, 90, 50]}]
    out = vg.rank_upgrade_rows(rows, weak_air.model_copy(update={"war": WarSchedule()}), NOW)
    assert out["best"]["type"] == "AirDefense"


def test_markers_carry_level1_building_art():
    placed, _ = vg.place(Village(town_hall=16))
    m = vg.screen_markers(placed, vg.default_calibration(1280, 720))
    by = {x["type"]: x for x in m}
    assert by["TownHall"]["image"].endswith("/buildings/home-village/town_hall/level_1.webp")
    assert by["XBow"]["image"].endswith("/x-bow/level_1.webp")
    assert by["MultiArcherTower"]["image"].endswith("/multi-archer_tower/level_1.webp")
    assert by["BuilderHut"]["image"].endswith("/builder%27s_hut/level_1.webp")
    assert by["Wall"]["image"].endswith("/wall/level_1.webp")


def test_layout_guide_uses_the_guide_corners(monkeypatch, tmp_path):
    import shutil
    from fastapi.testclient import TestClient
    from PIL import Image
    from app import config, main
    shutil.copytree(config.INPUTS_DIR / "villages", tmp_path / "villages")
    (tmp_path / "bases").mkdir()
    Image.new("RGB", (1000, 500)).save(tmp_path / "bases" / "home.png")
    monkeypatch.setattr(config, "INPUTS_DIR", tmp_path)
    monkeypatch.setattr(main, "get_llm", lambda: None)
    corners = [[0.5, 0.1], [0.9, 0.5], [0.5, 0.9], [0.1, 0.5]]   # a diamond: the grid centre is the screen centre
    with TestClient(main.app) as c:
        r = c.post("/village/layout-guide", json={"village_file": "village_01.json", "image_file": "home.png",
                                                  "corners": corners})
    assert r.status_code == 200, r.text
    th = r.json()["steps"][0]
    assert th["type"] == "TownHall" and abs(th["to_uv"]["u"] - 0.5) < 0.01 and abs(th["to_uv"]["v"] - 0.5) < 0.01
    assert any("corner guides" in n for n in r.json()["notes"])


def _scenario(extra_war_hours=40):
    """Idle lab, two builders finishing in 3h, a hero worth upgrading, war attacks in `extra_war_hours`."""
    soon = (NOW + __import__("datetime").timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    battle = (NOW + __import__("datetime").timedelta(hours=extra_war_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return sample(1).model_copy(update={
        "builders": [{"id": 1, "busy_until": soon, "task": "Cannon 22"}, {"id": 2, "busy_until": soon, "task": "Archer Tower 21"},
                     {"id": 3, "busy_until": None, "task": None}],
        "laboratory": {"busy_until": None, "task": None},
        "heroes": [{"name": "Archer Queen", "level": 88, "maxLevel": 100}],
        "resources": {"gold": 9_000_000, "elixir": 12_000_000, "dark_elixir": 370_000},
        "war": WarSchedule(type="regular", battle_start=battle)})


def test_idle_lab_gets_research_and_builders_are_scheduled_around_busy_ones():
    final, events = run(_scenario())
    plan = final["plan"]
    assert plan.lab.idle
    lab_steps = [s for s in plan.sequence if s.slot == "lab"]
    assert lab_steps and lab_steps[0].builder == 0 and lab_steps[0].affordable_now
    assert any("Laboratory is idle" in r for r in lab_steps[0].reasons)
    # builders 1 and 2 are busy for 3h: nothing is scheduled on them before they free up
    soon = vg.parse_time("2026-12-05T15:00:00Z")
    for s in plan.sequence:
        if s.slot == "builder" and s.builder in (1, 2):
            assert vg.parse_time(s.start) >= soon
    text = " ".join(e.content for e in events)
    assert "Laboratory idle" in text and "2 builders finishing within 3h" in text
    assert "Lab is idle" in plan.briefing


def test_hero_upgrade_never_runs_on_war_day():
    final, _ = run(_scenario(extra_war_hours=40))
    plan = final["plan"]
    battle, b_end = vg.parse_time(plan.war.battle_start), vg.parse_time(plan.war.battle_end)
    heroes = [s for s in plan.sequence if s.category == "hero"]
    assert heroes
    for s in heroes:   # a long hero upgrade can't finish before the attacks: it waits until the war is over
        start, end = vg.parse_time(s.start), vg.parse_time(s.end)
        assert end <= battle or start >= b_end
        assert s.war_impact != "hero_unavailable"
    # with the hero as the only real candidate, the free builder would start it now: the planner delays it instead
    v = _scenario().model_copy(update={"buildings": [], "troops": []})
    war = vg.normalize_war(v.war)
    rules = vg.parse_rules([])
    res = vg.resource_status(v)
    w, _ = vg.weights(v, vg.progress(v), res, war, NOW, rules)
    hero = next(s for s in vg.sequence(v, NOW, war, w, res, vg.builder_status(v, NOW), rules) if s.category == "hero")
    assert vg.parse_time(hero.start) >= vg.parse_time(war.battle_end) and any("delayed" in r for r in hero.reasons)
    # and the Chief Reviewer verifies it: no blocking issue about heroes
    assert not [i for i in plan.issues if i.severity == "block" and "attacks" in i.message]


# ---------- scrolled Builders list, lab war rule, autopilot ----------

def test_merge_rows_keeps_an_upgrade_seen_on_two_screens_once():
    p1 = [{"name": "Cannon", "level": 22, "box": [1, 1, 9, 9]}, {"name": "Air Defense", "level": 15, "box": [10, 1, 19, 9]}]
    p2 = [{"name": "air defense", "level": 15, "box": [1, 1, 9, 9]}, {"name": "Army Camp", "level": 12, "box": [10, 1, 19, 9]}]
    rows = vg.merge_rows([p1, p2])
    assert [(r["name"], r["page"]) for r in rows] == [("Cannon", 0), ("Air Defense", 0), ("Army Camp", 1)]
    assert vg.find_row(p2, "Army Camp")["box"] == [10, 1, 19, 9] and vg.find_row(p2, "Cannon") is None


def test_lab_research_waits_when_war_is_near_unless_it_finishes_first():
    def lab_reasons(battle_hours):
        v = sample(1).model_copy(update={"war": WarSchedule(
            type="regular", battle_start=(NOW + __import__("datetime").timedelta(hours=battle_hours)).strftime("%Y-%m-%dT%H:%M:%SZ"))})
        final, _ = run(v)
        s = next(s for s in final["plan"].sequence if s.slot == "lab")
        return s, " | ".join(s.reasons)
    near, why = lab_reasons(24)            # ~170h research, attacks in 24h
    assert "war is near" in why and near.score < 5
    far, why = lab_reasons(24 * 20)        # war is 20 days away: no restriction
    assert "war is near" not in why
    short, why = lab_reasons(24 * 8)       # 8 days out: research (7d) done before the attacks
    assert "war is near" not in why


def _png_bytes(seed: int) -> bytes:
    import io
    import random
    from PIL import Image, ImageDraw
    rnd = random.Random(seed)
    im = Image.new("RGB", (320, 180), (30, 30, 30))
    d = ImageDraw.Draw(im)
    for _ in range(14):
        x, y = rnd.randint(0, 280), rnd.randint(0, 150)
        d.rectangle([x, y, x + rnd.randint(20, 90), y + rnd.randint(10, 40)], fill=(rnd.randint(60, 250),) * 3)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def test_scan_session_keeps_only_new_screens(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app import capture, config, main
    (tmp_path / "bases").mkdir()
    monkeypatch.setattr(config, "INPUTS_DIR", tmp_path)
    shots = iter([_png_bytes(1), _png_bytes(1), _png_bytes(2), _png_bytes(1), _png_bytes(3)])
    monkeypatch.setattr(capture, "capture", lambda source=None: (next(shots), "fake"))
    c = TestClient(main.app)
    r = c.post("/village/scan?reset=true").json()
    assert r["new"] and r["pages"] == 1
    assert not c.post("/village/scan").json()["new"]            # same screen again (idle)
    assert c.post("/village/scan").json()["new"]                # the list moved
    assert not c.post("/village/scan").json()["new"]            # scrolled back to a screen we already have
    r = c.post("/village/scan").json()
    assert r["new"] and r["pages"] == 3 and len(r["names"]) == 3


def test_upgrade_pick_reads_all_scanned_screens_then_circles_the_row(monkeypatch, tmp_path):
    import shutil
    from fastapi.testclient import TestClient
    from app import config, main
    shutil.copytree(config.INPUTS_DIR / "villages", tmp_path / "villages")
    (tmp_path / "bases").mkdir()
    for n in ("p1.png", "p2.png"):
        (tmp_path / "bases" / n).write_bytes(_png_bytes(hash(n) % 50))
    monkeypatch.setattr(config, "INPUTS_DIR", tmp_path)
    page1 = {"rows": [{"name": "Cannon", "level": 22, "cost": 100, "resource": "gold", "hours": 10, "box": [100, 100, 150, 400]}],
             "gold": 5_000_000, "builders_free": 1, "builders_total": 3}
    page2 = {"rows": [{"name": "Air Defense", "level": 15, "cost": 100, "resource": "gold", "hours": 10, "box": [200, 100, 250, 400]}],
             "gold": 5_000_000, "builders_free": 1, "builders_total": 3}
    monkeypatch.setattr(main, "get_llm", lambda: FakeLLM({"vision": [page1, page2]}))
    c = TestClient(main.app)
    body = {"village_file": "village_01.json", "image_files": ["p1.png", "p2.png"], "now": "2026-12-05T12:00:00Z",
            "rules": []}
    r = c.post("/village/upgrade-pick", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["pages"] == 2 and {x["type"] for x in out["ranked"]} == {"Cannon", "AirDefense"}
    # "find it": one screen, the chosen upgrade's row is circled
    locate = {"village_file": "village_01.json", "image_files": ["p2.png"], "target": "Air Defense",
              "now": "2026-12-05T12:00:00Z"}
    monkeypatch.setattr(main, "get_llm", lambda: FakeLLM({"vision": [page2]}))
    r = c.post("/village/upgrade-pick", json=locate).json()
    assert r["found"] and r["marker"]["label"] == "TAP: Air Defense" and abs(r["marker"]["v"] - 0.225) < 0.001
    monkeypatch.setattr(main, "get_llm", lambda: FakeLLM({"vision": [page1]}))
    r = c.post("/village/upgrade-pick", json=locate).json()
    assert not r["found"] and r["marker"] is None


def test_autopilot_reminders_are_sent_once(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    main._alerts.clear()
    main._sent.clear()
    c = TestClient(main.app)
    r = c.post("/village/watch", json={"village_file": "village_01.json"}).json()
    assert r["ok"] and r["new_alerts"] >= 1 and r["interval_min"] >= 5
    alerts = c.get("/village/alerts").json()
    assert alerts["watching"] and any(a["kind"] in ("lab", "builder") for a in alerts["alerts"])
    again = c.post("/village/watch", json={"village_file": "village_01.json"}).json()
    assert again["new_alerts"] == 0                        # same situation: not announced twice
    assert c.get(f"/village/alerts?after={alerts['next']}").json()["alerts"] == []
    assert c.post("/village/watch", json={"village_file": "nope.json"}).status_code == 404   # a bad file is rejected


# ---------- Village Finder: scout my own village ----------

def test_builders_panel_and_lab_screen_reads_are_validated():
    from app import vision
    png = _png_bytes(1)
    busy = vision.read_builders_panel(png, FakeLLM({"vision": [{"busy": [
        {"task": "Cannon 22", "hours_left": 5.5}, {"task": "x", "hours_left": -3}, {"hours_left": 2}, "junk"]}]}))
    assert busy == [{"task": "Cannon 22", "hours_left": 5.5}]
    lab = vision.read_lab_screen(png, FakeLLM({"vision": [{
        "researching": {"name": "Dragon", "hours_left": 30},
        "rows": [{"name": "Hog Rider", "level": 12, "cost": 7_000_000, "resource": "elixir", "hours": 96},
                 {"name": "Bad", "level": 9999, "cost": -1, "resource": "gems", "hours": "soon"}, {"nope": 1}]}]}))
    assert lab["researching"] == {"name": "Dragon", "hours_left": 30.0}
    assert lab["rows"][0]["cost"] == 7_000_000
    assert lab["rows"][1] == {"name": "Bad", "level": None, "cost": None, "resource": "elixir", "hours": None}


def _scouted_village():
    base = Village(town_hall=16)
    seen = [VillageBuilding(type="Cannon", level=20, x=10, y=10), VillageBuilding(type="AirDefense", level=13, x=20, y=20)]
    build_rows = [{"name": "Cannon", "level": 21, "cost": 1_234_567, "resource": "gold", "hours": 12.0},
                  {"name": "Air Defense", "level": 14, "cost": 2_222_222, "resource": "gold", "hours": 20.0}]
    lab = {"researching": {"name": "Dragon", "hours_left": 30.0},
           "rows": [{"name": "Hog Rider", "level": 12, "cost": 7_000_000, "resource": "elixir", "hours": 96.0}]}
    return vg.build_snapshot(base, {"gold": 5_000_000, "elixir": 8_000_000, "dark_elixir": 100_000,
                                    "builders_free": 1, "builders_total": 3}, seen, 16,
                             [{"task": "Mortar 15", "hours_left": 3.0}, {"task": "X-Bow 10", "hours_left": 40.0}],
                             build_rows, lab, NOW)


def test_snapshot_holds_builders_lab_and_what_the_game_offers():
    v, summary = _scouted_village()
    st = vg.builder_status(v, NOW)
    assert [b.busy for b in st] == [True, True, False] and summary["builders_free"] == 1
    lb = vg.lab_status(v, NOW)
    assert not lb.idle and lb.task == "Dragon"
    assert summary["upgradable"] == 2 and summary["lab_options"] == 1
    # the planner uses the cost and time the game showed, and says so
    cands = {c["id"]: c for c in vg.candidates(v, NOW)}
    cannon = next(c for c in cands.values() if c["building"] == "Cannon" and c["to"] == 21)
    assert cannon["cost"] == 1_234_567 and cannon["hours"] == 12.0 and cannon["verified"]
    hog = cands["Hog Rider#lab"]
    assert hog["lab"] and hog["cost"] == 7_000_000 and hog["to"] == 12
    assert any("Village scouted" in ln for ln in vg.scout_lines(v, summary, NOW))


def test_village_finder_saves_and_reminds_every_two_days(monkeypatch):
    import time as _t
    from app import config, village_finder as vf
    assert vf.latest() is None
    assert [a["key"] for a in vf.scout_alert()] == ["scout-never"]
    v, summary = _scouted_village()
    sid = vf.save(v.model_dump(), summary)
    snap = vf.latest()
    assert snap["id"] == sid and Village.model_validate(snap["village"]).upgradable[0]["name"] == "Cannon"
    assert vf.scout_alert() == []                                    # fresh: nothing to remind
    old = _t.time() + 2.5 * 86400                                    # 2.5 days later
    monkeypatch.setattr(vf.time, "time", lambda: old)
    alert = vf.scout_alert()
    assert alert[0]["key"] == f"scout-old:{sid}" and "days old" in alert[0]["text"]
    assert vf.history()[0]["id"] == sid and "village" not in vf.history()[0]
    assert config.SCOUT_REMINDER_DAYS == 2


def test_self_scout_endpoint_saves_then_plans_from_the_saved_village(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app import config, main
    (tmp_path / "bases").mkdir()
    for n in ("home.png", "builders.png", "build1.png", "lab1.png"):
        (tmp_path / "bases" / n).write_bytes(_png_bytes(hash(n) % 40))
    monkeypatch.setattr(config, "INPUTS_DIR", tmp_path)
    everything = {  # one reply that satisfies every reader (the fake model can't tell them apart)
        "gold": 5_000_000, "elixir": 8_000_000, "dark_elixir": 100_000, "builders_free": 1, "builders_total": 3,
        "town_hall_level": 16, "buildings": [["TownHall", 400, 400, 520, 600, 16, 0.9], ["Cannon", 100, 100, 160, 200, 21, 0.9]],
        "busy": [{"task": "Mortar 15", "hours_left": 3.0}],
        "researching": {"name": "Dragon", "hours_left": 30.0},
        "rows": [{"name": "Cannon", "level": 22, "cost": 1_234_567, "resource": "gold", "hours": 12.0,
                  "box": [100, 100, 150, 400]}]}
    monkeypatch.setattr(main, "get_llm", lambda: FakeLLM({"vision": [everything]}))
    c = TestClient(main.app)
    assert c.get("/village/snapshot").json() == {"snapshot": None, "scout_due": True}
    assert c.post("/village/plan", json={}).status_code == 400            # nothing scouted yet
    r = c.post("/village/self-scout", json={"home_file": "home.png", "builders_file": "builders.png",
                                            "build_files": ["build1.png"], "lab_files": ["lab1.png"]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["summary"]["town_hall"] == 16 and out["summary"]["upgradable"] == 1 and not out["summary"]["lab_idle"]
    assert out["summary"]["buildings"] == 2, out["notes"]          # the home screen's buildings are read, not 0
    text = "\n".join(out["lines"])
    for word in ("WAR", "YOU HAVE", "START NOW"):
        assert word in text
    assert out["speech"].startswith("Village scouted and saved.")
    snap = c.get("/village/snapshot").json()
    assert snap["snapshot"]["id"] == out["id"] and snap["scout_due"] is False
    plan = c.post("/village/plan", json={}).json()["plan"]                # now plans from the saved village
    assert plan["town_hall"] == 16 and plan["lab"]["idle"] is False
    assert c.post("/village/self-scout", json={}).status_code == 400


def test_autopilot_tells_you_to_scout_when_you_never_have(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    main._alerts.clear()
    main._sent.clear()
    c = TestClient(main.app)
    assert c.post("/village/watch", json={}).json()["ok"]
    alerts = c.get("/village/alerts").json()["alerts"]
    assert any(a["kind"] == "scout" and "scouted your village" in a["text"] for a in alerts)


def test_advice_reports_the_war_phases_and_what_to_start():
    war = WarSchedule(type="regular", prep_start="2026-12-06T08:00:00Z", battle_start="2026-12-07T07:00:00Z")
    v = sample(1).model_copy(update={"war": war, "laboratory": {"busy_until": None, "task": None}})
    final, _ = run(v)
    lines, speech = vg.advice(final["plan"], NOW)
    text = "\n".join(lines)
    assert "war coming: preparation starts in" in text and "attacks 12-07 07:00 UTC" in text.replace("·  attacks", "attacks").replace("  ", " ") or "12-07 07:00" in text
    assert "START NOW" in text and "YOU HAVE" in text and "Needs most" in text
    assert "war attack period starts in" in speech and "builders are free" in speech
    # phases
    assert "PREPARATION is on" in vg.war_lines(vg.normalize_war(war), datetime(2026, 12, 6, 20, tzinfo=timezone.utc))[0]
    assert "ATTACKS are on now" in vg.war_lines(vg.normalize_war(war), datetime(2026, 12, 7, 12, tzinfo=timezone.utc))[0]
    assert "No war right now" in vg.war_lines(WarSchedule(), NOW)[0] and "unknown" in vg.war_lines(WarSchedule(), NOW, known=False)[0]


def test_advice_endpoint_uses_the_saved_village_without_screenshots(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main, village_finder as vf
    c = TestClient(main.app)
    assert c.post("/village/advice", json={}).status_code == 400       # nothing scouted, no file
    v, summary = _scouted_village()
    vf.save(v.model_dump(), summary)
    r = c.post("/village/advice", json={}).json()
    assert "START NOW" in "\n".join(r["lines"]) and r["speech"]


def test_scan_stops_at_max_pages(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app import capture, config, main
    (tmp_path / "bases").mkdir()
    monkeypatch.setattr(config, "INPUTS_DIR", tmp_path)
    shots = iter([_png_bytes(i) for i in range(1, 8)])
    monkeypatch.setattr(capture, "capture", lambda source=None: (next(shots), "fake"))
    c = TestClient(main.app)
    res = [c.post("/village/scan?max_pages=4" + ("&reset=true" if i == 0 else "")).json() for i in range(6)]
    assert [r["pages"] for r in res] == [1, 2, 3, 4, 4, 4] and not res[4]["new"]


def test_builders_counter_on_the_build_list_wins_and_eagle_is_not_rebuilt():
    from app import vision
    png = _png_bytes(3)
    scr = vision.read_build_screen(png, FakeLLM({"vision": [{"rows": [
        {"name": "Cannon", "level": 21, "cost": 5, "resource": "gold", "hours": 3, "box": [1, 1, 20, 50]}],
        "builders_free": 4, "builders_total": 5}]}))
    assert scr["builders_free"] == 4 and scr["builders_total"] == 5 and scr["rows"][0]["name"] == "Cannon"
    bad = vision.read_build_screen(png, FakeLLM({"vision": [{"rows": [], "builders_free": 6, "builders_total": 5}]}))
    assert bad["builders_free"] is None
    # the home-screen HUD said 0 free; the Build list says 4/5: 4 are free
    seen = [VillageBuilding(type="Cannon", level=20, x=10, y=10)]       # the Eagle Artillery was missed by the screenshot read
    v, summary = vg.build_snapshot(Village(town_hall=16), {"builders_free": 0, "builders_total": 5}, seen, 16, None,
                                   [{"name": "Cannon", "level": 21, "cost": 1, "resource": "gold", "hours": 1}], None, NOW,
                                   builders=(4, 5))
    assert summary["builders_free"] == 4 and summary["builders_total"] == 5
    cands = vg.candidates(v, NOW)
    assert not [c for c in cands if c["new"]], "a screenshot-read village must not suggest building what it merely missed"
    # but the game's own list can say it: a row at level 1 means it really is new
    v2, _ = vg.build_snapshot(Village(town_hall=16), None, seen, 16, None,
                              [{"name": "Eagle Artillery", "level": 1, "cost": 1, "resource": "gold", "hours": 1}], None, NOW)
    assert [c for c in vg.candidates(v2, NOW) if c["building"] == "EagleArtillery" and c["new"]]
    # a row the layout read produced no candidate for still becomes one (the game is the authority)
    v3, _ = vg.build_snapshot(Village(town_hall=16), None, seen, 16, None,
                              [{"name": "Eagle Artillery", "level": 6, "cost": 9, "resource": "gold", "hours": 9}], None, NOW)
    eagle = [c for c in vg.candidates(v3, NOW) if c["building"] == "EagleArtillery"]
    assert eagle and eagle[0]["from"] == 5 and eagle[0]["verified"] and not eagle[0]["new"]
    # base analysis: unseen buildings are unknown, not level 0
    assert vg.base_needs(v3)["ground"] > 0.5


def test_runs_are_kept_as_sessions_for_the_dashboard(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    monkeypatch.setattr(main, "get_llm", lambda: None)
    c = TestClient(main.app)
    assert c.get("/sessions").json() == {"sessions": []}
    assert c.post("/village/plan", json={"village_file": "village_01.json", "now": "2026-12-05T12:00:00Z"}).status_code == 200
    r = c.post("/run", json={"layout_file": "anti_ground_th16.json", "attacker_file": "sample_attacker_th16.json",
                             "defender_file": "sample_defender_th16.json", "rules": ["no air attacks"]})
    assert r.status_code == 200, r.text
    sess = c.get("/sessions").json()["sessions"]
    assert [s["kind"] for s in sess] == ["battle", "village"]                 # newest first
    assert {"Scout", "Tactician", "Critic", "Reviewer"} <= set(sess[0]["agents"])
    assert sess[0]["agents"]["Critic"]["rejected"] >= 1                        # the "no air" rule made the Critic reject
    assert {"Architect", "Economist", "Chief Reviewer"} <= set(sess[1]["agents"])
    full = c.get(f"/sessions/{sess[0]['id']}").json()
    assert full["events"][0]["agent"] == "System" and any(e["type"] == "critique" for e in full["events"])
    assert "data" not in full["events"][0] and c.get("/sessions/9999").status_code == 404
