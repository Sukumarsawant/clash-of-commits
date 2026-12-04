"""Shared contract. Every agent emits AgentEvents; the dashboard renders them.

Layout conventions (borrowed as *ideas* from docs/REFERENCES.md):
- Defenses carry integer grid tiles (x, y) on a `grid_size` square grid.
- `BaseLayout.relative_to_town_hall()` gives Town-Hall-relative offsets so layouts
  compare independent of screen position (idea from JawadAhmadKhan04/COC).
"""
from __future__ import annotations

import time
from typing import Literal

from pydantic import BaseModel, Field

Mode = Literal["battle", "village"]
EventType = Literal["thought", "proposal", "critique", "verdict", "system"]


class AgentEvent(BaseModel):
    agent: str
    mode: Mode = "battle"
    type: EventType
    content: str
    rejected: bool = False  # set on critique/verdict events that reject a proposal
    round: int = 0
    tokens: int = 0
    ts: float = Field(default_factory=time.time)


class Defense(BaseModel):
    type: str
    level: int = Field(ge=0)
    x: int = Field(ge=0)
    y: int = Field(ge=0)


class BaseLayout(BaseModel):
    name: str
    town_hall: int = Field(ge=1)
    grid_size: int = 44
    defenses: list[Defense] = Field(default_factory=list)
    synthetic: bool = False  # True for hand-written sample data

    def relative_to_town_hall(self) -> list[tuple[str, int, int]]:
        th = next((d for d in self.defenses if d.type == "TownHall"), None)
        if th is None:
            return [(d.type, d.x, d.y) for d in self.defenses]
        return [(d.type, d.x - th.x, d.y - th.y) for d in self.defenses]


class UpgradeItem(BaseModel):
    what: str
    builder: int | None = None
    start: str | None = None  # ISO 8601
    end: str | None = None


class Plan(BaseModel):
    mode: Mode = "battle"
    summary: str = ""
    steps: list[str] = Field(default_factory=list)
    items: list[UpgradeItem] = Field(default_factory=list)
    approved: bool = False
    issues: list[str] = Field(default_factory=list)


EntityCategory = Literal[
    "defense", "resource", "troop", "hero", "spell", "town_hall", "other"
]


class DetectedEntity(BaseModel):
    label: str
    category: EntityCategory = "defense"
    x_pct: float = Field(ge=0.0, le=100.0)
    y_pct: float = Field(ge=0.0, le=100.0)
    priority: Literal["high", "medium", "low"] = "medium"
    note: str = ""


class TargetRecommendation(BaseModel):
    title: str
    x_pct: float = Field(ge=0.0, le=100.0)
    y_pct: float = Field(ge=0.0, le=100.0)
    action: str


class ScreenAnalyzeRequest(BaseModel):
    image_base64: str
    mode: Mode = "battle"
    note: str = ""
    screen_width: int | None = None
    screen_height: int | None = None


class ScreenAnalyzeResponse(BaseModel):
    analyzer: Literal["gemini-vision", "demo-stub"]
    town_hall_estimate: int | None = None
    summary: str
    recommended_army: list[str] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    entities: list[DetectedEntity] = Field(default_factory=list)
    targets: list[TargetRecommendation] = Field(default_factory=list)
    briefing: str = ""
    approved: bool = True
    events: int = 0
    image_bytes: int = 0
