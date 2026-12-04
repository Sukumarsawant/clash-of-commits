import pytest
from pydantic import ValidationError

from app.schemas import AgentEvent, BaseLayout, Defense, Plan, UpgradeItem


def test_event_defaults():
    e = AgentEvent(agent="Scout", type="thought", content="hi")
    assert e.mode == "battle" and e.rejected is False and e.ts > 0


def test_event_rejects_bad_type():
    with pytest.raises(ValidationError):
        AgentEvent(agent="x", type="nonsense", content="")


def test_defense_level_non_negative():
    with pytest.raises(ValidationError):
        Defense(type="Cannon", level=-1, x=0, y=0)


def test_relative_to_town_hall():
    b = BaseLayout(name="t", town_hall=16, defenses=[
        Defense(type="TownHall", level=16, x=20, y=20), Defense(type="Inferno", level=5, x=22, y=19)])
    assert ("Inferno", 2, -1) in b.relative_to_town_hall()


def test_plan_and_items():
    p = Plan(mode="village", items=[UpgradeItem(what="Lab: Dragon", builder=None)])
    assert p.approved is False and p.items[0].what.startswith("Lab")
