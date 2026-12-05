"""Edge cases of the core modules: the small defensive branches (cancelled runs, failing providers, empty data,
unusual sides) that normal runs never reach. Each test pins the intended fallback."""
import asyncio
import math
from datetime import datetime, timezone

import pytest

from app import analysis, config, gamedata, memory, scout_check, sessions, vision
from app import enemy as enemy_mod
from app.agents import base, critic, scout, scout_critic, village_chief
from app.agents.base import Ctx
from app.analysis import analyze
from app.events import EventBus
from app.graph import build_graph, build_village_graph
from app.guardrails import Control, RunCancelled
from app.llm import LLMError
from app.schemas import (BaseLayout, Calibration, Defense, Point, ResourceStatus, UpgradeStep, Village,
                         WarSchedule)
from conftest import layout
from test_graph import inputs, run
from test_scout import png


class _Llm:
    """A stand-in provider: returns `reply`, or raises `exc`."""
    deadline = None
    on_fallback = None

    def __init__(self, reply=None, exc=None):
        self.reply, self.exc = reply, exc

    def json(self, prompt, system=None, image=None, mime=None, **kw):
        if self.exc:
            raise self.exc
        return self.reply


def tiny(*defs, th=16, source="vision"):
    return BaseLayout(name="t", town_hall=th, defenses=list(defs), source=source)


# ---------- agents.base: Ctx.ask never breaks a run ----------

def test_ctx_ask_fallbacks():
    ev = []
    ctx = Ctx(emit=ev.append, llm=_Llm({"a": 1}))
    assert ctx.ask("X", "p", "s") == {"a": 1}
    assert ctx.llm.deadline == ctx.deadline
    ctx.llm.on_fallback("model-a", "model-b", "boom")
    assert "switching to model-b" in ev[-1].content
    assert Ctx(emit=ev.append, llm=_Llm({}), cancelled=lambda: True).ask("X", "p", "s") is None
    failing = Ctx(emit=ev.append, llm=_Llm(exc=LLMError("down")))
    assert failing.ask("X", "p", "s") is None and "LLM unavailable" in ev[-1].content


# ---------- the Critic ----------

def test_critic_skips_malformed_llm_issues(monkeypatch):
    monkeypatch.setattr(config, "CRITIC_LLM", True)
    final, _ = run(inputs())
    out = critic.run({**final, "round": 0}, Ctx(emit=lambda e: None, llm=_Llm({"issues": [{"scenario": "x"}, "junk"]})))
    assert out["approved"]


def test_critic_last_round_keeps_only_the_survivors():
    final, _ = run(inputs())
    out = critic.run({**final, "round": 0, "rules": ["no air attacks"]}, Ctx(emit=lambda e: None, rounds=1))
    assert out["done"] and all(s.style != "air" for s in out["scenarios"])


# ---------- the Scout Critic ----------

def test_scout_critic_intel_skips_absent_types_and_reports_fixes():
    assert scout_critic._intel_text(analyze(tiny(Defense(type="TownHall", x=22, y=22)))) == ""
    dup = tiny(Defense(type="TownHall", x=22, y=22), Defense(type="Cannon", x=10, y=10),
               Defense(type="Cannon", x=10.5, y=10.2))
    ev = []
    out = scout_critic.run({"layout": dup}, Ctx(emit=ev.append))
    assert "Fixed:" in ev[-1].content and "dropped a duplicate" in ev[-1].content and out["scout_report"].fixes


def test_scout_critic_keeps_the_first_reading_when_the_second_look_is_worse():
    ev = []
    out = scout_critic.run({"layout": tiny(Defense(type="TownHall", x=22, y=22)),
                            "first_reading": layout("anti_ground_th16")}, Ctx(emit=ev.append))
    assert "not better" in ev[0].content and out["scout_report"].rescouted


# ---------- the Chief Reviewer (village) ----------

def _step(**kw):
    base_ = dict(order=1, id="x#1", building="Archer Queen", category="hero", from_level=1, to_level=2,
                 resource="gold", cost=1, hours=1.0, builder=1, start="2026-12-05T12:00:00Z",
                 end="2026-12-06T12:00:00Z", affordable_now=True, score=1.0)
    return UpgradeStep(**{**base_, **kw})


def test_village_chief_blocks_hero_overlap_and_a_rushed_town_hall():
    state = {"village": Village(town_hall=16), "war": WarSchedule(type="CWL", battle_start="2026-12-06T00:00:00Z"),
             "sequence": [_step(war_impact="hero_unavailable", war_note="n"),
                          _step(id="th", building="TownHall", category="townhall")],
             "resources": [ResourceStatus(resource="gold", amount=1, cap=10**9, fill=0.0, status="ok")],
             "weights": {"townhall": 0.05}, "free_builders": 1}
    msgs = [i.message for i in village_chief.check(state) if i.severity == "block"]
    assert any("during the CWL attacks" in m for m in msgs) and any("rush the base" in m for m in msgs)


# ---------- the Scout agent ----------

def _ctx(**kw):
    ev = []
    return ev, Ctx(emit=ev.append, **kw)


def test_scout_identify_fallbacks():
    roster = {"kind": "war", "members": [{"tag": "#A", "name": "Foe", "th": 16, "map_position": 3}]}
    ev, ctx = _ctx(fetch_player=lambda tag: {})
    assert scout._identify({"roster": roster}, ctx, {"enemy_name": "zzz", "map_position": 99}) is None
    assert "Could not match" in ev[-1].content

    def down(tag):
        raise RuntimeError("API down")
    ev, ctx = _ctx(fetch_player=down)
    assert scout._identify({"roster": roster}, ctx, {"enemy_name": "Foe", "map_position": 3}) is None
    assert "API call failed" in ev[-1].content


def test_scout_second_look_failure_keeps_the_first_reading(monkeypatch):
    def boom(*a, **k):
        raise vision.VisionError("no")
    monkeypatch.setattr(vision, "read_base_full", boom)
    ev, ctx = _ctx(llm=_Llm({}))
    out = scout.run({"layout": layout("anti_ground_th16"), "rescout_hint": "look closer",
                     "image": {"bytes": b"x", "mime": "image/png", "name": "a.png"}}, ctx)
    assert out == {"rescout_hint": None, "rescouted": True, "rescout_raw": None}


def test_scout_screenshot_errors_and_capture_warnings(monkeypatch):
    img = {"bytes": png(), "mime": "image/png", "name": "a.png"}
    with pytest.raises(RuntimeError, match="needs an AI key"):
        scout.run({"layout": None, "image": img}, Ctx(emit=lambda e: None))

    def boom(*a, **k):
        raise LLMError("quota")
    monkeypatch.setattr(vision, "read_base_full", boom)
    with pytest.raises(RuntimeError, match="vision failed"):
        scout.run({"layout": None, "image": img}, Ctx(emit=lambda e: None, llm=_Llm({})))

    zoomed = BaseLayout(name="z", town_hall=16, source="vision",
                        calibration=Calibration(image_w=1280, image_h=720, origin_x=640, origin_y=0, tile_w=60, tile_h=45),
                        defenses=[Defense(type="TownHall", x=22, y=22), Defense(type="Mystery", x=10, y=10)])
    monkeypatch.setattr(vision, "read_base_full", lambda *a, **k: (zoomed, {"cached": False}))
    ev = []
    scout.run({"layout": None, "image": img}, Ctx(emit=ev.append, llm=_Llm({})))
    text = " ".join(e.content for e in ev)
    assert "Capture check" in text and "Unknown building types ignored" in text


# ---------- analysis ----------

def test_defense_damage_edge_cases():
    assert analysis._defense_dps({"dps": 100, "armed_from_th": 12}, 10) == 0.0          # not armed yet at this TH
    assert analysis._defense_dps({"dps": 100}, 10) == pytest.approx(100 * gamedata.th_factor(10))   # no level info


def test_landmark_without_candidates_and_every_entry_side():
    a = analyze(layout("anti_ground_th16"))
    assert analysis.landmark(a, Point(x=5, y=5), kinds=("NoSuchBuilding",)) == "the base edge"
    for side in ("top-left", "top-right", "bottom-right", "bottom-left"):
        entry, funnel = analysis.entry_geometry(a, side)
        assert 0 <= entry.x <= 44 and len(funnel) == 2


# ---------- small data helpers ----------

def test_gamedata_helpers_with_missing_data():
    assert gamedata.th_factor(3) == 0.3 and gamedata.th_factor(30) == 1.0
    assert gamedata._at_th({}, 5) is None
    assert gamedata.expected_count("NoSuchBuilding", 16) is None
    assert gamedata.typical_level("NoSuchBuilding", 16) is None


def test_scout_check_without_a_town_hall_and_with_a_group_gap(monkeypatch):
    lay = tiny(Defense(type="Cannon", x=10, y=10, confidence=0.2))
    _, rep = scout_check.review(lay)
    msgs = " ".join(i["message"] for i in rep.issues)
    assert "no Town Hall found" in msgs and "low confidence" in msgs and rep.confidence < 0.5
    monkeypatch.setattr(gamedata, "merge_groups", lambda: {"X": ["Y"]})
    assert scout_check._expected_in_group("X", 16, {}) is None


def test_missing_records_return_none_and_the_relative_layout_works_without_a_town_hall():
    assert memory.get_run(999999) is None
    assert sessions.save("battle", "t", []) is None
    lay = tiny(Defense(type="Cannon", x=3, y=4))
    assert lay.relative_to_town_hall() == [("Cannon", 3, 4)]


# ---------- event bus and graph cancellation ----------

def test_event_bus_drops_a_client_that_fails():
    class Broken:
        async def send_text(self, _):
            raise ConnectionError("gone")
    bus = EventBus()
    bus.clients.add(Broken())
    from app.schemas import AgentEvent
    asyncio.run(bus.broadcast(AgentEvent(agent="A", type="system", content="x")))
    assert not bus.clients and len(bus.history) == 1


def test_graph_nodes_stop_when_cancelled_or_paused_then_cancelled():
    ctx = Ctx(emit=lambda e: None, cancelled=lambda: True)
    with pytest.raises(RunCancelled):
        build_village_graph(ctx).invoke({"village": Village(town_hall=16), "round": 0, "issues": [], "excluded": []})
    control = Control()
    control.cancel()
    inp = inputs()
    with pytest.raises(RunCancelled):
        build_graph(Ctx(emit=lambda e: None), control).invoke({"round": 0, "issues": [], "excluded": [], "rules": [], **inp})

    paused = Control()
    paused.pause()
    paused.wait = lambda: paused.cancel()      # a human pressed Stop while the run was paused
    with pytest.raises(RunCancelled):
        build_graph(Ctx(emit=lambda e: None), paused).invoke({"round": 0, "issues": [], "excluded": [], "rules": [], **inp})
