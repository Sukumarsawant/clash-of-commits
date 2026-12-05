"""Shared contract between agents, API and dashboard.

Grid convention: the home village is a 44x44 tile grid; (x, y) are tile coordinates of a
building's centre. On screen the grid is isometric: +x goes down-right, +y goes down-left.
So the low-x edge is the base's top-left side, low-y is top-right, high-x bottom-right,
high-y bottom-left.
"""
from __future__ import annotations

import time
from typing import Literal

from pydantic import BaseModel, Field

GRID = 44
Mode = Literal["battle", "village"]
EventType = Literal["thought", "proposal", "critique", "verdict", "system", "error"]
Side = Literal["top-left", "top-right", "bottom-right", "bottom-left"]
SIDES: tuple[Side, ...] = ("top-left", "top-right", "bottom-right", "bottom-left")


class AgentEvent(BaseModel):
    agent: str
    mode: Mode = "battle"
    type: EventType
    content: str
    rejected: bool = False
    round: int = 0
    tokens: int = 0
    data: dict | None = None
    ts: float = Field(default_factory=time.time)


# ---------- base layout ----------

class Calibration(BaseModel):
    """Maps grid tiles to screenshot pixels (and back) for the overlay."""
    image_w: int
    image_h: int
    origin_x: float  # pixel position of grid point (0, 0)
    origin_y: float
    tile_w: float    # pixel width of one tile diamond
    tile_h: float

    def to_image(self, x: float, y: float) -> tuple[float, float]:
        return (self.origin_x + (x - y) * self.tile_w / 2, self.origin_y + (x + y) * self.tile_h / 2)

    @classmethod
    def from_corners(cls, corners: list[list[float]], image_w: int, image_h: int) -> "Calibration":
        """Exact mapping from the 4 village corners (top, right, bottom, left) as [u, v] screen fractions."""
        (tu, tv), (ru, _), (_, bv), (lu, _) = corners
        return cls(image_w=image_w, image_h=image_h, origin_x=tu * image_w, origin_y=tv * image_h,
                   tile_w=max((ru - lu) * image_w / GRID, 1.0), tile_h=max((bv - tv) * image_h / GRID, 1.0))

    def to_grid(self, px: float, py: float) -> tuple[float, float]:
        a = (px - self.origin_x) / (self.tile_w / 2)
        b = (py - self.origin_y) / (self.tile_h / 2)
        return ((a + b) / 2, (b - a) / 2)


class Defense(BaseModel):
    type: str
    level: int | None = Field(default=None, ge=0)
    x: float = Field(ge=0, le=GRID)
    y: float = Field(ge=0, le=GRID)
    confidence: float = Field(default=1.0, ge=0, le=1)


class Blocker(BaseModel):
    """Anything that makes the red no-deploy zone: a building footprint (size in tiles) or an outer-wall point (size 0)."""
    x: float
    y: float
    size: float = 0


class BaseLayout(BaseModel):
    name: str
    town_hall: int = Field(ge=1, le=20)
    grid_size: int = GRID
    defenses: list[Defense] = Field(default_factory=list)
    synthetic: bool = False
    source: Literal["json", "vision"] = "json"
    image: str | None = None
    calibration: Calibration | None = None
    blockers: list[Blocker] = Field(default_factory=list)  # every building + outer wall, for the red zone

    def relative_to_town_hall(self) -> list[tuple[str, float, float]]:
        th = next((d for d in self.defenses if d.type == "TownHall"), None)
        if th is None:
            return [(d.type, d.x, d.y) for d in self.defenses]
        return [(d.type, d.x - th.x, d.y - th.y) for d in self.defenses]


# ---------- attacker ----------

class Unit(BaseModel):
    name: str
    level: int | None = None
    max_level: int | None = None


class Armory(BaseModel):
    """What the attacker can bring: from the CoC API, a saved profile, or a custom army."""
    source: Literal["api", "cache", "file", "custom"]
    name: str = ""
    tag: str | None = None
    town_hall: int
    troops: dict[str, Unit] = Field(default_factory=dict)
    spells: dict[str, Unit] = Field(default_factory=dict)
    heroes: dict[str, Unit] = Field(default_factory=dict)
    sieges: dict[str, Unit] = Field(default_factory=dict)
    capacity_troops: int
    capacity_spells: int
    fixed_army: dict[str, int] | None = None   # custom army: use exactly this
    fixed_spells: dict[str, int] | None = None
    fixed_siege: str | None = None


# ---------- analysis + plans ----------

class Point(BaseModel):
    x: float
    y: float


class Threat(BaseModel):
    type: str
    x: float
    y: float
    targets: str
    level: int | None = None
    range_min: float
    range_max: float
    dps: float


class DefenseIntel(BaseModel):
    """One enemy building as the Scout understands it: level (read or estimated), real range, what it hits,
    damage at that level and its counter-profile. Troop matchups are computed from these."""
    i: int                       # index in BaseLayout.defenses
    type: str
    level: int | None = None
    level_source: Literal["read", "estimated", "clamped", "unknown"] = "unknown"
    max_level: int | None = None  # highest level this Town Hall allows
    x: float
    y: float
    side: str                    # top-left | top-right | bottom-right | bottom-left | core
    targets: str                 # air | ground | both
    range_min: float
    range_max: float
    dps: float                   # at this level
    splash: bool = False
    anti_tank: bool = False
    pushback: bool = False
    covers_core: bool = False    # the Town Hall core is inside its range


class ScoutReport(BaseModel):
    """The Scout Critic's verdict on the reading: how much of the base we trust, what is missing or fixed."""
    confidence: float = 1.0
    trusted_source: bool = False   # layout JSON given by the player (vs a screenshot reading)
    missing: dict[str, int] = Field(default_factory=dict)   # expected for this TH but not seen
    extra: dict[str, int] = Field(default_factory=dict)     # more than this TH allows (dropped)
    fixes: list[str] = Field(default_factory=list)
    issues: list[dict] = Field(default_factory=list)        # {"severity": "block"|"warn", "message": str}
    estimated_levels: int = 0
    read_levels: int = 0
    rescouted: bool = False


class Analysis(BaseModel):
    town_hall: int
    air_total: float
    ground_total: float
    air_share: float  # air-only / (air-only + ground-only) defense dps; ~0.66 is typical
    counts: dict[str, int]
    strength: dict[str, float] = Field(default_factory=dict)  # level-weighted counts per type
    features: dict[str, float] = Field(default_factory=dict)  # base shape: compact, splash_ground, splash_air, ad_spread
    sides: dict[str, dict[str, float]]
    weakest_side: dict[str, str]
    key_threats: list[Threat]
    core: Point
    cc: Point | None = None
    cc_central: bool = False
    extents: list[float]  # minx, miny, maxx, maxy
    mean_air: float
    mean_ground: float
    air_grid: list[list[float]]
    ground_grid: list[list[float]]
    unknown_types: list[str] = Field(default_factory=list)
    landmarks: list[dict] = Field(default_factory=list)  # every non-wall building: type, level, x, y
    enemy: dict | None = None  # official-API facts about the defender (TH, heroes); see enemy.summarize
    defenses: list[DefenseIntel] = Field(default_factory=list)  # every armed building with level/range/profile
    scout_report: ScoutReport | None = None  # filled by the Scout Critic


class SpellDrop(BaseModel):
    spell: str
    x: float
    y: float
    t: int
    why: str


class Phase(BaseModel):
    t: int
    text: str


class DeployStep(BaseModel):
    t: int                      # seconds after your first drop
    kind: Literal["troop", "spell", "hero", "siege"]
    unit: str
    count: int = 1
    x: float                    # tile on the 44x44 grid
    y: float
    note: str = ""


class AttackRequest(BaseModel):
    run_id: int | None = None          # the scouting run; default: the latest one
    image_file: str | None = None      # attack-screen screenshot already captured (else capture now)
    capture_source: str | None = None
    brought: dict | None = None        # skip reading the troop bar: {"troops": {...}, "spells": {...}, "heroes": [...], "siege": ...}
    # the village's 4 grass corners the player fitted on screen, as [u, v] screen fractions:
    # top, right, bottom, left (grid (0,0), (44,0), (44,44), (0,44)). Exact mapping instead of a guess.
    corners: list[list[float]] | None = Field(default=None, min_length=4, max_length=4)


class Scenario(BaseModel):
    id: str
    name: str
    style: str
    path: str
    army: dict[str, int]
    spells: dict[str, int]
    heroes: list[str]
    siege: str | None = None
    housing: int
    spell_housing: int
    capacity_troops: int
    capacity_spells: int
    entry_side: str
    entry_point: Point
    funnel: list[Point]
    spell_drops: list[SpellDrop]
    phases: list[Phase]
    availability: float
    p1: float  # P(at least 1 star)
    p2: float  # P(at least 2 stars)
    p3: float  # P(3 stars)
    reasons: list[str]
    missing: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    notes: str = ""
    memory: dict | None = None
    z: float = 0.0  # engine score behind p1/p2/p3 (the strategist may shift it a little)
    personalized: bool = False  # True when the strategist rewrote the plan for this base
    deploy: list[DeployStep] = Field(default_factory=list)  # who/where/when, filled after approval
    custom: bool = False  # army composed for this base by the engine (not a preset tactic)
    core: list[str] = Field(default_factory=list)  # units the plan cannot do without
    heroes_required: list[str] = Field(default_factory=list)
    matchup: dict[str, float] = Field(default_factory=dict)  # troop -> fit vs THIS base (+ good, - countered)


class Issue(BaseModel):
    scenario: str
    severity: Literal["block", "warn"]
    message: str
    source: Literal["rules", "llm"] = "rules"


class RunRequest(BaseModel):
    layout_file: str | None = None      # inputs/layouts/<name>
    image_file: str | None = None       # inputs/bases/<name>  (read by Gemini vision)
    layout: BaseLayout | None = None
    attacker_tag: str | None = None     # official API
    attacker_file: str | None = None    # inputs/profiles/<name>
    custom_army_file: str | None = None  # inputs/armies/<name>
    custom_army: dict | None = None
    defender_tag: str | None = None
    defender_file: str | None = None
    rules: list[str] = Field(default_factory=list)


class ScoutRequest(BaseModel):
    """Overlay 'Start scouting': capture the emulator (or use image_file) and plan the attack."""
    image_file: str | None = None
    capture_source: str | None = None   # auto | adb | window
    background: bool = False            # True: return {"job"} at once, poll GET /jobs/{job} (overlays)
    # the village's 4 corners (top, right, bottom, left) as [u, v] screen fractions: the yellow guide marks the
    # player lined the game up with. When given they place the ghost base exactly (no AI grid read needed).
    corners: list[list[float]] | None = Field(default=None, min_length=4, max_length=4)
    attacker_tag: str | None = None
    attacker_file: str | None = None
    custom_army_file: str | None = None
    custom_army: dict | None = None
    defender_tag: str | None = None
    defender_file: str | None = None
    rules: list[str] = Field(default_factory=list)


class OutcomeRequest(BaseModel):
    scenario_id: str
    stars: int = Field(ge=0, le=3)
    destruction: float = Field(ge=0, le=100)
    notes: str = ""


# ---------- village mode: the Defense section ----------

Resource = Literal["gold", "elixir", "dark_elixir"]
Category = Literal["defense", "army", "resource", "townhall", "hero"]


class VillageBuilding(BaseModel):
    type: str                       # canonical type, e.g. "InfernoTower", "ArmyCamp"
    level: int = Field(default=1, ge=0)
    x: float | None = None          # current position (optional): used to grade today's coverage
    y: float | None = None
    upgrading_until: str | None = None  # ISO time if this building is being upgraded now


class Builder(BaseModel):
    id: int
    busy_until: str | None = None   # ISO time; None = free now
    task: str | None = None


class Lab(BaseModel):
    busy_until: str | None = None   # ISO time the current research ends; None = idle now
    task: str | None = None


class LabStatus(BaseModel):
    idle: bool
    free_at: str
    task: str | None = None


class WarSchedule(BaseModel):
    type: Literal["none", "regular", "CWL"] = "none"
    prep_start: str | None = None
    battle_start: str | None = None  # the "attacking period" starts here
    battle_end: str | None = None


class Village(BaseModel):
    """A player's home village. The official API has no buildings or resources, so this comes from
    a village JSON (inputs/villages) the player fills in; heroes/troops/TH can be refreshed from the API."""
    name: str = ""
    tag: str | None = None
    town_hall: int = Field(ge=1, le=17)
    buildings: list[VillageBuilding] = Field(default_factory=list)
    resources: dict[str, int] = Field(default_factory=dict)     # gold / elixir / dark_elixir
    storage_cap: dict[str, int] = Field(default_factory=dict)   # optional override of the TH default
    builders: list[Builder] = Field(default_factory=list)
    laboratory: Lab = Field(default_factory=Lab)
    heroes: list[dict] = Field(default_factory=list)            # {name, level, maxLevel, upgrading_until?}
    troops: list[dict] = Field(default_factory=list)
    war: WarSchedule = Field(default_factory=WarSchedule)
    rules: list[str] = Field(default_factory=list)
    # filled by the own-village scout (Village Finder): what the game itself offers right now
    upgradable: list[dict] = Field(default_factory=list)        # Build list rows: {name, level (to), cost, resource, hours}
    lab_options: list[dict] = Field(default_factory=list)       # Laboratory rows: same shape
    scouted_at: str | None = None


class ResourceStatus(BaseModel):
    resource: Resource
    amount: int
    cap: int
    fill: float                     # amount / cap
    status: Literal["low", "ok", "near_full", "full"]
    note: str = ""


class BuilderStatus(BaseModel):
    id: int
    busy: bool
    free_at: str                    # ISO time
    task: str | None = None


class UpgradeStep(BaseModel):
    order: int
    id: str                         # "InfernoTower#2" - stable id, used by the LLM and the Chief Reviewer
    building: str
    category: Category
    new_building: bool = False      # build a missing one (level 0 -> 1)
    from_level: int
    to_level: int
    resource: Resource
    cost: int
    hours: float
    builder: int                    # 0 = the Laboratory (slot "lab")
    slot: Literal["builder", "lab"] = "builder"
    start: str
    end: str
    affordable_now: bool
    score: float
    reasons: list[str] = Field(default_factory=list)
    war_impact: Literal["none", "ready_for_war", "old_level_in_war", "hero_unavailable", "lab_blocked",
                        "home_defense_offline", "training_slowed"] = "none"
    war_note: str = ""


class PlacedBuilding(BaseModel):
    type: str
    x: float
    y: float
    footprint: int
    category: str
    level: int | None = None
    ring: Literal["core", "inner", "outer", "edge"] = "outer"
    why: str = ""


class Coverage(BaseModel):
    tiles: int                      # base tiles that must be covered
    air_pct: float
    ground_pct: float
    uncovered_air: list[Point] = Field(default_factory=list)
    uncovered_ground: list[Point] = Field(default_factory=list)
    buildings: int = 0              # buildings in the plan (walls excluded)
    buildings_protected_pct: float = 0.0   # reached by >=1 air and >=2 ground defenses
    weak_buildings: list[str] = Field(default_factory=list)
    air_grid: list[list[int]] = Field(default_factory=list)     # how many defenses reach each tile
    ground_grid: list[list[int]] = Field(default_factory=list)


class VillagePlan(BaseModel):
    town_hall: int
    resources: list[ResourceStatus] = Field(default_factory=list)
    builders: list[BuilderStatus] = Field(default_factory=list)
    free_builders: int = 0
    lab: LabStatus | None = None
    war: WarSchedule = Field(default_factory=WarSchedule)
    weights: dict[str, float] = Field(default_factory=dict)      # category priority for THIS player
    weight_reasons: list[str] = Field(default_factory=list)
    sequence: list[UpgradeStep] = Field(default_factory=list)
    placement: list[PlacedBuilding] = Field(default_factory=list)
    coverage: Coverage | None = None
    current_coverage: Coverage | None = None
    issues: list[Issue] = Field(default_factory=list)
    briefing: str = ""


class VillageRequest(BaseModel):
    village_file: str | None = None
    village: Village | None = None
    player_tag: str | None = None   # refresh TH/heroes/troops and the war schedule from the API
    rules: list[str] = Field(default_factory=list)
    now: str | None = None          # ISO time to plan from (tests); default: current time


class VillageScoutRequest(VillageRequest):
    """Overlay 'Defense plan': capture the player's own village (or use image_file), read it, plan."""
    image_files: list[str] | None = None   # several screens of the scrolled Builders list (upgrade-pick)
    target: str | None = None              # upgrade-pick: circle this building's row on the current screen
    # the village's 4 corners (top, right, bottom, left) as [u, v] screen fractions: the yellow guide marks the
    # player lined the game up with. When given they place the ghost base exactly (no AI grid read needed).
    corners: list[list[float]] | None = Field(default=None, min_length=4, max_length=4)
    image_file: str | None = None
    capture_source: str | None = None   # auto | adb | window
    background: bool = False            # True: return {"job"} at once, poll GET /jobs/{job} (overlays)


class SelfScoutRequest(VillageRequest):
    """Overlay 'Scout My Village': screenshots taken during the guided scout (all read-only)."""
    home_file: str | None = None            # the home village screen (resource bar, builder counter, buildings)
    builders_file: str | None = None        # the builder panel (busy builders and time left); optional
    build_files: list[str] = Field(default_factory=list)   # screens of the scrolled Build list
    lab_files: list[str] = Field(default_factory=list)     # screens of the Laboratory
    background: bool = False
