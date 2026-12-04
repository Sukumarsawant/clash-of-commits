import json

from app import config
from app.graph import run_battle
from app.schemas import BaseLayout


def load_base(name="base_01") -> BaseLayout:
    return BaseLayout.model_validate(json.loads((config.DATA_DIR / "bases" / f"{name}.json").read_text()))


def test_critic_rejects_once_then_approves():
    events = []
    final = run_battle(load_base(), events.append)
    agents = [e.agent for e in events]
    assert agents == ["System", "Scout", "Tactician", "Critic", "Tactician", "Critic", "Reviewer", "System"]
    rejections = [e for e in events if e.rejected]
    assert len(rejections) == 1 and rejections[0].agent == "Critic"
    assert final["approved"] is True
    assert "Funnel" in final["plan"]["summary"] or "funnel" in final["plan"]["summary"]


def test_scout_finds_threats():
    events = []
    run_battle(load_base("base_02"), events.append)
    scout = next(e for e in events if e.agent == "Scout")
    assert "Inferno" in scout.content
