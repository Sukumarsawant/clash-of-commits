"""Critic plan-coherence checks (idea from fengfeng-zi/aicoc) and the strategist seeing the screenshot."""
from app import army, guardrails, tactics
from app.agents import tactician
from app.agents.base import Ctx
from app.analysis import analyze
from app.schemas import Phase, Point, SpellDrop, Threat
from conftest import FakeLLM, layout, load_json


def _plan():
    a = analyze(layout("anti_ground_th16"))
    arm = army.from_player(load_json("inputs/profiles/sample_attacker_th16.json"), source="file")
    return a, tactics.rank(a, arm, top=1)[0]


def test_steps_naming_another_side_are_flagged():
    a, sc = _plan()
    other = next(s for s in ("top-left", "top-right", "bottom-right", "bottom-left") if s != sc.entry_side)
    sc.phases = [Phase(t=0, text=f"Deploy the funnel from the {other} side"), Phase(t=10, text="Send the main pack"),
                 Phase(t=40, text="Heroes clean up")]
    msgs = [i.message for i in guardrails.check_plan(sc, a)]
    assert any("steps say to start from the " + other in m for m in msgs)


def test_too_few_steps_and_unanswered_threat_near_entry():
    a, sc = _plan()
    sc.phases = [Phase(t=0, text="go")]
    sc.entry_point = Point(x=10, y=10)
    sc.spell_drops = []
    a.key_threats = [Threat(type="InfernoTower", x=14, y=12, targets="both", level=8, range_min=0, range_max=9, dps=100)]
    msgs = [i.message for i in guardrails.check_plan(sc, a)]
    assert any("fewer than 3" in m for m in msgs)
    assert any("InfernoTower (level 8)" in m and "no spell or step" in m for m in msgs)
    # a Freeze on it, or a step naming it, answers the threat
    sc.spell_drops = [SpellDrop(spell="Freeze Spell", x=14.5, y=12, t=30, why="freeze inferno")]
    assert not any("InfernoTower" in i.message for i in guardrails.check_plan(sc, a))
    sc.spell_drops = []
    sc.phases = [Phase(t=0, text="a"), Phase(t=5, text="b"), Phase(t=30, text="Freeze the Inferno when the pack arrives")]
    assert guardrails.check_plan(sc, a) == []


class _Spy(FakeLLM):
    def __init__(self):
        super().__init__({"strategist": [{}]})
        self.images = []

    def json(self, prompt, *, system=None, image=None, mime="image/png", vision=False):
        self.images.append(image)
        return super().json(prompt, system=system, image=image, mime=mime, vision=vision)


def test_strategist_gets_the_base_screenshot():
    from test_scout import png
    spy = _Spy()
    ctx = Ctx(emit=lambda e: None, llm=spy)
    a = analyze(layout("anti_ground_th16"))
    arm = army.from_player(load_json("inputs/profiles/sample_attacker_th16.json"), source="file")
    state = {"analysis": a, "layout": layout("anti_ground_th16"), "armory": arm, "rules": [],
             "image": {"name": "x.png", "bytes": png(), "mime": "image/png"}}
    tactician.run(state, ctx)
    assert spy.images and spy.images[0] is not None and spy.images[0][:2] == b"\xff\xd8"  # a JPEG was attached
